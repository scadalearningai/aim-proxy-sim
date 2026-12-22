"""Stream data service: generated samples merged with client-written values."""
from __future__ import annotations

import bisect
import math
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import Obj, Store, to_epoch
from .generators import count_times, generate, sample_times, strided_times
from .pitime import format_time, parse_time

UTC = timezone.utc
FLOOR = datetime(1, 1, 2, tzinfo=UTC)          # earliest time searched for a "previous" value
CEIL = datetime(9999, 12, 30, tzinfo=UTC)      # latest time searched for a "next" value
MAX_VALUES = 150000                            # values read per plot bucket set / summary
PLOT_BUCKET_SAMPLE = 2000
LOOKAHEAD = timedelta(days=3650)
NUMERIC_TYPES = {"Float16", "Float32", "Float64", "Int16", "Int32"}
INT_TYPES = {"Int16", "Int32"}
UPDATE_OPTIONS = {"Replace", "Insert", "NoReplace", "ReplaceOnly", "InsertNoCompression", "Remove"}
SUMMARY_TYPES = ["Total", "Average", "Minimum", "Maximum", "Range", "StdDev", "PopulationStdDev", "Count",
                 "PercentGood"]
NO_DATA = {"Name": "No Data", "Value": 248, "IsSystem": True}
_STORED_EXTRA = 1000


@dataclass
class TimedValue:
    ts: datetime
    value: Any
    good: bool = True
    questionable: bool = False
    substituted: bool = False
    annotated: bool = False

    def to_json(self, units: str = "") -> dict:
        return {
            "Timestamp": format_time(self.ts),
            "Value": self.value,
            "UnitsAbbreviation": units,
            "Good": self.good,
            "Questionable": self.questionable,
            "Substituted": self.substituted,
            "Annotated": self.annotated,
        }


def _flag(item: dict, key: str, default: bool) -> bool:
    """A value-quality flag: JSON boolean, or the strings 'true'/'false' (any case)."""
    v = item.get(key, default)
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.strip().lower() in ("true", "false"):
        return v.strip().lower() == "true"
    raise ValueError(f"{key} must be true or false.")


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def _add(t: datetime, delta: timedelta) -> datetime:
    """t + delta, clamped to the supported calendar range."""
    try:
        return min(max(t + delta, FLOOR), CEIL)
    except OverflowError:
        return CEIL if delta > timedelta(0) else FLOOR


def _ptype(point: Obj) -> str:
    return point.props.get("point_type", "Float32")


def _states(point: Obj) -> list[str]:
    return point.props.get("digital_states") or ["Off", "On"]


def _digital(point: Obj, index: int) -> dict:
    states = _states(point)
    if 0 <= index < len(states):
        return {"Name": states[index], "Value": index, "IsSystem": False}
    return {"Name": f"State {index}", "Value": index, "IsSystem": False}


def _present(point: Obj, raw: Any) -> Any:
    """Convert a stored/generated raw value to its API representation."""
    t = _ptype(point)
    if raw is None:
        return None
    if t == "Digital":
        return _digital(point, int(raw))
    if t in INT_TYPES:
        return int(round(raw))
    if t == "String":
        return str(raw)
    return float(raw)


def coerce(point: Obj, value: Any) -> Any:
    """Validate a client value and return the raw value to store. Raises ValueError."""
    t = _ptype(point)
    if t == "Digital":
        states = [s.lower() for s in _states(point)]
        if isinstance(value, dict):
            value = value.get("Name", value.get("Value"))
        if isinstance(value, bool):
            raise ValueError(f"Invalid digital state '{value}'.")
        if isinstance(value, (int, float)) and float(value).is_integer() and 0 <= int(value) < len(states):
            return int(value)
        if isinstance(value, str):
            if value.lower() in states:
                return states.index(value.lower())
            if value.strip().isdigit() and int(value) < len(states):
                return int(value)
        raise ValueError(f"Invalid digital state '{value}' for point '{point.name}'.")
    if t == "String":
        if value is None or isinstance(value, (dict, list)):
            raise ValueError("String value expected.")
        return str(value)
    if isinstance(value, bool) or value is None or isinstance(value, (dict, list)):
        raise ValueError(f"Numeric value expected, got '{value}'.")
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"Numeric value expected, got '{value}'.") from None
    if not math.isfinite(num):
        raise ValueError("Value must be finite.")
    if t in INT_TYPES:
        if not num.is_integer():
            raise ValueError(f"Integer value expected, got '{value}'.")
        return int(num)
    return num


