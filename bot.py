from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Literal

import aiohttp
import discord
from discord import app_commands
from dotenv import load_dotenv

import interactions as social
import persona
from instance_lock import acquire_instance_lock
from links import ParsedLink, parse_request, source_label
from queue_store import GuildQueue, QueueStore, Track
from steam_client import SteamClient
from tracker import TrackerStore, format_duration

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_PATH = Path(os.getenv("QUEUE_DATA_PATH", BASE_DIR / "data" / "queues.json"))
SKIP_VOTE_THRESHOLD = max(1, int(os.getenv("SKIP_VOTE_THRESHOLD", "3")))
STORE = QueueStore(DATA_PATH)
TRACKER_DATA_PATH = Path(
    os.getenv("TRACKER_DATA_PATH", BASE_DIR / "data" / "tracker.json")
)
TRACKER = TrackerStore(TRACKER_DATA_PATH)


def env_flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


TRACK_DISCORD_ACTIVITY = env_flag("TRACK_DISCORD_ACTIVITY")
# Automatic game/session/achievement tracking is disabled unless explicitly
# enabled. Discord presence can still be used for streamer shoutouts.
GAME_TRACKING_ENABLED = env_flag("TRACK_GAMES")
STEAM_API_KEY = os.getenv("STEAM_API_KEY", "").strip()
STEAM_POLL_MINUTES = max(1, int(os.getenv("STEAM_POLL_MINUTES", "5")))
STEAM = SteamClient(STEAM_API_KEY) if STEAM_API_KEY else None


def hype_channel_warning(guild_id: int) -> str:
    """Warn when automatic announcements would have nowhere to post."""
    if TRACKER.hype_channel_id(guild_id):
        return ""
    return (
        "\n⚠️ No hype channel is set yet, so automatic announcements will be "
        "skipped. Run `/sethypechannel` in the channel where they should post."
    )


def can_manage(interaction: discord.Interaction, track: Track | None = None) -> bool:
    member = interaction.user
    if isinstance(member, discord.Member) and member.guild_permissions.manage_messages:
        return True
    return bool(track and member.id == track.requested_by_id)


def playback_hint(track: Track) -> str:
    if track.source.startswith("spotify"):
        return "Open it in Spotify, or use Spotify Listen Along where available."
    return "Open it on YouTube, or paste the link into Discord Watch Together."


def track_embed(track: Track, heading: str, queue: GuildQueue | None = None) -> discord.Embed:
    embed = discord.Embed(
        title=heading,
        description=f"**[{track.title}]({track.url})**\n{playback_hint(track)}",
        color=discord.Color.from_rgb(24, 24, 24),
    )
    embed.add_field(name="Source", value=source_label(track.source), inline=True)
    embed.add_field(name="Requested by", value=track.requested_by_name, inline=True)
    if queue is not None:
        embed.add_field(name="Up next", value=str(len(queue.upcoming)), inline=True)
        if queue.skip_votes:
            embed.add_field(
                name="Skip votes",
                value=f"{len(queue.skip_votes)}/{SKIP_VOTE_THRESHOLD}",
                inline=True,
            )
    if track.thumbnail_url:
        embed.set_thumbnail(url=track.thumbnail_url)
    embed.set_footer(text=persona.HELP_FOOTER)
    return embed


def queue_embed(queue: GuildQueue) -> discord.Embed:
    embed = discord.Embed(
        title="🎻 Soul King Queue",
        description=persona.BOT_TAGLINE,
        color=discord.Color.from_rgb(24, 24, 24),
    )
    if queue.current:
        embed.add_field(
            name="Now on stage",
            value=(
                f"**[{queue.current.title}]({queue.current.url})**\n"
                f"{source_label(queue.current.source)} • requested by {queue.current.requested_by_name}"
            ),
            inline=False,
        )
        if queue.current.thumbnail_url:
            embed.set_thumbnail(url=queue.current.thumbnail_url)
    else:
        embed.add_field(name="Now on stage", value=persona.EMPTY_QUEUE, inline=False)

    if queue.upcoming:
        lines = []
        for index, track in enumerate(queue.upcoming[:15], start=1):
            lines.append(
                f"**{index}.** [{track.title}]({track.url}) — {source_label(track.source)} "
                f"({track.requested_by_name})"
            )
        if len(queue.upcoming) > 15:
            lines.append(f"…and {len(queue.upcoming) - 15} more waiting in the wings.")
        embed.add_field(name="Upcoming", value="\n".join(lines)[:1024], inline=False)
    else:
        embed.add_field(name="Upcoming", value="No songs waiting. A tragedy in one act.", inline=False)

    if queue.current and queue.skip_votes:
        embed.add_field(
            name="Skip votes",
            value=f"{len(queue.skip_votes)}/{SKIP_VOTE_THRESHOLD}",
            inline=False,
        )
    embed.set_footer(text=persona.HELP_FOOTER)
    return embed


