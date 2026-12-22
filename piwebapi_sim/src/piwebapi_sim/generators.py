"""Deterministic signal generators: the value at a timestamp depends only on (generator, time, key)."""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _at(seconds: float) -> datetime:
    return EPOCH + timedelta(microseconds=round(seconds * 1_000_000))


def _grid(start: datetime, end: datetime, iv: float) -> tuple[int, int]:
    return math.ceil(start.timestamp() / iv - 1e-9), math.floor(end.timestamp() / iv + 1e-9)


def count_times(start: datetime, end: datetime, interval_s: float) -> int:
    """Number of aligned sample times in [start, end]."""
    iv = float(interval_s)
    if iv <= 0 or end < start:
        return 0
    first, last = _grid(start, end, iv)
    return max(0, last - first + 1)


def strided_times(start: datetime, end: datetime, interval_s: float, max_n: int) -> list[datetime]:
    """At most ~max_n aligned times spread evenly over [start, end], always including both ends."""
    iv = float(interval_s)
    if iv <= 0 or max_n <= 0 or end < start:
        return []
    first, last = _grid(start, end, iv)
    if last < first:
        return []
    stride = max(1, math.ceil((last - first + 1) / max_n))
    ks = list(range(first, last + 1, stride))
    if ks[-1] != last:
        ks.append(last)
    return [_at(k * iv) for k in ks]


def _noise(seed_key: str, k: int) -> float:
    h = hashlib.sha256(f"{seed_key}:{k}".encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64 * 2 - 1


def generate(gen: dict, ts: datetime, seed_key: str):
    t = ts.timestamp()
    kind = gen.get("type", "sine")
    period = float(gen.get("period", 3600)) or 3600.0
    if kind == "sine":
        return gen.get("offset", 0) + gen.get("amplitude", 1) * math.sin(2 * math.pi * t / period)
    if kind == "ramp":
        lo, hi = gen.get("min", 0), gen.get("max", 100)
        return lo + (hi - lo) * ((t % period) / period)
    if kind == "step":
        values = gen.get("values") or [0]
        return values[int(t // period) % len(values)]
    if kind == "digital":
        states = gen.get("states") or ["Off", "On"]
        return int(t // period) % len(states)
    if kind == "random_walk":
        k = math.floor(t / period)
        frac = t / period - k
        f = (1 - math.cos(math.pi * frac)) / 2
        n = _noise(seed_key, k) * (1 - f) + _noise(seed_key, k + 1) * f
        return gen.get("base", 0) + gen.get("amplitude", 1) * n
    raise ValueError(f"Unknown generator type '{kind}'.")


def sample_times(start: datetime, end: datetime, interval_s: float, limit: int,
                 from_end: bool = False) -> list[datetime]:
    """Timestamps aligned to multiples of interval_s in [start, end], ascending, at most `limit`."""
    iv = float(interval_s)
    if iv <= 0 or limit <= 0 or end < start:
        return []
    first, last = _grid(start, end, iv)
    if last < first:
        return []
    n = min(limit, last - first + 1)
    ks = range(last - n + 1, last + 1) if from_end else range(first, first + n)
    return [_at(k * iv) for k in ks]
