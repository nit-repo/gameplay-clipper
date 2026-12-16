"""Persistent per-day request budget (Gemini free tier resets at midnight Pacific)."""
from __future__ import annotations
import datetime as dt
import json
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:                       # tzdata missing: fixed offset is off by 1 h during DST, which is fine here
    PACIFIC = dt.timezone(dt.timedelta(hours=-8))


class DailyBudget:
    def __init__(self, path, limit: int, now=None):
        self.path, self.limit, self._now = Path(path), int(limit), now or (lambda: dt.datetime.now(PACIFIC))

    def _day(self):
        return self._now().date().isoformat()

    def used(self) -> int:
        try:
            d = json.loads(self.path.read_text())
            return int(d["count"]) if d.get("day") == self._day() else 0
        except Exception:
            return 0

    def left(self) -> int:
        return max(0, self.limit - self.used())

    def take(self) -> bool:
        """Reserve one request. False when today's budget is spent."""
        if self.left() <= 0:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"day": self._day(), "count": self.used() + 1}))
        return True
