"""Small Steam Web API client for Soul King Queue."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import aiohttp

STEAM_API_BASE = "https://api.steampowered.com"


def parse_steam_profile_input(value: str) -> tuple[str, str] | None:
    """Return ('steamid', id) or ('vanity', name) from user input."""
    text = value.strip()
    if re.fullmatch(r"7656119\d{10}", text):
        return "steamid", text

    if "steamcommunity.com" in text:
        if not text.startswith(("http://", "https://")):
            text = f"https://{text}"
        path = urlparse(text).path.strip("/")
        parts = [part for part in path.split("/") if part]
        if len(parts) >= 2 and parts[0] == "profiles" and re.fullmatch(
            r"7656119\d{10}", parts[1]
        ):
            return "steamid", parts[1]
        if len(parts) >= 2 and parts[0] == "id":
            return "vanity", parts[1]
        return None

    if re.fullmatch(r"[A-Za-z0-9_-]{2,64}", text):
        return "vanity", text
    return None


class SteamClient:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key.strip()

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any] | None:
        timeout = aiohttp.ClientTimeout(total=10)
        query = {"key": self.api_key, **params}
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(
                    f"{STEAM_API_BASE}{path}", params=query
                ) as response:
                    if response.status != 200:
                        return None
                    data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    async def resolve_steam_id(self, value: str) -> str | None:
        parsed = parse_steam_profile_input(value)
        if not parsed:
            return None
        kind, identifier = parsed
        if kind == "steamid":
            return identifier
        data = await self._get(
            "/ISteamUser/ResolveVanityURL/v1/", {"vanityurl": identifier}
        )
        response = data.get("response", {}) if data else {}
        if response.get("success") == 1 and response.get("steamid"):
            return str(response["steamid"])
        return None

    async def player_summaries(
        self, steam_ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        if not steam_ids:
            return {}
        data = await self._get(
            "/ISteamUser/GetPlayerSummaries/v2/",
            {"steamids": ",".join(steam_ids[:100])},
        )
        players = data.get("response", {}).get("players", []) if data else []
        return {
            str(player["steamid"]): player
            for player in players
            if isinstance(player, dict) and player.get("steamid")
        }

    async def recently_played_games(self, steam_id: str) -> list[dict[str, Any]]:
        data = await self._get(
            "/IPlayerService/GetRecentlyPlayedGames/v1/",
            {"steamid": steam_id, "count": 10},
        )
        games = data.get("response", {}).get("games", []) if data else []
        return [game for game in games if isinstance(game, dict)]

    async def player_achievements(
        self, steam_id: str, app_id: int
    ) -> list[dict[str, Any]] | None:
        data = await self._get(
            "/ISteamUserStats/GetPlayerAchievements/v1/",
            {"steamid": steam_id, "appid": app_id, "l": "english"},
        )
        stats = data.get("playerstats", {}) if data else {}
        if not stats.get("success"):
            return None
        achievements = stats.get("achievements", [])
        return [item for item in achievements if isinstance(item, dict)]