def _generated(point: Obj, ts: datetime) -> TimedValue:
    gen = point.props.get("generator") or {"type": "sine", "amplitude": 50, "offset": 50, "period": 3600}
    return TimedValue(ts, _present(point, generate(gen, ts, point.name.upper())))


def _interval(point: Obj) -> float:
    return float(point.props.get("interval_s", 60))


def _stored_tv(point: Obj, s) -> TimedValue:
    return TimedValue(s.ts, _present(point, s.value), s.good, s.questionable, s.substituted, s.annotated)


def recorded(store: Store, point: Obj, start: datetime, end: datetime, max_count: int = 1000,
             now: datetime | None = None) -> list[TimedValue]:
    """Recorded values in [start, end]; descending when start > end. Generated samples stop at `now`."""
    now = _now(now)
    if max_count <= 0:
        return []
    desc = start > end
    lo, hi = (end, start) if desc else (start, end)
    stored = store.stored_values(point.id, lo, hi, limit=max_count + _STORED_EXTRA, descending=desc)
    removed = sum(1 for s in stored if s.removed)
    gen_hi = min(hi, now)
    times = sample_times(lo, gen_hi, _interval(point), max_count + removed, from_end=desc) if gen_hi >= lo else []
    merged: dict[float, TimedValue] = {to_epoch(t): _generated(point, t) for t in times}
    for s in stored:
        key = to_epoch(s.ts)
        if s.removed:
            merged.pop(key, None)
        else:
            merged[key] = _stored_tv(point, s)
    out = sorted(merged.values(), key=lambda v: v.ts, reverse=desc)
    return out[:max_count]


def _on_grid(ts: datetime, iv: float, now: datetime) -> bool:
    x = ts.timestamp() / iv
    return ts <= now and abs(x - round(x)) < 1e-6


def recorded_count(store: Store, point: Obj, lo: datetime, hi: datetime, now: datetime) -> int:
    """Exact number of recorded values in [lo, hi] without materialising them."""
    iv = _interval(point)
    n = count_times(lo, min(hi, now), iv) if min(hi, now) >= lo else 0
    for s in store.stored_values(point.id, lo, hi):
        grid = _on_grid(s.ts, iv, now)
        if s.removed and grid:
            n -= 1
        elif not s.removed and not grid:
            n += 1
    return n


def sampled(store: Store, point: Obj, lo: datetime, hi: datetime, limit: int,
            now: datetime | None = None) -> list[TimedValue]:
    """All recorded values in [lo, hi] if there are at most `limit`, else an evenly strided sample
    of generated values merged with (up to `limit`) stored values. Ascending."""
    now = _now(now)
    if recorded_count(store, point, lo, hi, now) <= limit:
        return recorded(store, point, lo, hi, limit, now)
    gen_hi = min(hi, now)
    times = strided_times(lo, gen_hi, _interval(point), limit) if gen_hi >= lo else []
    merged: dict[float, TimedValue] = {to_epoch(t): _generated(point, t) for t in times}
    for s in store.stored_values(point.id, lo, hi, limit=limit):
        key = to_epoch(s.ts)
        if s.removed:
            merged.pop(key, None)
        else:
            merged[key] = _stored_tv(point, s)
    return sorted(merged.values(), key=lambda v: v.ts)


def value_at(store: Store, point: Obj, when: datetime, now: datetime | None = None) -> TimedValue:
    vals = recorded(store, point, when, FLOOR, max_count=1, now=now)
    return vals[0] if vals else TimedValue(when, NO_DATA, good=False)


