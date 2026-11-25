"""
Backup price sources for when Yahoo is rate-limiting this server or failing — never for a symbol Yahoo says doesn't
exist (that stays "not found").

  quote      Finnhub (real-time, US listings, free key) → FMP (US, guarded daily budget) → the Massive store's last two
             daily closes (US, end of day, on disk)
  history    the Massive store (every US stock and ETF, two years of daily OHLCV on disk, split-adjusted) → FMP's daily
             history (US, budget). Prices are as traded: dividends are not added back, which the answer says

Every answer carries `fallback: {source, reason}` so the screen can say which source it shows and why, and each use is
recorded in the data-health telemetry ("price_fallback:<source>"). Non-US listings have no free backup here: their
answer stays Yahoo's (or its last good copy).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)
_US = re.compile(r"^[A-Z][A-Z0-9]{0,5}(?:[-.][AB])?$")       # AAPL, BRK-B, BRK.B; not 0700.HK, SHEL.L, ^GSPC, EURUSD=X


def us_listed(symbol: str) -> bool:
    return bool(_US.match((symbol or "").strip().upper()))


def _record(source: str, ok: bool) -> None:
    try:
        from api import data_layer
        data_layer.record(f"price_fallback:{source}", ok)
    except Exception:                                                          # noqa: BLE001
        pass


# ── quote ────────────────────────────────────────────────────────────────
def _fh(symbol: str) -> Optional[Dict[str, Any]]:
    from api.marketdata.core import _finnhub_quote
    q = _finnhub_quote(symbol)
    if not q:
        return None
    prev = q.get("pc") or None
    return {"price": q["c"], "previous_close": prev, "change": q.get("d"), "change_pct": (q.get("dp") or 0) / 100 if q.get("dp") is not None else None,
            "open": q.get("o") or None, "day_high": q.get("h") or None, "day_low": q.get("l") or None, "quote_time": q.get("t"),
            "delay_minutes": 0, "source": "Finnhub (real-time)"}


def _fmp(symbol: str) -> Optional[Dict[str, Any]]:
    from api.providers import fmp
    if not fmp.available():
        return None
    rows = fmp._get("quote", {"symbol": symbol}, 60)
    r = rows[0] if isinstance(rows, list) and rows else None
    if not r or not r.get("price"):
        return None
    prev = r.get("previousClose")
    return {"price": float(r["price"]), "previous_close": prev, "change": r.get("change"),
            "change_pct": (r.get("changePercentage") or r.get("changesPercentage") or 0) / 100 if (r.get("changePercentage") or r.get("changesPercentage")) is not None else None,
            "open": r.get("open"), "day_high": r.get("dayHigh"), "day_low": r.get("dayLow"), "volume": r.get("volume"),
            "market_cap": r.get("marketCap"), "week52_high": r.get("yearHigh"), "week52_low": r.get("yearLow"),
            "name": r.get("name"), "exchange": r.get("exchange"), "quote_time": r.get("timestamp"), "delay_minutes": None,
            "source": "Financial Modeling Prep"}


def _store(symbol: str) -> Optional[Dict[str, Any]]:
    from api.providers import massive
    if not massive.available():
        return None
    px = massive.panel([symbol], days=260, field="c")
    if px.empty or symbol not in px.columns:
        return None
    c = px[symbol].dropna()
    if len(c) < 2:
        return None
    last, prev = float(c.iloc[-1]), float(c.iloc[-2])
    return {"price": last, "previous_close": prev, "change": last - prev, "change_pct": last / prev - 1,
            "week52_high": float(c.max()), "week52_low": float(c.min()), "as_of": c.index[-1].strftime("%Y-%m-%d"),
            "delay_minutes": None, "market_state": "CLOSED", "source": "Massive daily close (end of day, stored)"}


def quote(symbol: str, reason: str) -> Dict[str, Any]:
    """The quote shape core.quote returns, from the first backup that answers. Raises LookupError when none can."""
    s = symbol.strip().upper()
    if not us_listed(s):
        raise LookupError(f"No backup price source covers {s} (US listings only).")
    for name, fn in (("finnhub", _fh), ("fmp", _fmp), ("massive", _store)):
        try:
            q = fn(s)
        except Exception as e:                                                 # noqa: BLE001
            logger.info("[price-fallback] %s %s: %s", name, s, e)
            q = None
        _record(name, bool(q))
        if q:
            return {"symbol": s, "name": q.pop("name", None) or s, "type": None, "exchange": q.pop("exchange", None), "currency": "USD",
                    "volume": None, "avg_volume": None, "market_cap": None, "week52_high": None, "week52_low": None,
                    "market_state": None, "exchange_timezone": None, **q,
                    "fallback": {"source": name, "reason": reason,
                                 "note": "Yahoo is unavailable, so this price comes from a backup source; statistics Yahoo "
                                         "normally adds (valuation, ranges) may be missing."}}
    raise LookupError(f"Yahoo is unavailable and no backup source has a price for {s}.")


# ── daily history ───────────────────────────────────────────────────────
PERIOD_DAYS = {"5d": 5, "1mo": 23, "3mo": 65, "6mo": 128, "ytd": 260, "1y": 260, "2y": 520, "5y": 1300, "10y": 2600, "max": 5000}


def _store_ohlcv(symbol: str, days: int) -> Optional[pd.DataFrame]:
    from api.providers import massive
    if not massive.available():
        return None
    cols = {}
    for f, name in (("o", "Open"), ("h", "High"), ("l", "Low"), ("c", "Close"), ("v", "Volume")):
        p = massive.panel([symbol], days=days, field=f)
        if p.empty or symbol not in p.columns:
            return None
        cols[name] = p[symbol]
    df = pd.DataFrame(cols).dropna(subset=["Close"])
    return df if len(df) else None


def _fmp_ohlcv(symbol: str, days: int) -> Optional[pd.DataFrame]:
    from datetime import date, timedelta
    from api.providers import fmp
    if not fmp.available():
        return None
    start = date.today() - timedelta(days=int(days * 1.45) + 5)
    rows = fmp._get("historical-price-eod/full", {"symbol": symbol, "from": start.isoformat()}, 3600)
    rows = rows.get("historical") if isinstance(rows, dict) else rows
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index().rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"})
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])


def history(symbol: str, period: str, reason: str) -> Dict[str, Any]:
    """Daily OHLCV (a DataFrame indexed by date, Yahoo's column names) with its source. Raises LookupError."""
    s = symbol.strip().upper()
    if not us_listed(s):
        raise LookupError(f"No backup price history covers {s} (US listings only).")
    days = PERIOD_DAYS.get(period, 260)
    for name, fn in (("massive", _store_ohlcv), ("fmp", _fmp_ohlcv)):
        try:
            df = fn(s, days)
        except Exception as e:                                                 # noqa: BLE001
            logger.info("[price-fallback] history %s %s: %s", name, s, e)
            df = None
        _record(name, df is not None)
        if df is not None:
            if period == "ytd":
                df = df[df.index >= pd.Timestamp(pd.Timestamp.today().year, 1, 1)]
            short = len(df) < days * 0.8 and name == "massive" and days > 520
            return {"frame": df.tail(days), "source": name, "reason": reason,
                    "label": {"massive": "Massive daily bars (stored, split-adjusted, dividends not added back)",
                              "fmp": "Financial Modeling Prep daily bars (as traded)"}[name],
                    "short": short}
    raise LookupError(f"Yahoo is unavailable and no backup source has history for {s}.")


def closes(symbols: List[str], period: str) -> pd.DataFrame:
    """Daily closes for several US symbols from the store, for bulk readers when Yahoo fails (as traded)."""
    from api.providers import massive
    us = [s for s in symbols if us_listed(s)]
    if not us or not massive.available():
        return pd.DataFrame()
    px = massive.panel(us, days=PERIOD_DAYS.get(period, 260), field="c")
    _record("massive", not px.empty)
    return px