async def fetch_metadata(parsed: ParsedLink) -> tuple[str, str | None]:
    """Best-effort title/thumbnail lookup through public oEmbed endpoints."""
    if parsed.is_search:
        return parsed.title, None

    if parsed.source == "spotify":
        endpoint = "https://open.spotify.com/oembed"
    elif parsed.source == "youtube":
        endpoint = "https://www.youtube.com/oembed"
    else:
        return parsed.title, None

    timeout = aiohttp.ClientTimeout(total=5)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(endpoint, params={"url": parsed.url, "format": "json"}) as response:
                if response.status != 200:
                    return parsed.title, None
                data = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return parsed.title, None

    title = str(data.get("title") or parsed.title).strip()
    author = str(data.get("author_name") or "").strip()
    if author and author.lower() not in title.lower():
        title = f"{title} — {author}"
    thumbnail = data.get("thumbnail_url")
    return title[:250], str(thumbnail) if thumbnail else None


def stream_embed(
    member: discord.Member,
    streamer: dict,
    title: str | None = None,
    url: str | None = None,
) -> discord.Embed:
    channel_url = url or str(streamer.get("channel_url", ""))
    platform = str(streamer.get("platform", "Stream"))
    embed = discord.Embed(
        title=f"🔴 {member.display_name} is live on {platform}!",
        description=title or "Come join the performance!",
        url=channel_url or None,
        color=discord.Color.red(),
    )
    if channel_url:
        embed.add_field(name="Watch", value=channel_url, inline=False)
    embed.set_footer(text="Soul King shoutout • Yohohoho!")
    return embed


class MusicBot(discord.Client):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        if TRACK_DISCORD_ACTIVITY:
            intents.members = True
            intents.presences = True
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        guild_id = os.getenv("DISCORD_GUILD_ID", "").strip()
        if guild_id:
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()
        if STEAM and GAME_TRACKING_ENABLED:
            self.loop.create_task(self.steam_poll_loop())

    async def steam_poll_loop(self) -> None:
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                await self.poll_steam_once()
            except Exception as error:  # Keep the bot alive if Steam hiccups.
                print(f"Steam polling error: {error}")
            await asyncio.sleep(STEAM_POLL_MINUTES * 60)

    async def poll_steam_once(self) -> int:
        if not STEAM or not GAME_TRACKING_ENABLED:
            return 0
        users = TRACKER.all_steam_users()
        if not users:
            return 0
        summaries = await STEAM.player_summaries(
            sorted({str(steam["steam_id"]) for _g, _u, _n, steam in users})
        )
        checked = 0
        for guild_id, user_id, name, steam in users:
            guild = self.get_guild(guild_id)
            if not guild:
                continue
            member = guild.get_member(user_id)
            display_name = member.display_name if member else name
            mention = member.mention if member else f"<@{user_id}>"
            summary = summaries.get(str(steam["steam_id"]), {})
            game_id = str(summary["gameid"]) if summary.get("gameid") else None
            game_name = summary.get("gameextrainfo") or None
            events = TRACKER.update_steam_presence(
                guild_id,
                user_id,
                display_name,
                game_id,
                game_name,
                persona_name=summary.get("personaname"),
                profile_url=summary.get("profileurl"),
                avatar_url=summary.get("avatarfull"),
            )
            for event_type, session in events:
                if event_type == "started":
                    await self.announce_hype(
                        guild, social.session_start(mention, session.game)
                    )
                else:
                    await self.announce_hype(
                        guild,
                        social.session_end(
                            mention,
                            session.game,
                            format_duration(session.duration_seconds),
                        ),
                    )

            games = await STEAM.recently_played_games(str(steam["steam_id"]))
            if game_id and game_name and all(
                str(game.get("appid")) != game_id for game in games
            ):
                games.append({"appid": int(game_id), "name": game_name})
            achievement_sync_succeeded = False
            for game in games:
                app_id = game.get("appid")
                if not app_id:
                    continue
                achievements = await STEAM.player_achievements(
                    str(steam["steam_id"]), int(app_id)
                )
                if achievements is None:
                    continue
                achievement_sync_succeeded = True
                new_achievements = TRACKER.record_steam_achievements(
                    guild_id,
                    user_id,
                    display_name,
                    int(app_id),
                    str(game.get("name") or game_name or "Steam game"),
                    achievements,
                )
                for achievement in new_achievements:
                    await self.announce_hype(
                        guild,
                        social.achievement(
                            mention,
                            str(achievement["title"]),
                            str(achievement["game"]),
                        ),
                    )
            if achievement_sync_succeeded:
                TRACKER.complete_steam_achievement_baseline(
                    guild_id, user_id, display_name
                )
            checked += 1
        return checked

    async def on_ready(self) -> None:
        print(f"{persona.BOT_NAME} connected as {self.user} ({self.user.id if self.user else 'unknown'})")
        await self.change_presence(
            activity=discord.Activity(type=discord.ActivityType.listening, name="the queue | Yohohoho!")
        )

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or self.user is None:
            return
        if self.user in message.mentions:
            await message.channel.send(social.greeting(message.author.mention))

    async def announce_hype(
        self,
        guild: discord.Guild,
        message: str,
        embed: discord.Embed | None = None,
    ) -> None:
        channel_id = TRACKER.hype_channel_id(guild.id)
        if not channel_id:
            print(
                "Hype announcement skipped: no hype channel set for "
                f"guild {guild.id}. Run /sethypechannel in Discord."
            )
            return
        channel = guild.get_channel(channel_id)
        if isinstance(channel, discord.TextChannel):
            await channel.send(message, embed=embed)
        else:
            print(
                "Hype announcement skipped: hype channel "
                f"{channel_id} is not an accessible text channel."
            )

    async def on_presence_update(
        self, before: discord.Member, after: discord.Member
    ) -> None:
        if not TRACK_DISCORD_ACTIVITY or after.bot:
            return

        def playing(member: discord.Member) -> set[str]:
            return {
                activity.name
                for activity in member.activities
                if activity.type == discord.ActivityType.playing and activity.name
            }

        before_games = playing(before)
        after_games = playing(after)

        for game in sorted(after_games - before_games) if GAME_TRACKING_ENABLED else []:
            # Steam polling (or a manual /session start) may already be
            # tracking this exact game; don't hype the same start twice.
            profile = TRACKER.profile(after.guild.id, after.id, after.display_name)
            active = profile.get("active_session")
            already_tracking = bool(
                active
                and str(active.get("game", "")).casefold() == game.casefold()
            )
            TRACKER.start_session(
                after.guild.id,
                after.id,
                after.display_name,
                game,
                source="discord",
            )
            if not already_tracking:
                await self.announce_hype(
                    after.guild, social.session_start(after.mention, game)
                )

        for game in sorted(before_games - after_games) if GAME_TRACKING_ENABLED else []:
            profile = TRACKER.profile(after.guild.id, after.id, after.display_name)
            active = profile.get("active_session")
            if not active or str(active.get("game", "")).casefold() != game.casefold():
                continue
            ended = TRACKER.end_session(after.guild.id, after.id, after.display_name)
            if ended:
                await self.announce_hype(
                    after.guild,
                    social.session_end(
                        after.mention,
                        ended.game,
                        format_duration(ended.duration_seconds),
                    ),
                )

        def streaming(member: discord.Member):
            for activity in member.activities:
                if activity.type == discord.ActivityType.streaming:
                    return activity
            return None

        before_stream = streaming(before)
        after_stream = streaming(after)
        streamer = TRACKER.streamer(after.guild.id, after.id, after.display_name)
        if streamer and after_stream:
            title = after_stream.name or getattr(after_stream, "details", None) or "Live now"
            url = getattr(after_stream, "url", None) or streamer.get("channel_url")
            if TRACKER.mark_stream_live(
                after.guild.id, after.id, after.display_name, title, url
            ):
                await self.announce_hype(
                    after.guild,
                    social.stream_live(after.mention),
                    embed=stream_embed(after, streamer, title, url),
                )
        elif streamer and before_stream and not after_stream:
            if TRACKER.mark_stream_offline(
                after.guild.id, after.id, after.display_name
            ):
                await self.announce_hype(
                    after.guild, social.stream_end(after.mention)
                )