def current_value(store: Store, point: Obj, now: datetime | None = None) -> TimedValue:
    now = _now(now)
    return value_at(store, point, now, now)


def end_value(store: Store, point: Obj, now: datetime | None = None) -> TimedValue:
    cur = current_value(store, point, now)
    last = store.latest_stored(point.id)
    if last is not None and (cur.value is NO_DATA or last.ts > cur.ts):
        return _stored_tv(point, last)
    return cur


def _interp(point: Obj, t: datetime, p: TimedValue | None, n: TimedValue | None) -> TimedValue:
    if p is None:
        return TimedValue(t, NO_DATA, good=False) if n is None else TimedValue(t, n.value, n.good)
    if (p.ts == t or n is None or _ptype(point) not in NUMERIC_TYPES or not isinstance(p.value, (int, float))
            or not isinstance(n.value, (int, float))):
        return TimedValue(t, p.value, p.good, p.questionable, p.substituted)
    frac = (t - p.ts) / (n.ts - p.ts)
    v = p.value + (n.value - p.value) * frac
    if _ptype(point) in INT_TYPES:
        v = int(round(v))
    return TimedValue(t, v, p.good and n.good, p.questionable or n.questionable)


def _times(start: datetime, end: datetime, interval: timedelta, max_count: int) -> list[datetime]:
    step = interval if end >= start else -interval
    out, t = [], start
    while (t <= end if step > timedelta(0) else t >= end) and len(out) < max_count:
        out.append(t)
        try:
            t += step
        except OverflowError:
            break
    return out


def interpolated(store: Store, point: Obj, start: datetime, end: datetime, interval: timedelta,
                 now: datetime | None = None, max_count: int = MAX_VALUES) -> list[TimedValue]:
    now = _now(now)
    times = _times(start, end, interval, max_count)
    if not times:
        return []
    lo, hi = min(times[0], times[-1]), max(times[0], times[-1])
    if recorded_count(store, point, lo, hi, now) > MAX_VALUES:
        known = sampled(store, point, lo, hi, MAX_VALUES, now)
    else:
        known = recorded(store, point, lo, hi, MAX_VALUES, now)
    before = recorded(store, point, lo, FLOOR, max_count=1, now=now)
    after = recorded(store, point, hi, _add(hi, LOOKAHEAD), max_count=2, now=now)
    merged = {to_epoch(v.ts): v for v in before + known + after}
    vals = [merged[k] for k in sorted(merged)]
    keys = [v.ts for v in vals]
    out = []
    for t in times:
        i = bisect.bisect_right(keys, t)
        out.append(_interp(point, t, vals[i - 1] if i else None, vals[i] if i < len(vals) else None))
    return out


def plot(store: Store, point: Obj, start: datetime, end: datetime, intervals: int,
         now: datetime | None = None) -> list[TimedValue]:
    """Per bucket: first, last, minimum and maximum value (de-duplicated, time-ordered)."""
    now = _now(now)
    desc = start > end
    lo, hi = (end, start) if desc else (start, end)
    intervals = max(1, intervals)
    width = (hi - lo) / intervals
    picked: dict[float, TimedValue] = {}
    for i in range(intervals if hi > lo else 1):
        b0 = lo + width * i
        b1 = hi if i == intervals - 1 or hi <= lo else lo + width * (i + 1) - timedelta(microseconds=1)
        if b1 < b0:
            continue
        chosen = recorded(store, point, b0, b1, 1, now) + recorded(store, point, b1, b0, 1, now)
        nums = [v for v in sampled(store, point, b0, b1, PLOT_BUCKET_SAMPLE, now)
                if isinstance(v.value, (int, float)) and not isinstance(v.value, bool)]
        if nums:
            chosen += [min(nums, key=lambda v: v.value), max(nums, key=lambda v: v.value)]
        for v in chosen:
            picked[to_epoch(v.ts)] = v
    return sorted(picked.values(), key=lambda v: v.ts, reverse=desc)


