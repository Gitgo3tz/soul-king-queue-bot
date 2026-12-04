from __future__ import annotations

import json
import os
import random
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Track:
    title: str
    url: str
    source: str
    requested_by_id: int
    requested_by_name: str
    thumbnail_url: str | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=utc_now)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Track":
        return cls(
            title=str(data["title"]),
            url=str(data["url"]),
            source=str(data["source"]),
            requested_by_id=int(data["requested_by_id"]),
            requested_by_name=str(data["requested_by_name"]),
            thumbnail_url=data.get("thumbnail_url"),
            id=str(data.get("id") or uuid.uuid4().hex),
            created_at=str(data.get("created_at") or utc_now()),
        )


@dataclass
class GuildQueue:
    current: Track | None = None
    upcoming: list[Track] = field(default_factory=list)
    history: list[Track] = field(default_factory=list)
    skip_votes: set[int] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "current": asdict(self.current) if self.current else None,
            "upcoming": [asdict(track) for track in self.upcoming],
            "history": [asdict(track) for track in self.history[-50:]],
            "skip_votes": sorted(self.skip_votes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GuildQueue":
        current = data.get("current")
        return cls(
            current=Track.from_dict(current) if current else None,
            upcoming=[Track.from_dict(item) for item in data.get("upcoming", [])],
            history=[Track.from_dict(item) for item in data.get("history", [])][-50:],
            skip_votes={int(user_id) for user_id in data.get("skip_votes", [])},
        )


class QueueStore:
    """Small JSON-backed, per-server queue store.

    The bot is intended for one or a few private servers, so a local JSON file
    keeps deployment simple while still surviving restarts.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._queues: dict[str, GuildQueue] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            backup = self.path.with_suffix(self.path.suffix + ".broken")
            try:
                self.path.replace(backup)
            except OSError:
                pass
            return
        if isinstance(raw, dict):
            for guild_id, data in raw.items():
                if isinstance(data, dict):
                    try:
                        self._queues[str(guild_id)] = GuildQueue.from_dict(data)
                    except (KeyError, TypeError, ValueError):
                        continue

    def _save_locked(self) -> None:
        payload = {guild_id: queue.to_dict() for guild_id, queue in self._queues.items()}
        temp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(temp_path, self.path)

    def get(self, guild_id: int) -> GuildQueue:
        with self._lock:
            return self._queues.setdefault(str(guild_id), GuildQueue())

    def add(self, guild_id: int, track: Track) -> tuple[GuildQueue, bool, int]:
        """Add a track. Returns (queue, became_current, upcoming_position)."""
        with self._lock:
            queue = self.get(guild_id)
            if queue.current is None:
                queue.current = track
                queue.skip_votes.clear()
                self._save_locked()
                return queue, True, 0
            queue.upcoming.append(track)
            self._save_locked()
            return queue, False, len(queue.upcoming)

    def advance(self, guild_id: int) -> tuple[Track | None, Track | None]:
        """Move current to history and promote the next track."""
        with self._lock:
            queue = self.get(guild_id)
            previous = queue.current
            if previous is not None:
                queue.history.append(previous)
                queue.history = queue.history[-50:]
            queue.current = queue.upcoming.pop(0) if queue.upcoming else None
            queue.skip_votes.clear()
            self._save_locked()
            return previous, queue.current

    def remove_upcoming(self, guild_id: int, position: int) -> Track | None:
        with self._lock:
            queue = self.get(guild_id)
            if position < 1 or position > len(queue.upcoming):
                return None
            removed = queue.upcoming.pop(position - 1)
            self._save_locked()
            return removed

    def clear_upcoming(self, guild_id: int) -> int:
        with self._lock:
            queue = self.get(guild_id)
            count = len(queue.upcoming)
            queue.upcoming.clear()
            self._save_locked()
            return count

    def shuffle(self, guild_id: int) -> int:
        with self._lock:
            queue = self.get(guild_id)
            random.shuffle(queue.upcoming)
            self._save_locked()
            return len(queue.upcoming)

    def vote_skip(self, guild_id: int, user_id: int) -> tuple[int, bool]:
        """Record a skip vote. Returns (vote_count, was_new_vote)."""
        with self._lock:
            queue = self.get(guild_id)
            if queue.current is None:
                return 0, False
            was_new = user_id not in queue.skip_votes
            queue.skip_votes.add(user_id)
            self._save_locked()
            return len(queue.skip_votes), was_new
