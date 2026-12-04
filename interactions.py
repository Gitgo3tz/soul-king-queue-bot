"""Playful Brook-inspired social interaction lines and helpers."""

from __future__ import annotations

import hashlib
import random

GREETINGS = (
    "Yohohoho! Good day, {name}! My heart is delighted to see you—though I have no heart. Skull joke!",
    "Ah, {name}! A pleasure, as always. Shall we have tea and a song?",
    "Yohohoho! {name}, your arrival has put a spring in my step. Not bad for a skeleton!",
    "Good day, {name}! I would tip my hat, but my afro has claimed it.",
)

SKULL_JOKES = (
    "I would tell you a joke about my heart, but I haven't the heart. Skull joke!",
    "My eyes lit up when I saw you—though I have no eyes. Skull joke!",
    "I am so excited, I can feel it in my bones. Literally. Skull joke!",
    "I used to be afraid of ghosts, but then I became rather spirited myself. Yohohoho!",
    "My stomach is growling—though I have no stomach. Skull joke!",
    "I would lend you a hand, but I need both for the violin. Skull joke!",
)

COMPLIMENTS = (
    "{target}, your presence improves the room like a perfect violin solo.",
    "{target}, you have the kind of charm that could make a skeleton blush. Yohohoho!",
    "{target}, splendid energy today. Even my afro is standing a little taller.",
    "{target}, you are a true friend of the Soul King. Tea is on me.",
    "{target}, your taste is impeccable and your timing is musical.",
)

TEA_LINES = (
    "{actor} pours {target} a proper cup of tea. Milk? Sugar? A skull joke?",
    "Yohohoho! {actor} has served {target} tea with impeccable gentlemanly flair.",
    "{actor} presents {target} with tea and a dramatic bow.",
)

HIGH_FIVE_LINES = (
    "{actor} gives {target} a rattling high-five. Yohohoho!",
    "{actor} and {target} high-five so hard, the bones applaud.",
    "A splendid high-five from {actor} to {target}! My palm is tingling—though I have no palm.",
)

HUG_LINES = (
    "{actor} gives {target} a warm hug. Mind the ribs—mine are rather exposed.",
    "{actor} embraces {target} with gentlemanly enthusiasm. Yohohoho!",
    "A heartfelt hug from {actor} to {target}, though the heart is metaphorical.",
)

DUEL_LINES = (
    "{winner} wins the duel with a flourish worthy of the Soul King!",
    "After a dramatic clash of imaginary swords, {winner} takes the victory!",
    "{winner} wins! {loser} fought bravely and shall receive tea as consolation.",
)

VIBE_LINES = (
    "{target}'s vibe is immaculate. The afro approves.",
    "{target} is radiating main-character energy today.",
    "{target}'s vibe is mysterious, musical, and slightly haunted.",
    "{target} needs tea, a song, and perhaps a dramatic entrance.",
    "{target}'s vibe could make a skeleton dance. Yohohoho!",
)

ASK_BROOK_ANSWERS = (
    "Yohohoho! The bones say yes.",
    "Most certainly, my friend.",
    "The tea leaves are unclear. Ask again after a song.",
    "I would not bet my afro on it.",
    "Alas, the answer appears to be no.",
    "Signs point to yes, with dramatic flair.",
    "My skull says maybe. My heart would agree, if I had one.",
    "Absolutely not. Even my bones object.",
)


def choose(lines: tuple[str, ...], rng: random.Random | None = None) -> str:
    return (rng or random).choice(lines)


def greeting(name: str, rng: random.Random | None = None) -> str:
    return choose(GREETINGS, rng).format(name=name)


def compliment(target: str, rng: random.Random | None = None) -> str:
    return choose(COMPLIMENTS, rng).format(target=target)


def tea(actor: str, target: str, rng: random.Random | None = None) -> str:
    return choose(TEA_LINES, rng).format(actor=actor, target=target)


def high_five(actor: str, target: str, rng: random.Random | None = None) -> str:
    return choose(HIGH_FIVE_LINES, rng).format(actor=actor, target=target)


def hug(actor: str, target: str, rng: random.Random | None = None) -> str:
    return choose(HUG_LINES, rng).format(actor=actor, target=target)