def summary(store: Store, point: Obj, start: datetime, end: datetime, types: list[str],
            now: datetime | None = None) -> list[dict]:
    """Event-weighted summaries. Total = Average x duration in days (PI's default per-day rate).
    Count is exact; the other statistics use an even sample of at most MAX_VALUES values."""
    now = _now(now)
    lo, hi = (end, start) if start > end else (start, end)
    vals = sampled(store, point, lo, hi, MAX_VALUES, now)
    return _summarize(vals, lo, hi, types, lambda: recorded_count(store, point, lo, hi, now))


def static_summary(value: Any, start: datetime, end: datetime, types: list[str]) -> list[dict]:
    """Summaries of a static (configuration) value: one constant value over the whole range."""
    lo, hi = (end, start) if start > end else (start, end)
    return _summarize([TimedValue(lo, value)], lo, hi, types, lambda: 1)


def _summarize(vals: list[TimedValue], lo: datetime, hi: datetime, types: list[str], count) -> list[dict]:
    nums = [v for v in vals if isinstance(v.value, (int, float)) and not isinstance(v.value, bool)]
    out = []
    for typ in types:
        canon = next((s for s in SUMMARY_TYPES if s.lower() == typ.lower()), None)
        if canon is None:
            raise ValueError(f"Unknown summaryType '{typ}'.")
        tv = TimedValue(lo, None, good=False)
        if canon == "Count":
            tv = TimedValue(lo, count())
        elif canon == "PercentGood":
            tv = TimedValue(lo, 100.0 * sum(v.good for v in vals) / len(vals) if vals else 0.0)
        elif nums:
            xs = [float(v.value) for v in nums]
            if canon == "Average":
                tv = TimedValue(lo, statistics.fmean(xs))
            elif canon == "Total":
                tv = TimedValue(lo, statistics.fmean(xs) * (hi - lo).total_seconds() / 86400)
            elif canon == "Minimum":
                m = min(nums, key=lambda v: v.value)
                tv = TimedValue(m.ts, m.value)
            elif canon == "Maximum":
                m = max(nums, key=lambda v: v.value)
                tv = TimedValue(m.ts, m.value)
            elif canon == "Range":
                tv = TimedValue(lo, max(xs) - min(xs))
            elif canon == "StdDev":
                tv = TimedValue(lo, statistics.stdev(xs) if len(xs) > 1 else 0.0)
            elif canon == "PopulationStdDev":
                tv = TimedValue(lo, statistics.pstdev(xs))
        out.append({"Type": canon, "Value": tv})
    return out


def write_values(store: Store, point: Obj, items: list, update_option: str = "Replace",
                 now: datetime | None = None) -> list[str | None]:
    """Write values to a point in one transaction; returns one error message (or None) per item."""
    opt = next((o for o in UPDATE_OPTIONS if o.lower() == (update_option or "Replace").lower()), None)
    if opt is None:
        raise ValueError(f"Invalid updateOption '{update_option}'.")
    mode = {"ReplaceOnly": "Replace", "InsertNoCompression": "Insert"}.get(opt, opt)
    errors: list[str | None] = []
    rows = []
    for item in items:
        try:
            if not isinstance(item, dict):
                raise ValueError("Each value must be an object with Timestamp and Value.")
            ts_raw = item.get("Timestamp")
            ts = parse_time(ts_raw, now) if ts_raw not in (None, "") else _now(now)
            raw = None
            if mode != "Remove":
                if "Value" not in item:
                    raise ValueError("Value is required.")
                raw = coerce(point, item["Value"])
            flags = {"good": _flag(item, "Good", True), "questionable": _flag(item, "Questionable", False),
                     "substituted": _flag(item, "Substituted", False), "annotated": _flag(item, "Annotated", False)}
            rows.append((ts, raw, flags))
            errors.append(None)
        except ValueError as e:
            errors.append(str(e))
    if rows:
        store.put_values(point.id, rows, mode)
    return errors
