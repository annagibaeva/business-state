"""Time handling. Every timestamp in this system is IST and timezone-aware.

Library code never calls `datetime.now()` — callers pass `now` explicitly.
That is what makes fixtures and tests deterministic.
"""

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def ist(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    """Build a timezone-aware IST datetime."""
    return datetime(year, month, day, hour, minute, tzinfo=IST)


def hours_between(earlier: datetime, later: datetime) -> float:
    """Positive hours from `earlier` to `later`. Clamped at zero."""
    return max(0.0, (later - earlier).total_seconds() / 3600.0)