def duel(actor: str, target: str, rng: random.Random | None = None) -> str:
    chooser = rng or random
    winner, loser = chooser.sample((actor, target), 2)
    return choose(DUEL_LINES, rng).format(winner=winner, loser=loser)


def vibe_check(target: str, rng: random.Random | None = None) -> str:
    return choose(VIBE_LINES, rng).format(target=target)


def ask_brook(rng: random.Random | None = None) -> str:
    return choose(ASK_BROOK_ANSWERS, rng)


SESSION_START_LINES = (
    "Yohohoho! {user} has taken the stage in **{game}**. Let the performance begin!",
    "All eyes on {user}! A new **{game}** session has begun. Skull joke later—victory first!",
    "{user} is now playing **{game}**. My bones are rattling with anticipation!",
)

SESSION_END_LINES = (
    "Bravo, {user}! **{game}** session complete after {duration}. Tea is well earned.",
    "Yohohoho! {user} leaves the **{game}** stage after {duration}. A splendid performance!",
    "{user} wrapped up **{game}** in {duration}. The audience demands an encore!",
)

ACHIEVEMENT_LINES = (
    "Yohohoho! {user} unlocked **{title}**{game_text}. A legendary performance!",
    "Bravo! {user} earned **{title}**{game_text}. Even my afro is applauding!",
    "The Soul King salutes {user} for **{title}**{game_text}!",
)

HYPE_LINES = (
    "Yohohoho! {user}, the stage is yours. Show them what a legend looks like!",
    "{user}, my bones believe in you. Go claim that victory!",
    "All aboard the hype train for {user}! Next stop: glory!",
    "{user}, play like the Soul King is watching—because he is. Yohohoho!",
)


def session_start(user: str, game: str, rng: random.Random | None = None) -> str:
    return choose(SESSION_START_LINES, rng).format(user=user, game=game)


def session_end(
    user: str, game: str, duration: str, rng: random.Random | None = None
) -> str:
    return choose(SESSION_END_LINES, rng).format(
        user=user, game=game, duration=duration
    )


def achievement(
    user: str, title: str, game: str | None = None, rng: random.Random | None = None
) -> str:
    game_text = f" in **{game}**" if game else ""
    return choose(ACHIEVEMENT_LINES, rng).format(
        user=user, title=title, game_text=game_text
    )


def hype(user: str, rng: random.Random | None = None) -> str:
    return choose(HYPE_LINES, rng).format(user=user)


STREAM_LIVE_LINES = (
    "Yohohoho! {user} is LIVE! The Soul King demands an audience!",
    "All aboard! {user} just went live. Bring the hype and mind the bones!",
    "The stage lights are on—{user} is live! Let the performance begin!",
)

STREAM_END_LINES = (
    "Bravo, {user}! The stream has ended. Tea and applause are well earned.",
    "Yohohoho! {user} has left the stage. What a performance!",
)


def stream_live(user: str, rng: random.Random | None = None) -> str:
    return choose(STREAM_LIVE_LINES, rng).format(user=user)


def stream_end(user: str, rng: random.Random | None = None) -> str:
    return choose(STREAM_END_LINES, rng).format(user=user)


def ship_percentage(first_id: int, second_id: int) -> int:
    """Stable, order-independent compatibility percentage for two Discord IDs."""
    low, high = sorted((first_id, second_id))
    digest = hashlib.sha256(f"soul-king-ship:{low}:{high}".encode()).digest()
    return int.from_bytes(digest[:2], "big") % 101


def ship_line(first: str, second: str, percentage: int) -> str:
    if percentage >= 90:
        verdict = "A legendary duet! Even my afro is applauding."
    elif percentage >= 70:
        verdict = "Splendid harmony. Tea for two?"
    elif percentage >= 45:
        verdict = "A promising melody with a few dramatic pauses."
    elif percentage >= 20:
        verdict = "The rhythm needs work, but friendship remains in tune."
    else:
        verdict = "Alas, these instruments are playing different songs."
    return f"Yohohoho! {first} + {second}: **{percentage}%**\n{verdict}"
