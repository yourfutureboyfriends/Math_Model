"""
Quote status for the order ticket and submission checks.

Every quote says what it is: bid / ask only when a provider supplied them (never derived from bars), last price,
the provider's quote time and our receipt time, and a status:

  live         real-time provider, quote time within `STALE_SECONDS`
  delayed      the provider reports an exchange delay (e.g. 15 min)
  snapshot     a last close / end-of-day value (the local simulator's reference), not a live quote
  stale        older than the threshold for its kind
  unavailable  no price at all

Market depth is never shown: no source here provides it.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

STALE_SECONDS = 15 * 60          # a "live" quote older than this is stale
SNAPSHOT_STALE_DAYS = 4          # a daily close older than this (weekend + holiday) is stale


def _iso(ts: Optional[float]) -> Optional[str]:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds") if ts else None


def classify_quote(q: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """Normalise a provider quote dict (api.marketdata.core.quote shape) into the ticket's quote record."""
    now = now or time.time()
    last = q.get("price")
    qt = q.get("quote_time")
    try:
        qts = float(qt) if qt is not None else None
    except (TypeError, ValueError):
        try:
            qts = datetime.fromisoformat(str(qt).replace("Z", "+00:00")).timestamp()
        except ValueError:
            qts = None
    bid, ask = q.get("bid"), q.get("ask")
    if not (bid and ask and 0 < bid <= ask):
        bid = ask = None
    delay = q.get("delay_minutes")
    if not last:
        status = "unavailable"
    elif qts is None:
        status = "snapshot"
    elif now - qts > STALE_SECONDS + (float(delay or 0) * 60):
        status = "stale"
    elif delay:
        status = "delayed"
    else:
        status = "live"
    age = round(now - qts, 1) if qts else None
    spread_bps = round((ask - bid) / ((ask + bid) / 2) * 1e4, 2) if bid and ask else None
    return {"last": last, "bid": bid, "ask": ask, "spread_bps": spread_bps, "quote_time": _iso(qts),
            "received_at": _iso(now), "age_seconds": age, "status": status, "delay_minutes": delay,
            "session": q.get("market_state"), "exchange_timezone": q.get("exchange_timezone"),
            "currency": q.get("currency"), "source": q.get("source"),
            "entitlement": ("provider real-time" if status == "live" else
                            f"delayed {delay} min" if status == "delayed" else "no live entitlement")}


def snapshot_from_close(close: Optional[float], bar_date: Optional[str], source: str = "daily bars",
                        today: Optional[str] = None) -> Dict[str, Any]:
    """A reference price from the last daily close — labelled snapshot (or stale), never a live quote."""
    if not close:
        return {"last": None, "bid": None, "ask": None, "spread_bps": None, "status": "unavailable", "source": source,
                "quote_time": None, "received_at": _iso(time.time()), "age_seconds": None, "session": None,
                "entitlement": "none"}
    status = "snapshot"
    if bar_date:
        from datetime import date
        d0 = date.fromisoformat(bar_date[:10])
        d1 = date.fromisoformat(today) if today else date.today()
        if (d1 - d0).days > SNAPSHOT_STALE_DAYS:
            status = "stale"
    return {"last": float(close), "bid": None, "ask": None, "spread_bps": None, "status": status,
            "quote_time": bar_date, "received_at": _iso(time.time()), "age_seconds": None, "session": "close",
            "source": f"{source} (last close — not an executable quote)", "entitlement": "end of day"}


def live_quote(symbol: str) -> Dict[str, Any]:
    """The ticker's quote record from the platform's providers (never raises)."""
    try:
        from api.marketdata import core
        return classify_quote(core.quote(symbol) or {})
    except Exception as e:                                                     # noqa: BLE001 — provider down
        return {"last": None, "bid": None, "ask": None, "spread_bps": None, "status": "unavailable",
                "source": f"quote failed: {type(e).__name__}", "quote_time": None, "received_at": _iso(time.time()),
                "age_seconds": None, "session": None, "entitlement": "none"}
