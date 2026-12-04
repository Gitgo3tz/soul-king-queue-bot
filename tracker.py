"""Persistent achievement and play-session tracking for Soul King Queue."""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class SessionResult:
    game: str
    started_at: float
    ended_at: float | None = None
    source: str = "manual"

    @property
    def duration_seconds(self) -> float:
        end = self.ended_at if self.ended_at is not None else time.time()
        return max(0.0, end - self.started_at)


class TrackerStore:
    """JSON-backed per-guild tracker.

    Data shape:
    {
      "guilds": {
        "<guild_id>": {
          "hype_channel_id": 123,
          "users": {
            "<user_id>": {
              "name": "Friend",
              "active_session": {...} | null,
              "sessions": [...],
              "achievements": [...]
            }
          }
        }
      }
    }
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = {"guilds": {}}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(loaded, dict) and isinstance(loaded.get("guilds"), dict):
            self.data = loaded

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=".tracker-", suffix=".json"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def _guild(self, guild_id: int) -> dict[str, Any]:
        guilds = self.data.setdefault("guilds", {})
        return guilds.setdefault(str(guild_id), {"users": {}})

    def _user(self, guild_id: int, user_id: int, name: str) -> dict[str, Any]:
        guild = self._guild(guild_id)
        users = guild.setdefault("users", {})
        user = users.setdefault(
            str(user_id),
            {"name": name, "active_session": None, "sessions": [], "achievements": []},
        )
        user["name"] = name
        user.setdefault("active_session", None)
        user.setdefault("sessions", [])
        user.setdefault("achievements", [])
        return user

    def set_hype_channel(self, guild_id: int, channel_id: int) -> None:
        self._guild(guild_id)["hype_channel_id"] = channel_id
        self.save()

    def hype_channel_id(self, guild_id: int) -> int | None:
        value = self._guild(guild_id).get("hype_channel_id")
        return int(value) if value else None

    def start_session(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        game: str,
        source: str = "manual",
        now: float | None = None,
    ) -> tuple[SessionResult, SessionResult | None]:
        """Start a session. Returns (new session, previous ended session)."""
        timestamp = time.time() if now is None else now
        user = self._user(guild_id, user_id, name)
        previous = None
        active = user.get("active_session")
        if active:
            if str(active.get("game", "")).casefold() == game.casefold():
                return (
                    SessionResult(
                        game=str(active["game"]),
                        started_at=float(active["started_at"]),
                        source=str(active.get("source", source)),
                    ),
                    None,
                )
            previous = self._finish_active(user, timestamp)
        session = {
            "game": game,
            "started_at": timestamp,
            "ended_at": None,
            "source": source,
        }
        user["active_session"] = session
        self.save()
        return SessionResult(game, timestamp, None, source), previous

    def _finish_active(self, user: dict[str, Any], timestamp: float) -> SessionResult | None:
        active = user.get("active_session")
        if not active:
            return None
        active = dict(active)
        active["ended_at"] = timestamp
        user.setdefault("sessions", []).append(active)
        user["active_session"] = None
        return SessionResult(
            game=str(active["game"]),
            started_at=float(active["started_at"]),
            ended_at=timestamp,
            source=str(active.get("source", "manual")),
        )

    def end_session(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        now: float | None = None,
    ) -> SessionResult | None:
        timestamp = time.time() if now is None else now
        user = self._user(guild_id, user_id, name)
        result = self._finish_active(user, timestamp)
        if result:
            self.save()
        return result

    def add_achievement(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        title: str,
        game: str | None = None,
        awarded_by: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        timestamp = time.time() if now is None else now
        user = self._user(guild_id, user_id, name)
        achievement = {
            "title": title,
            "game": game,
            "awarded_by": awarded_by,
            "created_at": timestamp,
        }
        user.setdefault("achievements", []).append(achievement)
        self.save()
        return achievement

    def profile(self, guild_id: int, user_id: int, name: str) -> dict[str, Any]:
        user = self._user(guild_id, user_id, name)
        sessions = list(user.get("sessions", []))
        total_seconds = sum(
            max(0.0, float(s.get("ended_at") or s["started_at"]) - float(s["started_at"]))
            for s in sessions
        )
        active = user.get("active_session")
        if active:
            total_seconds += max(0.0, time.time() - float(active["started_at"]))
        games: dict[str, int] = {}
        for session in sessions:
            game = str(session.get("game", "Unknown"))
            games[game] = games.get(game, 0) + 1
        if active:
            game = str(active.get("game", "Unknown"))
            games[game] = games.get(game, 0) + 1
        favorite_game = max(games, key=games.get) if games else None
        return {
            "name": name,
            "session_count": len(sessions) + (1 if active else 0),
            "total_seconds": total_seconds,
            "achievement_count": len(user.get("achievements", [])),
            "achievements": list(user.get("achievements", []))[-5:],
            "active_session": active,
            "favorite_game": favorite_game,
        }

    def active_sessions(self, guild_id: int) -> list[tuple[int, str, dict[str, Any]]]:
        guild = self._guild(guild_id)
        result = []
        for user_id, user in guild.get("users", {}).items():
            active = user.get("active_session")
            if active:
                result.append((int(user_id), str(user.get("name", "Friend")), active))
        return sorted(result, key=lambda item: float(item[2]["started_at"]))

    def leaderboard(self, guild_id: int, metric: str, limit: int = 10) -> list[tuple[int, str, float]]:
        guild = self._guild(guild_id)
        rows: list[tuple[int, str, float]] = []
        for user_id, user in guild.get("users", {}).items():
            sessions = list(user.get("sessions", []))
            active = user.get("active_session")
            if metric == "achievements":
                value = float(len(user.get("achievements", [])))
            elif metric == "sessions":
                value = float(len(sessions) + (1 if active else 0))
            else:  # playtime
                value = sum(
                    max(
                        0.0,
                        float(s.get("ended_at") or s["started_at"])
                        - float(s["started_at"]),
                    )
                    for s in sessions
                )
                if active:
                    value += max(0.0, time.time() - float(active["started_at"]))
            if value > 0:
                rows.append((int(user_id), str(user.get("name", "Friend")), value))
        return sorted(rows, key=lambda row: row[2], reverse=True)[:limit]


    def register_streamer(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        platform: str,
        channel_url: str,
    ) -> dict[str, Any]:
        user = self._user(guild_id, user_id, name)
        streamer = {
            "platform": platform,
            "channel_url": channel_url,
            "active_stream": user.get("streamer", {}).get("active_stream")
            if isinstance(user.get("streamer"), dict)
            else None,
        }
        user["streamer"] = streamer
        self.save()
        return streamer

    def remove_streamer(self, guild_id: int, user_id: int, name: str) -> bool:
        user = self._user(guild_id, user_id, name)
        existed = "streamer" in user
        user.pop("streamer", None)
        if existed:
            self.save()
        return existed

    def streamer(self, guild_id: int, user_id: int, name: str) -> dict[str, Any] | None:
        user = self._user(guild_id, user_id, name)
        streamer = user.get("streamer")
        return streamer if isinstance(streamer, dict) else None

    def streamers(self, guild_id: int) -> list[tuple[int, str, dict[str, Any]]]:
        guild = self._guild(guild_id)
        result = []
        for user_id, user in guild.get("users", {}).items():
            streamer = user.get("streamer")
            if isinstance(streamer, dict):
                result.append(
                    (int(user_id), str(user.get("name", "Friend")), streamer)
                )
        return sorted(result, key=lambda item: item[1].casefold())

    def mark_stream_live(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        title: str,
        url: str | None,
        now: float | None = None,
    ) -> bool:
        """Mark a registered streamer live. Returns True only for a new shoutout."""
        user = self._user(guild_id, user_id, name)
        streamer = user.get("streamer")
        if not isinstance(streamer, dict):
            return False
        key = url or title
        active = streamer.get("active_stream")
        if isinstance(active, dict) and active.get("key") == key:
            return False
        streamer["active_stream"] = {
            "key": key,
            "title": title,
            "url": url,
            "started_at": time.time() if now is None else now,
        }
        self.save()
        return True

    def mark_stream_offline(
        self, guild_id: int, user_id: int, name: str
    ) -> dict[str, Any] | None:
        user = self._user(guild_id, user_id, name)
        streamer = user.get("streamer")
        if not isinstance(streamer, dict):
            return None
        active = streamer.get("active_stream")
        if not isinstance(active, dict):
            return None
        streamer["active_stream"] = None
        self.save()
        return active


    def link_steam(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        steam_id: str,
        persona_name: str | None = None,
        profile_url: str | None = None,
        avatar_url: str | None = None,
    ) -> dict[str, Any]:
        user = self._user(guild_id, user_id, name)
        existing = user.get("steam") if isinstance(user.get("steam"), dict) else {}
        steam = {
            "steam_id": steam_id,
            "persona_name": persona_name,
            "profile_url": profile_url,
            "avatar_url": avatar_url,
            "current_game_id": existing.get("current_game_id"),
            "current_game_name": existing.get("current_game_name"),
            "known_achievements": existing.get("known_achievements", {}),
            "achievement_baseline_complete": existing.get(
                "achievement_baseline_complete", False
            ),
            "last_checked_at": existing.get("last_checked_at"),
        }
        user["steam"] = steam
        self.save()
        return steam

    def unlink_steam(self, guild_id: int, user_id: int, name: str) -> bool:
        user = self._user(guild_id, user_id, name)
        existed = "steam" in user
        user.pop("steam", None)
        if existed:
            self.save()
        return existed

    def steam_profile(
        self, guild_id: int, user_id: int, name: str
    ) -> dict[str, Any] | None:
        user = self._user(guild_id, user_id, name)
        steam = user.get("steam")
        return steam if isinstance(steam, dict) else None

    def steam_users(self, guild_id: int) -> list[tuple[int, str, dict[str, Any]]]:
        guild = self._guild(guild_id)
        result = []
        for user_id, user in guild.get("users", {}).items():
            steam = user.get("steam")
            if isinstance(steam, dict) and steam.get("steam_id"):
                result.append((int(user_id), str(user.get("name", "Friend")), steam))
        return sorted(result, key=lambda item: item[1].casefold())

    def all_steam_users(self) -> list[tuple[int, int, str, dict[str, Any]]]:
        result = []
        for guild_id in self.data.get("guilds", {}):
            for user_id, name, steam in self.steam_users(int(guild_id)):
                result.append((int(guild_id), user_id, name, steam))
        return result

    def update_steam_presence(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        game_id: str | None,
        game_name: str | None,
        persona_name: str | None = None,
        profile_url: str | None = None,
        avatar_url: str | None = None,
        now: float | None = None,
    ) -> list[tuple[str, SessionResult]]:
        """Update Steam presence and return session start/end events."""
        timestamp = time.time() if now is None else now
        user = self._user(guild_id, user_id, name)
        steam = user.get("steam")
        if not isinstance(steam, dict):
            return []
        if persona_name:
            steam["persona_name"] = persona_name
        if profile_url:
            steam["profile_url"] = profile_url
        if avatar_url:
            steam["avatar_url"] = avatar_url
        steam["last_checked_at"] = timestamp

        previous_game_id = steam.get("current_game_id")
        previous_game_name = steam.get("current_game_name")
        events: list[tuple[str, SessionResult]] = []

        if previous_game_id and previous_game_id != game_id:
            active = user.get("active_session")
            if active and active.get("source") == "steam":
                ended = self._finish_active(user, timestamp)
                if ended:
                    events.append(("ended", ended))

        if game_id and game_name and previous_game_id != game_id:
            active = user.get("active_session")
            if not active:
                session, _previous = self.start_session(
                    guild_id,
                    user_id,
                    name,
                    game_name,
                    source="steam",
                    now=timestamp,
                )
                events.append(("started", session))
            elif str(active.get("game", "")).casefold() != game_name.casefold():
                session, previous = self.start_session(
                    guild_id,
                    user_id,
                    name,
                    game_name,
                    source="steam",
                    now=timestamp,
                )
                if previous:
                    events.append(("ended", previous))
                events.append(("started", session))

        steam["current_game_id"] = game_id
        steam["current_game_name"] = game_name
        self.save()
        return events

    def record_steam_achievements(
        self,
        guild_id: int,
        user_id: int,
        name: str,
        app_id: int,
        game_name: str,
        achievements: list[dict[str, Any]],
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Record unlocked Steam achievements; first sync is a silent baseline."""
        timestamp = time.time() if now is None else now
        user = self._user(guild_id, user_id, name)
        steam = user.get("steam")
        if not isinstance(steam, dict):
            return []
        known_by_app = steam.setdefault("known_achievements", {})
        known = set(known_by_app.get(str(app_id), []))
        baseline_complete = bool(steam.get("achievement_baseline_complete"))
        new_achievements: list[dict[str, Any]] = []

        for achievement in achievements:
            if not achievement.get("achieved"):
                continue
            api_name = str(achievement.get("apiname") or achievement.get("name") or "")
            if not api_name or api_name in known:
                continue
            known.add(api_name)
            title = str(achievement.get("name") or api_name)
            unlock_time = achievement.get("unlocktime") or timestamp
            record = {
                "title": title,
                "game": game_name,
                "awarded_by": "Steam",
                "created_at": float(unlock_time),
                "source": "steam",
                "app_id": app_id,
                "api_name": api_name,
                "description": achievement.get("description"),
            }
            user.setdefault("achievements", []).append(record)
            if baseline_complete:
                new_achievements.append(record)

        known_by_app[str(app_id)] = sorted(known)
        self.save()
        return new_achievements

    def complete_steam_achievement_baseline(
        self, guild_id: int, user_id: int, name: str
    ) -> None:
        user = self._user(guild_id, user_id, name)
        steam = user.get("steam")
        if isinstance(steam, dict) and not steam.get("achievement_baseline_complete"):
            steam["achievement_baseline_complete"] = True
            self.save()


def format_duration(seconds: float) -> str:
    total_minutes = int(seconds // 60)
    hours, minutes = divmod(total_minutes, 60)
    if hours and minutes:
        return f"{hours}h {minutes}m"
    if hours:
        return f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return "under a minute"
