"""Lightweight JSON state persistence to prevent duplicate Gameweek reminders."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ReminderState:
    """Stores sent Gameweek IDs in a local JSON file."""

    def __init__(self, path: str | Path = "state.json") -> None:
        self.path = Path(path)

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"sent_gameweeks": [], "last_sent_at": None}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"sent_gameweeks": [], "last_sent_at": None}
            data.setdefault("sent_gameweeks", [])
            data.setdefault("last_sent_at", None)
            return data
        except (OSError, json.JSONDecodeError):
            return {"sent_gameweeks": [], "last_sent_at": None}

    def has_sent(self, event_id: int) -> bool:
        data = self._load()
        return int(event_id) in {int(gw) for gw in data.get("sent_gameweeks", [])}

    def mark_sent(self, event_id: int, sent_at: datetime | None = None) -> None:
        data = self._load()
        sent = sorted({int(gw) for gw in data.get("sent_gameweeks", [])} | {int(event_id)})
        timestamp = (sent_at or datetime.now(timezone.utc)).isoformat()
        payload = {
            "sent_gameweeks": sent,
            "last_sent_gameweek": int(event_id),
            "last_sent_at": timestamp,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def summary(self) -> dict[str, Any]:
        return self._load()
