"""Application clock.

Every business rule asks clock.now() for the current time and passes it to
SQL explicitly, instead of calling NOW() inside the database. For the live
demo the clock can be moved forward (e.g. +1 hour to start a booked trip,
+20 minutes to trigger a no-show), so time-based rules can be shown without
waiting. Times are stored in UTC (A1 EC-6) and shown in local time (UTC+3).
"""

import datetime as dt
import os

LOCAL_OFFSET = dt.timedelta(hours=int(os.environ.get("LOCAL_UTC_OFFSET_HOURS", "3")))
_offset = dt.timedelta(0)


def now():
    """Current UTC time as a naive datetime (MySQL DATETIME style)."""
    t = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0)
    return t + _offset


def advance(minutes):
    global _offset
    _offset += dt.timedelta(minutes=int(minutes))


def reset():
    global _offset
    _offset = dt.timedelta(0)


def offset_minutes():
    return int(_offset.total_seconds() // 60)


def to_local(value):
    return value + LOCAL_OFFSET if value is not None else None


def from_local(value):
    return value - LOCAL_OFFSET if value is not None else None


def parse_local(text):
    """Parse an <input type=datetime-local> value (local time) into UTC."""
    if not text:
        return None
    return from_local(dt.datetime.fromisoformat(text))


def parse_iso_utc(text):
    """Parse an API timestamp. With an offset/Z it is converted; without one it is taken as UTC."""
    if text is None or text == "":
        return None
    v = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if v.tzinfo is not None:
        v = v.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return v.replace(microsecond=0)
