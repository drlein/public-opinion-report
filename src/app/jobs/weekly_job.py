from __future__ import annotations

from datetime import datetime, timedelta


def previous_week_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now()
    this_monday = datetime(now.year, now.month, now.day) - timedelta(days=now.weekday())
    start = this_monday - timedelta(days=7)
    end = this_monday - timedelta(seconds=1)
    return start, end
