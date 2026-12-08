"""Age of a timestamp a cache stored in its own file.

A cache that records `saved_at`/`ts` itself (rather than relying on the file's modification time) trusts that stamp.
On 1 Dec 2026 a clock-shifted test run left one dated March 2027; `now − stamp` was negative, smaller than any TTL, and
the cache read as fresh for four months while serving empty data. A stamp more than FUTURE_TOLERANCE_S ahead of the
clock is treated as infinitely old: expired, so the next read refreshes it.
"""
from __future__ import annotations

import time
from typing import Any, Optional

FUTURE_TOLERANCE_S = 300.0


def stamp_age(stamp: Any, now: Optional[float] = None) -> float:
    """Seconds since `stamp` (epoch seconds); inf when missing, unreadable or in the future beyond the tolerance."""
    try:
        s = float(stamp)
    except (TypeError, ValueError):
        return float("inf")
    age = (time.time() if now is None else now) - s
    if age < -FUTURE_TOLERANCE_S:
        return float("inf")
    return max(age, 0.0)
