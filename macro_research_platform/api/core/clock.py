"""The current UTC time as a naive datetime — what `datetime.utcnow()` returned.

`datetime.utcnow()` is deprecated (Python 3.12) and scheduled for removal; it accounted for most of the test suite's
warnings. 29 modules compare or store naive UTC times, so this keeps exactly that behaviour instead of switching them
to aware datetimes (which would change stored strings and break comparisons with naive values) — §111.
"""
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
