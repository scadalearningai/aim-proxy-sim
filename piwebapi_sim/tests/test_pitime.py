from datetime import datetime, timedelta, timezone

import pytest

from piwebapi_sim.pitime import format_time, parse_interval, parse_time

NOW = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
UTC = timezone.utc


@pytest.mark.parametrize("expr,expected", [
    ("*", NOW),
    ("*-1d", NOW - timedelta(days=1)),
    ("*-1h-30m", NOW - timedelta(minutes=90)),
    ("t", datetime(2026, 12, 18, tzinfo=UTC)),
    ("y", datetime(2026, 12, 17, tzinfo=UTC)),
    ("today", datetime(2026, 12, 18, tzinfo=UTC)),
    ("t+8h", datetime(2026, 12, 18, 8, tzinfo=UTC)),
    ("2026-12-01T00:00:00Z", datetime(2026, 12, 1, tzinfo=UTC)),
    ("2026-12-01T07:00:00+07:00", datetime(2026, 12, 1, tzinfo=UTC)),
    ("2026-12-01", datetime(2026, 12, 1, tzinfo=UTC)),
    (" * - 2h ", NOW - timedelta(hours=2)),
])
def test_parse_time(expr, expected):
    assert parse_time(expr, NOW) == expected


@pytest.mark.parametrize("expr", ["yesterday-ish", "", "*-", "*-1x", "nope"])
def test_parse_time_rejects_garbage(expr):
    with pytest.raises(ValueError):
        parse_time(expr, NOW)


@pytest.mark.parametrize("expr,sec", [
    ("10s", 10), ("5m", 300), ("1h", 3600), ("1d", 86400), ("1.5 hours", 5400), ("500ms", 0.5), ("2w", 1209600),
])
def test_parse_interval(expr, sec):
    assert parse_interval(expr).total_seconds() == sec


@pytest.mark.parametrize("expr", ["0s", "-1h", "abc", "1y"])
def test_parse_interval_rejects(expr):
    with pytest.raises(ValueError):
        parse_interval(expr)


def test_format_time():
    assert format_time(datetime(2026, 12, 18, 8, 0, 5, 250000, tzinfo=UTC)) == "2026-12-18T08:00:05.25Z"
    assert format_time(datetime(2026, 12, 18, 8, tzinfo=UTC)) == "2026-12-18T08:00:00Z"
    assert format_time(datetime(2026, 12, 18, 15, tzinfo=timezone(timedelta(hours=7)))) == "2026-12-18T08:00:00Z"