bot = MusicBot()
queue_group = app_commands.Group(name="queue", description="Manage the Soul King music queue")


@queue_group.command(name="add", description="Add a Spotify/YouTube link or search to the queue")
@app_commands.describe(
    request="A Spotify/YouTube link, or words to search for",
    source="Where to search when the request is not a link",
)
async def queue_add(
    interaction: discord.Interaction,
    request: str,
    source: Literal["auto", "spotify", "youtube"] = "auto",
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return

    parsed = parse_request(request, source)
    if parsed is None:
        await interaction.response.send_message(persona.INVALID_LINK, ephemeral=True)
        return

    await interaction.response.defer(thinking=True)
    title, thumbnail = await fetch_metadata(parsed)
    track = Track(
        title=title,
        url=parsed.url,
        source=parsed.source,
        requested_by_id=interaction.user.id,
        requested_by_name=interaction.user.display_name,
        thumbnail_url=thumbnail,
    )
    queue, became_current, position = STORE.add(interaction.guild_id, track)
    heading = persona.ADDED_CURRENT if became_current else f"{persona.ADDED_UPCOMING}\nPosition: {position}"
    await interaction.followup.send(embed=track_embed(track, heading, queue))


@queue_group.command(name="list", description="Show the current song and upcoming queue")
async def queue_list(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    await interaction.response.send_message(embed=queue_embed(STORE.get(interaction.guild_id)))


@queue_group.command(name="remove", description="Remove an upcoming song by its queue position")
@app_commands.describe(position="Position shown by /queue list")
async def queue_remove(interaction: discord.Interaction, position: int) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    queue = STORE.get(interaction.guild_id)
    if position < 1 or position > len(queue.upcoming):
        await interaction.response.send_message("That position is not in the queue, my friend.", ephemeral=True)
        return
    track = queue.upcoming[position - 1]
    if not can_manage(interaction, track):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    removed = STORE.remove_upcoming(interaction.guild_id, position)
    await interaction.response.send_message(
        f"{persona.REMOVED}\n**{removed.title if removed else track.title}**"
    )


@queue_group.command(name="clear", description="Clear all upcoming songs (moderators only)")
async def queue_clear(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    if not can_manage(interaction):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    count = STORE.clear_upcoming(interaction.guild_id)
    await interaction.response.send_message(f"{persona.QUEUE_CLEARED}\nCleared {count} upcoming song(s).")


@queue_group.command(name="shuffle", description="Shuffle the upcoming queue")
async def queue_shuffle(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    count = STORE.shuffle(interaction.guild_id)
    await interaction.response.send_message(f"{persona.SHUFFLED}\nShuffled {count} upcoming song(s).")


@queue_group.command(name="history", description="Show recently finished songs")
async def queue_history(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    queue = STORE.get(interaction.guild_id)
    if not queue.history:
        await interaction.response.send_message("No past performances yet. The curtain has only just risen.")
        return
    lines = [
        f"• [{track.title}]({track.url}) — {source_label(track.source)}"
        for track in reversed(queue.history[-10:])
    ]
    embed = discord.Embed(
        title="🎩 Past performances",
        description="\n".join(lines),
        color=discord.Color.from_rgb(24, 24, 24),
    )
    await interaction.response.send_message(embed=embed)


bot.tree.add_command(queue_group)


@bot.tree.command(name="nowplaying", description="Show the song currently on stage")
async def now_playing(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    queue = STORE.get(interaction.guild_id)
    if queue.current is None:
        await interaction.response.send_message(persona.EMPTY_QUEUE)
        return
    await interaction.response.send_message(
        embed=track_embed(queue.current, persona.NOW_PLAYING, queue)
    )


async def advance_and_announce(interaction: discord.Interaction, heading: str) -> None:
    assert interaction.guild_id is not None
    _, current = STORE.advance(interaction.guild_id)
    if current is None:
        await interaction.response.send_message(f"{heading}\n{persona.EMPTY_QUEUE}")
        return
    queue = STORE.get(interaction.guild_id)
    await interaction.response.send_message(embed=track_embed(current, heading, queue))


@bot.tree.command(name="next", description="Finish the current song and move to the next one")
async def next_track(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    queue = STORE.get(interaction.guild_id)
    if queue.current is None:
        await interaction.response.send_message(persona.EMPTY_QUEUE, ephemeral=True)
        return
    if not can_manage(interaction, queue.current):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    await advance_and_announce(interaction, persona.NEXT_TRACK)


@bot.tree.command(name="skip", description="Skip the current song (requester or moderator)")
async def skip_track(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    queue = STORE.get(interaction.guild_id)
    if queue.current is None:
        await interaction.response.send_message(persona.EMPTY_QUEUE, ephemeral=True)
        return
    if not can_manage(interaction, queue.current):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    await advance_and_announce(interaction, persona.SKIPPED)


@bot.tree.command(name="skipvote", description="Vote to skip the current song")
async def skip_vote(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message("This stage exists only inside a server.", ephemeral=True)
        return
    queue = STORE.get(interaction.guild_id)
    if queue.current is None:
        await interaction.response.send_message(persona.EMPTY_QUEUE, ephemeral=True)
        return
    votes, was_new = STORE.vote_skip(interaction.guild_id, interaction.user.id)
    if votes >= SKIP_VOTE_THRESHOLD:
        await advance_and_announce(
            interaction,
            f"{persona.SKIPPED}\nThe vote reached {votes}/{SKIP_VOTE_THRESHOLD}.",
        )
        return
    message = persona.SKIP_VOTE if was_new else "You have already cast your vote, my enthusiastic friend."
    await interaction.response.send_message(f"{message}\nSkip votes: **{votes}/{SKIP_VOTE_THRESHOLD}**")


@bot.tree.command(name="soulking", description="Meet your gentleman skeleton queue keeper")
async def soul_king(interaction: discord.Interaction) -> None:
    embed = discord.Embed(
        title="🎩 Soul King Queue",
        description=(
            "Yohohoho! I keep the Spotify and YouTube queue in splendid order.\n\n"
            "Use `/queue add` with a link or search, `/queue list` to inspect the stage, "
            "`/nowplaying` for the current number, and `/skipvote` when the audience grows restless.\n\n"
            "For friendly mischief, try `/yohoho`, `/skulljoke`, `/tea`, `/compliment`, "
            "`/highfive`, `/hug`, `/duel`, `/ship`, `/vibecheck`, `/askbrook`, or `/poll`. "
            "You may also mention me directly for a greeting.\n\n"
            "I track play sessions and achievements with `/session start`, `/session end`, "
            "`/achievement add`, `/profile`, `/leaderboard`, and `/hype`. "
            "Registered streamer friends can receive live shoutouts with `/streamer add` and `/shoutout`.\n\n"
            "I cannot pour Spotify or YouTube audio directly into voice chat, but I shall present each "
            "link with impeccable manners."
        ),
        color=discord.Color.from_rgb(24, 24, 24),
    )
    embed.set_footer(text="May I see your queue? Yohohoho!")
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="yohoho", description="Receive a cheerful Soul King greeting")
async def yohoho(interaction: discord.Interaction) -> None:
    await interaction.response.send_message(social.greeting(interaction.user.mention))


@bot.tree.command(name="skulljoke", description="Hear one of the Soul King's finest skull jokes")
async def skull_joke(interaction: discord.Interaction) -> None:
    await interaction.response.send_message(social.choose(social.SKULL_JOKES))


@bot.tree.command(name="tea", description="Serve a friend a proper cup of tea")
@app_commands.describe(friend="Who receives the tea? Defaults to you")
async def tea(interaction: discord.Interaction, friend: discord.Member | None = None) -> None:
    target = friend or interaction.user
    await interaction.response.send_message(
        social.tea(interaction.user.mention, target.mention)
    )


@bot.tree.command(name="compliment", description="Give a friend a Soul King compliment")
@app_commands.describe(friend="Who deserves the compliment?")
async def compliment(interaction: discord.Interaction, friend: discord.Member) -> None:
    await interaction.response.send_message(social.compliment(friend.mention))


@bot.tree.command(name="highfive", description="High-five a friend")
@app_commands.describe(friend="Who gets the high-five?")
async def high_five(interaction: discord.Interaction, friend: discord.Member) -> None:
    await interaction.response.send_message(
        social.high_five(interaction.user.mention, friend.mention)
    )


@bot.tree.command(name="hug", description="Hug a friend")
@app_commands.describe(friend="Who gets the hug?")
async def hug(interaction: discord.Interaction, friend: discord.Member) -> None:
    await interaction.response.send_message(
        social.hug(interaction.user.mention, friend.mention)
    )


@bot.tree.command(name="duel", description="Challenge a friend to a dramatic imaginary duel")
@app_commands.describe(friend="Your opponent")
async def duel(interaction: discord.Interaction, friend: discord.Member) -> None:
    if friend.id == interaction.user.id:
        await interaction.response.send_message(
            "Yohohoho! Dueling yourself? Even my bones are confused.",
            ephemeral=True,
        )
        return
    await interaction.response.send_message(
        social.duel(interaction.user.mention, friend.mention)
    )


@bot.tree.command(name="ship", description="Check two friends' musical compatibility")
@app_commands.describe(first="First friend", second="Second friend")
async def ship(
    interaction: discord.Interaction,
    first: discord.Member,
    second: discord.Member,
) -> None:
    percentage = social.ship_percentage(first.id, second.id)
    await interaction.response.send_message(
        social.ship_line(first.mention, second.mention, percentage)
    )


@bot.tree.command(name="vibecheck", description="Ask the Soul King to inspect someone's vibe")
@app_commands.describe(friend="Whose vibe shall I inspect? Defaults to you")
async def vibe_check(
    interaction: discord.Interaction,
    friend: discord.Member | None = None,
) -> None:
    target = friend or interaction.user
    await interaction.response.send_message(social.vibe_check(target.mention))


@bot.tree.command(name="askbrook", description="Ask the Soul King a yes-or-no question")
@app_commands.describe(question="Your question")
async def ask_brook(interaction: discord.Interaction, question: str) -> None:
    await interaction.response.send_message(
        f"**{question}**\n{social.ask_brook()}"
    )


class PollButton(discord.ui.Button):
    def __init__(self, index: int, label: str) -> None:
        super().__init__(
            label=label[:80],
            style=discord.ButtonStyle.secondary,
            custom_id=f"soulking_poll_{index}",
        )
        self.index = index

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, PollView):
            return
        view.votes[interaction.user.id] = self.index
        await interaction.response.edit_message(embed=view.embed(), view=view)


class PollView(discord.ui.View):
    def __init__(self, question: str, options: list[str], author_name: str) -> None:
        super().__init__(timeout=86400)
        self.question = question
        self.options = options
        self.author_name = author_name
        self.votes: dict[int, int] = {}
        for index, option in enumerate(options):
            self.add_item(PollButton(index, option))

    def embed(self) -> discord.Embed:
        counts = [0] * len(self.options)
        for choice in self.votes.values():
            counts[choice] += 1
        total = len(self.votes)
        lines = []
        for option, count in zip(self.options, counts):
            percentage = round((count / total) * 100) if total else 0
            lines.append(f"**{option}** — {count} vote(s) ({percentage}%)")
        embed = discord.Embed(
            title=f"🎩 {self.question}",
            description="\n".join(lines),
            color=discord.Color.from_rgb(24, 24, 24),
        )
        embed.set_footer(
            text=f"Poll by {self.author_name} • {total} total vote(s) • Yohohoho!"
        )
        return embed


@bot.tree.command(name="poll", description="Start a friendly button poll")
@app_commands.describe(
    question="Poll question",
    option1="First option",
    option2="Second option",
    option3="Optional third option",
    option4="Optional fourth option",
)
async def poll(
    interaction: discord.Interaction,
    question: str,
    option1: str,
    option2: str,
    option3: str | None = None,
    option4: str | None = None,
) -> None:
    options = [option for option in (option1, option2, option3, option4) if option]
    view = PollView(question, options, interaction.user.display_name)
    await interaction.response.send_message(embed=view.embed(), view=view)


session_group = app_commands.Group(
    name="session", description="Track play sessions and hype up friends"
)
achievement_group = app_commands.Group(
    name="achievement", description="Record and celebrate achievements"
)


@session_group.command(name="start", description="Start tracking your play session")
@app_commands.describe(game="Game you are playing")
async def session_start(interaction: discord.Interaction, game: str) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    session, previous = TRACKER.start_session(
        interaction.guild_id,
        interaction.user.id,
        interaction.user.display_name,
        game.strip(),
    )
    message = social.session_start(interaction.user.mention, session.game)
    if previous:
        message = (
            f"{social.session_end(interaction.user.mention, previous.game, format_duration(previous.duration_seconds))}\n"
            f"{message}"
        )
    await interaction.response.send_message(message)


@session_group.command(name="end", description="End your current play session")
async def session_end(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    ended = TRACKER.end_session(
        interaction.guild_id, interaction.user.id, interaction.user.display_name
    )
    if not ended:
        await interaction.response.send_message(
            "You have no active session, my friend. Start one with `/session start`.",
            ephemeral=True,
        )
        return
    await interaction.response.send_message(
        social.session_end(
            interaction.user.mention,
            ended.game,
            format_duration(ended.duration_seconds),
        )
    )


@session_group.command(name="active", description="See who is playing right now")
async def session_active(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    active = TRACKER.active_sessions(interaction.guild_id)
    if not active:
        await interaction.response.send_message(
            "The stage is quiet. Nobody has an active tracked session."
        )
        return
    lines = []
    for user_id, _name, session in active:
        elapsed = format_duration(max(0.0, time.time() - float(session["started_at"])))
        lines.append(f"• <@{user_id}> — **{session['game']}** ({elapsed})")
    embed = discord.Embed(
        title="🎮 Now playing",
        description="\n".join(lines),
        color=discord.Color.from_rgb(24, 24, 24),
    )
    await interaction.response.send_message(embed=embed)


@achievement_group.command(name="add", description="Record an achievement for a friend")
@app_commands.describe(
    friend="Who earned it?",
    title="Achievement name",
    game="Optional game name",
)
async def achievement_add(
    interaction: discord.Interaction,
    friend: discord.Member,
    title: str,
    game: str | None = None,
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    TRACKER.add_achievement(
        interaction.guild_id,
        friend.id,
        friend.display_name,
        title.strip(),
        game.strip() if game else None,
        awarded_by=interaction.user.display_name,
    )
    await interaction.response.send_message(
        social.achievement(friend.mention, title.strip(), game.strip() if game else None)
    )


@achievement_group.command(name="list", description="Show a friend's recent achievements")
@app_commands.describe(friend="Whose achievements? Defaults to you")
async def achievement_list(
    interaction: discord.Interaction, friend: discord.Member | None = None
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    target = friend or interaction.user
    profile = TRACKER.profile(interaction.guild_id, target.id, target.display_name)
    achievements = profile["achievements"]
    if not achievements:
        await interaction.response.send_message(
            f"{target.mention} has no recorded achievements yet. The legend is still being written!"
        )
        return
    lines = []
    for item in reversed(achievements):
        game_text = f" — {item['game']}" if item.get("game") else ""
        lines.append(f"🏆 **{item['title']}**{game_text}")
    embed = discord.Embed(
        title=f"🏆 {target.display_name}'s achievements",
        description="\n".join(lines),
        color=discord.Color.from_rgb(24, 24, 24),
    )
    await interaction.response.send_message(embed=embed)


bot.tree.add_command(session_group)
bot.tree.add_command(achievement_group)


@bot.tree.command(name="profile", description="Show playtime, sessions, and achievements")
@app_commands.describe(friend="Whose profile? Defaults to you")
async def profile(
    interaction: discord.Interaction, friend: discord.Member | None = None
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    target = friend or interaction.user
    stats = TRACKER.profile(interaction.guild_id, target.id, target.display_name)
    embed = discord.Embed(
        title=f"🎩 {target.display_name}'s Soul King profile",
        color=discord.Color.from_rgb(24, 24, 24),
    )
    embed.add_field(name="Playtime", value=format_duration(stats["total_seconds"]), inline=True)
    embed.add_field(name="Sessions", value=str(stats["session_count"]), inline=True)
    embed.add_field(name="Achievements", value=str(stats["achievement_count"]), inline=True)
    if stats["favorite_game"]:
        embed.add_field(name="Most played", value=stats["favorite_game"], inline=True)
    if stats["active_session"]:
        embed.add_field(
            name="Now playing",
            value=str(stats["active_session"]["game"]),
            inline=True,
        )
    if stats["achievements"]:
        embed.add_field(
            name="Latest achievement",
            value=str(stats["achievements"][-1]["title"]),
            inline=False,
        )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="leaderboard", description="Show the server leaderboard")
@app_commands.describe(metric="What should the leaderboard rank?")
async def leaderboard(
    interaction: discord.Interaction,
    metric: Literal["playtime", "sessions", "achievements"] = "playtime",
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    rows = TRACKER.leaderboard(interaction.guild_id, metric)
    if not rows:
        await interaction.response.send_message(
            "No legends on the board yet. Start a session or record an achievement!"
        )
        return
    lines = []
    for index, (user_id, _name, value) in enumerate(rows, start=1):
        display = format_duration(value) if metric == "playtime" else str(int(value))
        lines.append(f"**{index}.** <@{user_id}> — {display}")
    embed = discord.Embed(
        title=f"🏆 Soul King leaderboard: {metric}",
        description="\n".join(lines),
        color=discord.Color.from_rgb(24, 24, 24),
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="hype", description="Hype up a friend")
@app_commands.describe(friend="Who needs the hype?")
async def hype(interaction: discord.Interaction, friend: discord.Member) -> None:
    await interaction.response.send_message(social.hype(friend.mention))


@bot.tree.command(
    name="sethypechannel",
    description="Set this channel for automatic session hype (moderators only)",
)
async def set_hype_channel(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None or interaction.channel_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    if not can_manage(interaction):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    TRACKER.set_hype_channel(interaction.guild_id, interaction.channel_id)
    await interaction.response.send_message(
        "Yohohoho! This channel is now the official hype stage."
    )


streamer_group = app_commands.Group(
    name="streamer", description="Register streamer friends for live shoutouts"
)


def can_manage_streamer(interaction: discord.Interaction, friend: discord.Member) -> bool:
    return interaction.user.id == friend.id or can_manage(interaction)


@streamer_group.command(name="add", description="Register a streamer for live shoutouts")
@app_commands.describe(
    friend="Streamer friend",
    platform="Twitch, YouTube, Kick, TikTok, etc.",
    channel_url="Link to their channel",
)
async def streamer_add(
    interaction: discord.Interaction,
    friend: discord.Member,
    platform: str,
    channel_url: str,
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    if not can_manage_streamer(interaction, friend):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    if not channel_url.startswith(("https://", "http://")):
        await interaction.response.send_message(
            "Please provide a full channel link starting with https://",
            ephemeral=True,
        )
        return
    TRACKER.register_streamer(
        interaction.guild_id,
        friend.id,
        friend.display_name,
        platform.strip(),
        channel_url.strip(),
    )
    await interaction.response.send_message(
        f"Yohohoho! {friend.mention} is registered for **{platform.strip()}** live shoutouts."
        f"{hype_channel_warning(interaction.guild_id)}"
    )


@streamer_group.command(name="remove", description="Remove a streamer from live shoutouts")
@app_commands.describe(friend="Streamer to remove")
async def streamer_remove(
    interaction: discord.Interaction, friend: discord.Member
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    if not can_manage_streamer(interaction, friend):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    removed = TRACKER.remove_streamer(
        interaction.guild_id, friend.id, friend.display_name
    )
    await interaction.response.send_message(
        f"{friend.mention} has been removed from live shoutouts."
        if removed
        else f"{friend.mention} was not registered as a streamer.",
        ephemeral=not removed,
    )


@streamer_group.command(name="list", description="List registered streamer friends")
async def streamer_list(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    streamers = TRACKER.streamers(interaction.guild_id)
    if not streamers:
        await interaction.response.send_message(
            "No streamer friends registered yet. Add one with `/streamer add`."
        )
        return
    lines = []
    for user_id, _name, streamer in streamers:
        live = " 🔴 LIVE" if streamer.get("active_stream") else ""
        lines.append(
            f"• <@{user_id}> — {streamer.get('platform', 'Stream')}{live}\n"
            f"  {streamer.get('channel_url', '')}"
        )
    embed = discord.Embed(
        title="🎙️ Soul King streamer friends",
        description="\n".join(lines)[:4000],
        color=discord.Color.from_rgb(24, 24, 24),
    )
    await interaction.response.send_message(embed=embed)


bot.tree.add_command(streamer_group)


@bot.tree.command(name="shoutout", description="Shout out a registered streamer friend")
@app_commands.describe(friend="Streamer to shout out", message="Optional extra message")
async def shoutout(
    interaction: discord.Interaction,
    friend: discord.Member,
    message: str | None = None,
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    streamer = TRACKER.streamer(interaction.guild_id, friend.id, friend.display_name)
    if not streamer:
        await interaction.response.send_message(
            f"{friend.mention} is not registered yet. Add them with `/streamer add`.",
            ephemeral=True,
        )
        return
    text = social.stream_live(friend.mention)
    if message:
        text = f"{text}\n{message}"
    await interaction.response.send_message(
        text, embed=stream_embed(friend, streamer, message)
    )


steam_group = app_commands.Group(
    name="steam", description="Link Steam profiles for sessions and achievements"
)


@steam_group.command(name="link", description="Link a friend's Steam profile")
@app_commands.describe(
    friend="Discord friend",
    profile="Steam profile URL, vanity name, or SteamID64",
)
async def steam_link(
    interaction: discord.Interaction, friend: discord.Member, profile: str
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    if not can_manage_streamer(interaction, friend):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    if not GAME_TRACKING_ENABLED:
        await interaction.response.send_message(
            "Automatic game tracking is disabled, so Steam profiles are not being tracked.",
            ephemeral=True,
        )
        return
    if not STEAM:
        await interaction.response.send_message(
            "Steam tracking is not configured yet. Add `STEAM_API_KEY` to `.env` and restart Soul King.",
            ephemeral=True,
        )
        return
    await interaction.response.defer(thinking=True, ephemeral=True)
    steam_id = await STEAM.resolve_steam_id(profile)
    if not steam_id:
        await interaction.followup.send(
            "I could not resolve that Steam profile. Check the URL, vanity name, or SteamID64.",
            ephemeral=True,
        )
        return
    summaries = await STEAM.player_summaries([steam_id])
    summary = summaries.get(steam_id)
    if not summary:
        await interaction.followup.send(
            "Steam did not return that profile. Check the profile and API key.",
            ephemeral=True,
        )
        return
    TRACKER.link_steam(
        interaction.guild_id,
        friend.id,
        friend.display_name,
        steam_id,
        persona_name=summary.get("personaname"),
        profile_url=summary.get("profileurl"),
        avatar_url=summary.get("avatarfull"),
    )
    await interaction.followup.send(
        f"Yohohoho! {friend.mention} is linked to Steam profile "
        f"**{summary.get('personaname', steam_id)}**. "
        "Their profile and game details need to be public for sessions and achievements."
        f"{hype_channel_warning(interaction.guild_id)}",
        ephemeral=True,
    )


@steam_group.command(name="unlink", description="Unlink a friend's Steam profile")
@app_commands.describe(friend="Discord friend")
async def steam_unlink(
    interaction: discord.Interaction, friend: discord.Member
) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    if not can_manage_streamer(interaction, friend):
        await interaction.response.send_message(persona.NO_PERMISSION, ephemeral=True)
        return
    removed = TRACKER.unlink_steam(
        interaction.guild_id, friend.id, friend.display_name
    )
    await interaction.response.send_message(
        f"{friend.mention}'s Steam profile has been unlinked."
        if removed
        else f"{friend.mention} has no linked Steam profile.",
        ephemeral=True,
    )


@steam_group.command(name="list", description="List linked Steam profiles")
async def steam_list(interaction: discord.Interaction) -> None:
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "This stage exists only inside a server.", ephemeral=True
        )
        return
    users = TRACKER.steam_users(interaction.guild_id)
    if not users:
        await interaction.response.send_message(
            "No Steam profiles linked yet. Use `/steam link`."
        )
        return
    lines = []
    for user_id, _name, steam in users:
        current = steam.get("current_game_name")
        status = f" — playing **{current}**" if current else ""
        lines.append(
            f"• <@{user_id}> — {steam.get('persona_name') or steam['steam_id']}{status}"
        )
    embed = discord.Embed(
        title="🎮 Linked Steam profiles",
        description="\n".join(lines),
        color=discord.Color.from_rgb(24, 24, 24),
    )
    await interaction.response.send_message(embed=embed)


@steam_group.command(name="check", description="Check Steam sessions and achievements now")
async def steam_check(interaction: discord.Interaction) -> None:
    if not GAME_TRACKING_ENABLED:
        await interaction.response.send_message(
            "Automatic game tracking is disabled, so Steam is not being checked.",
            ephemeral=True,
        )
        return
    if not STEAM:
        await interaction.response.send_message(
            "Steam tracking is not configured yet. Add `STEAM_API_KEY` to `.env` and restart Soul King.",
            ephemeral=True,
        )
        return
    await interaction.response.defer(thinking=True, ephemeral=True)
    checked = await bot.poll_steam_once()
    await interaction.followup.send(
        f"Steam check complete for {checked} linked profile(s)."
        f"{hype_channel_warning(interaction.guild_id) if interaction.guild_id else ''}",
        ephemeral=True,
    )


bot.tree.add_command(steam_group)


def main() -> None:
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "DISCORD_TOKEN is missing. Copy .env.example to .env and add the bot token locally; "
            "never paste it into chat or commit it."
        )
    # A second copy would double-ping every event; refuse to start one.
    acquire_instance_lock(BASE_DIR / "data" / "soul-king.lock")
    print(
        "Automatic game tracking: "
        + ("ON (TRACK_GAMES=true)" if GAME_TRACKING_ENABLED else "OFF")
    )
    bot.run(token)


if __name__ == "__main__":
    main()
