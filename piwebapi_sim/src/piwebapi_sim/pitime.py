"""PI time expressions ("*", "*-1d", "t+8h", ISO 8601) and intervals ("1h", "1.5 hours")."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

UTC = timezone.utc

_UNITS = {
    "ms": 0.001, "millisecond": 0.001, "milliseconds": 0.001,
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "d": 86400, "day": 86400, "days": 86400,
    "w": 604800, "week": 604800, "weeks": 604800,
}
_INTERVAL = re.compile(r"^\s*(\d+(?:\.\d+)?|\.\d+)\s*([a-zA-Z]+)\s*$")
_BASE = re.compile(r"^\s*(\*|today|yesterday|t|y)(?![a-zA-Z])(.*)$", re.IGNORECASE)
_TERM = re.compile(r"\s*([+-])\s*(\d+(?:\.\d+)?|\.\d+)\s*([a-zA-Z]+)")


def parse_interval(expr: str) -> timedelta:
    m = _INTERVAL.match(_parse_interval_input(expr or ""))
    if not m:
        raise ValueError(f"Invalid interval '{expr}'.")
    num, unit = float(m.group(1)), m.group(2).lower()
    if unit not in _UNITS or num <= 0:
        raise ValueError(f"Invalid interval '{expr}'.")
    try:
        delta = timedelta(seconds=num * _UNITS[unit])
    except OverflowError:
        raise ValueError(f"Interval '{expr}' is too large.") from None
    if delta <= timedelta(0):
        raise ValueError(f"Interval '{expr}' is smaller than one microsecond.")
    return delta


def _parse_interval_input(expr) -> str:
    if not isinstance(expr, str):
        raise ValueError(f"Interval must be a string, got '{expr}'.")
    return expr


def _offsets(rest: str, expr: str) -> timedelta:
    total = timedelta()
    pos = 0
    for m in _TERM.finditer(rest):
        if m.start() != pos:
            raise ValueError(f"Invalid time expression '{expr}'.")
        sign, num, unit = m.groups()
        unit = unit.lower()
        if unit not in _UNITS:
            raise ValueError(f"Invalid time expression '{expr}'.")
        try:
            delta = timedelta(seconds=float(num) * _UNITS[unit])
            total += delta if sign == "+" else -delta
        except OverflowError:
            raise ValueError(f"Time expression '{expr}' is out of range.") from None
        pos = m.end()
    if rest[pos:].strip():
        raise ValueError(f"Invalid time expression '{expr}'.")
    return total


def parse_time(expr: str, now: datetime | None = None) -> datetime:
    """Parse a PI time expression into an aware UTC datetime. `t`/`y` are UTC midnight."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if not isinstance(expr, str):
        raise ValueError(f"Time must be a string (PI time expression or ISO 8601), got '{expr}'.")
    if not expr.strip():
        raise ValueError("Time expression is empty.")
    m = _BASE.match(expr)
    if m:
        base, rest = m.group(1).lower(), m.group(2)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = {"*": now, "t": midnight, "today": midnight,
                 "y": midnight - timedelta(days=1), "yesterday": midnight - timedelta(days=1)}[base]
        try:
            return start + _offsets(rest, expr)
        except OverflowError:
            raise ValueError(f"Time expression '{expr}' is out of range.") from None
    try:
        dt = datetime.fromisoformat(expr.strip())
    except ValueError:
        raise ValueError(f"Invalid time expression '{expr}'.") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def format_time(dt: datetime) -> str:
    dt = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    s = dt.strftime("%Y-%m-%dT%H:%M:%S")
    if dt.microsecond:
        s += ("." + f"{dt.microsecond:06d}").rstrip("0")
    return s + "Z"
