# Soul King Queue

A Brook-inspired Discord queue bot for Spotify and YouTube links.

It manages a shared, persistent queue with slash commands and presents each
song link with theatrical skeleton-musician manners. It does **not** extract
or stream Spotify/YouTube audio into a voice channel:

- Spotify links open in Spotify; use Spotify Listen Along where available.
- YouTube links open on YouTube or can be pasted into Discord Watch Together.

## Commands

- `/queue add request:<link or search> source:<auto|spotify|youtube>`
- `/queue list`
- `/queue remove position:<number>`
- `/queue clear` — moderators with Manage Messages
- `/queue shuffle`
- `/queue history`
- `/nowplaying`
- `/next` — current requester or moderator
- `/skip` — current requester or moderator
- `/skipvote`
- `/soulking`
- `/yohoho`
- `/skulljoke`
- `/tea [friend]`
- `/compliment friend`
- `/highfive friend`
- `/hug friend`
- `/duel friend`
- `/ship first second`
- `/vibecheck [friend]`
- `/askbrook question`
- `/poll question option1 option2 [option3] [option4]`
- `/session start game`
- `/session end`
- `/session active`
- `/achievement add friend title [game]`
- `/achievement list [friend]`
- `/profile [friend]`
- `/leaderboard [playtime|sessions|achievements]`
- `/hype friend`
- `/sethypechannel` — moderators with Manage Messages
- `/streamer add friend platform channel_url`
- `/streamer remove friend`
- `/streamer list`
- `/shoutout friend [message]`
- `/steam link friend profile`
- `/steam unlink friend`
- `/steam list`
- `/steam check`

Mentioning the bot directly also earns a Brook-style greeting. Poll buttons
allow each person one vote, which they can change while the poll is active.

Play sessions and achievements are stored in `data/tracker.json`. Friends can
track sessions manually with `/session start` and `/session end`, and anyone
can celebrate an achievement with `/achievement add`.

Automatic game tracking is disabled by default. To enable Discord activity
session tracking, turn on **Server Members Intent** and **Presence Intent** in
the Discord Developer Portal under **Bot**, set both
`TRACK_DISCORD_ACTIVITY=true` and `TRACK_GAMES=true` in `.env`, restart the
bot, then run `/sethypechannel` in the channel where automatic start/end hype
should appear. Discord activity does not expose platform achievements, so
achievements remain manual unless a platform integration is added later.

Registered streamer friends also receive automatic live shoutouts in the hype
channel when Discord shows them as streaming. Register each streamer with
`/streamer add`, make sure their Discord activity status is visible, and use
`/shoutout` for a manual announcement. Direct Twitch/YouTube polling would
require platform API credentials and channel IDs.

Steam tracking is optional and also requires `TRACK_GAMES=true`. Get a Steam
Web API key from <https://steamcommunity.com/dev/apikey>, add it as
`STEAM_API_KEY` in `.env`, restart the bot, set a hype channel with
`/sethypechannel`, then link each
friend with `/steam link`. Profile input may be a Steam profile URL, vanity
name, or SteamID64. Each friend's Steam profile and game details must be
public. Soul King polls Steam every `STEAM_POLL_MINUTES` minutes (default 5),
announces session starts/ends, and announces newly unlocked achievements from
recently played games. The first achievement sync is a silent baseline so old
achievements do not flood the channel.

Plain-text requests default to a YouTube search link. Choose
`source:spotify` for a Spotify search link.

## Create the Discord application

1. Open the [Discord Developer Portal](https://discord.com/developers/applications).
2. Choose **New Application** and name it something like **Soul King Queue**.
3. Open **Bot**, create/reset the bot token, and keep it secret.
4. No privileged gateway intents are required for manual tracking. Automatic
   Discord activity tracking additionally requires Server Members Intent and
   Presence Intent.
5. Copy the **Application ID** from **General Information**.
6. Generate an invite URL:

   ```bash
   python3 invite_url.py <application_id>
   ```

7. Open the URL and add the bot to the server. The invite requests only:
   View Channel, Send Messages, Embed Links, Read Message History, and
   Use Application Commands.

## Configure and run

The included `.env.example` already contains Soul King Queue's application ID
(`1577988330585464982`) and server ID (`670500293858820117`). Copy it to
`.env`, then add only the bot token.

### macOS/Linux

```bash
cd soul-king-queue-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# Edit .env and set DISCORD_TOKEN
.venv/bin/python bot.py
```

### Windows PowerShell

```powershell
cd soul-king-queue-bot
py -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set DISCORD_TOKEN
.\.venv\Scripts\python bot.py
```

Never paste the token into chat, commit `.env`, or share it. If it leaks,
reset it immediately in the Discord Developer Portal.

Setting `DISCORD_GUILD_ID` makes slash commands appear in that server almost
immediately. Without it, commands sync globally and may take longer to show.

## Run continuously with systemd (user service)

After `.env` is configured and dependencies are installed:

```bash
mkdir -p ~/.config/systemd/user
cp soul-king-queue.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now soul-king-queue.service
systemctl --user status soul-king-queue.service
```

Queue state is stored in `data/queues.json` and survives restarts.

## Updates via GitHub (Windows)

Once this folder is a clone of the private GitHub repo, just double-click
`start-soul-king.bat`: it pulls the latest patches (`git pull --ff-only`),
refreshes dependencies, then starts the bot. If the pull fails (offline,
local edits), it says so and starts the current version anyway.

`.env` (token, Steam key), `.venv`, and `data/` are git-ignored and stay
only on your PC — patches never overwrite them. To switch an existing
unzipped copy over: clone the repo to a new folder, copy `.env` and `data/`
from the old folder into it, recreate `.venv`, and run the launcher.

## Tests

```bash
python3 -m unittest discover -s tests -v
```
