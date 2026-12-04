from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote_plus, urlparse

SPOTIFY_TYPES = {"track", "album", "playlist", "episode", "show", "artist"}
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}


@dataclass(frozen=True)
class ParsedLink:
    source: str  # spotify, youtube, spotify_search, youtube_search
    url: str
    title: str
    is_search: bool = False


def _clean_url(value: str) -> str:
    return value.strip().strip("<>")


def parse_spotify(value: str) -> ParsedLink | None:
    value = _clean_url(value)
    uri_match = re.fullmatch(r"spotify:(track|album|playlist|episode|show|artist):([A-Za-z0-9]+)", value)
    if uri_match:
        kind, item_id = uri_match.groups()
        return ParsedLink("spotify", f"https://open.spotify.com/{kind}/{item_id}", f"Spotify {kind}")

    parsed = urlparse(value)
    if parsed.netloc.lower() not in {"open.spotify.com", "www.open.spotify.com"}:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    # Spotify share links may include a locale segment such as /intl-en/.
    if parts and parts[0].startswith("intl-"):
        parts = parts[1:]
    if len(parts) < 2 or parts[0] not in SPOTIFY_TYPES:
        return None
    kind, item_id = parts[0], parts[1]
    if not re.fullmatch(r"[A-Za-z0-9]+", item_id):
        return None
    return ParsedLink("spotify", f"https://open.spotify.com/{kind}/{item_id}", f"Spotify {kind}")


def parse_youtube(value: str) -> ParsedLink | None:
    value = _clean_url(value)
    parsed = urlparse(value)
    host = parsed.netloc.lower()
    if host not in YOUTUBE_HOSTS:
        return None

    query = parse_qs(parsed.query)
    if host.endswith("youtu.be"):
        video_id = parsed.path.strip("/").split("/")[0]
        if video_id:
            return ParsedLink("youtube", f"https://www.youtube.com/watch?v={video_id}", "YouTube video")
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if parts and parts[0] in {"shorts", "live", "embed"} and len(parts) > 1:
        return ParsedLink("youtube", f"https://www.youtube.com/watch?v={parts[1]}", "YouTube video")

    video_id = query.get("v", [None])[0]
    playlist_id = query.get("list", [None])[0]
    if video_id:
        url = f"https://www.youtube.com/watch?v={video_id}"
        if playlist_id:
            url += f"&list={playlist_id}"
        return ParsedLink("youtube", url, "YouTube video")
    if playlist_id:
        return ParsedLink(
            "youtube",
            f"https://www.youtube.com/playlist?list={playlist_id}",
            "YouTube playlist",
        )
    return None


def parse_request(value: str, source: str = "auto") -> ParsedLink | None:
    """Parse a Spotify/YouTube link or turn plain text into a search link."""
    value = value.strip()
    if not value:
        return None

    spotify = parse_spotify(value)
    youtube = parse_youtube(value)

    if source == "spotify":
        if spotify:
            return spotify
        if youtube:
            return None
        return ParsedLink(
            "spotify_search",
            f"https://open.spotify.com/search/{quote_plus(value)}",
            value,
            is_search=True,
        )
    if source == "youtube":
        if youtube:
            return youtube
        if spotify:
            return None
        return ParsedLink(
            "youtube_search",
            f"https://www.youtube.com/results?search_query={quote_plus(value)}",
            value,
            is_search=True,
        )

    if spotify:
        return spotify
    if youtube:
        return youtube
    if value.startswith(("http://", "https://", "spotify:")):
        return None
    # Plain text defaults to YouTube search because it works without an API key
    # and can be pasted into Watch Together. Users can choose Spotify instead.
    return ParsedLink(
        "youtube_search",
        f"https://www.youtube.com/results?search_query={quote_plus(value)}",
        value,
        is_search=True,
    )


def source_label(source: str) -> str:
    return {
        "spotify": "Spotify",
        "spotify_search": "Spotify search",
        "youtube": "YouTube",
        "youtube_search": "YouTube search",
    }.get(source, source)
