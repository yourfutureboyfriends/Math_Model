"""Unadjusted IGLT.L marks, normalised to pounds per ETF share."""

from datetime import datetime, timezone
from math import isfinite
from zoneinfo import ZoneInfo

import requests


def _chart(interval):
    response = requests.get(
        "https://query1.finance.yahoo.com/v8/finance/chart/IGLT.L",
        params={"interval": interval, "range": "5d", "includePrePost": "false"},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=6,
    )
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    if result["meta"]["symbol"] != "IGLT.L":
        raise ValueError("Unexpected instrument")
    return result


def gilt_mark(closing=False):
    daily = _chart("1d")
    meta = daily["meta"]
    divisor = {"GBP": 1, "GBp": 100, "GBX": 100}.get(meta.get("currency"))
    if divisor is None:
        raise ValueError("Unknown gilt listing currency")
    now = datetime.now(timezone.utc)
    if closing:
        # Match raw daily closes to reported exchange hours, including short sessions.
        schedule = _chart("5m")["meta"]["tradingPeriods"]
        if isinstance(schedule, dict):
            schedule = schedule["regular"]
        london = ZoneInfo("Europe/London")
        sessions = {}
        for day in schedule:
            for period in day:
                end = datetime.fromtimestamp(period["end"], timezone.utc)
                if end <= now:
                    sessions[end.astimezone(london).date()] = end
        bars = zip(daily["timestamp"], daily["indicators"]["quote"][0]["close"])
        for stamp, price in reversed(list(bars)):
            observed = sessions.get(datetime.fromtimestamp(stamp, london).date())
            if observed and price is not None:
                break
        else:
            raise ValueError("No completed exchange session with a closing mark")
    else:
        price = meta["regularMarketPrice"]
        observed = datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)
    value = float(price) / divisor
    if not isfinite(value) or value <= 0 or observed > now:
        raise ValueError("Invalid price or observation time")
    return {
        "value": value,
        "observed": observed.isoformat(),
        "source": "Yahoo Finance · IGLT.L · "
        + ("unadjusted daily close" if closing else "last trade"),
        "unit": "GBP/share",
        "stale": (now - observed).total_seconds() > 86400,
    }
