"""
Per-source data-feed health probing (data-trust layer).

Actively probes each upstream dependency (FRED, market data, database) with a
real request and measures response time, so the UI can show a PM exactly which
feed is live, degraded, or down. Results are cached briefly so a burst of health
polls does not hammer the upstreams.

Each source reports:
  status        : "live" | "degraded" | "down"
  latency_ms    : measured round-trip in milliseconds (None if not reached)
  detail        : short human-readable note (value seen, HTTP code, or error)
  last_checked  : ISO-8601 UTC timestamp of the probe
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import time
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Latency thresholds (ms) above which a reachable source is flagged "degraded".
_FRED_DEGRADED_MS = 2500
_MARKET_DEGRADED_MS = 4000  # yfinance baseline is ~1-3s; flag only genuinely slow responses
_DB_DEGRADED_MS = 250

_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0}
_CACHE_TTL = 30  # seconds


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _classify(latency_ms: float, degraded_above: float) -> str:
    return "live" if latency_ms <= degraded_above else "degraded"


def local_proxy_problem() -> Optional[str]:
    """When this Mac's system proxy points at a local port that refuses connections, say so: every outbound fetch then
    fails at once ("Failed to connect to 127.0.0.1 port 61813 after 0 ms"), and the alerts read as FRED and Yahoo being
    down when the cause is the local proxy/VPN app (2026-12-05/06). None when no local proxy is set or it answers."""
    import socket
    import urllib.request
    from urllib.parse import urlparse
    try:
        proxies = urllib.request.getproxies()
    except Exception:                                                    # noqa: BLE001
        return None
    for url in dict.fromkeys(v for k, v in proxies.items() if k in ("https", "http", "all")):
        u = urlparse(url if "://" in url else "http://" + url)
        if u.hostname not in ("127.0.0.1", "localhost", "::1") or not u.port:
            continue
        try:
            socket.create_connection((u.hostname, u.port), timeout=0.5).close()
        except OSError:
            return (f"this Mac's network proxy ({u.hostname}:{u.port}) is not accepting connections — "
                    "check the proxy/VPN app; FRED and Yahoo themselves may be fine")
    return None


def _with_proxy_note(result: Dict[str, Any]) -> Dict[str, Any]:
    """A failed probe's detail, led by the local-proxy cause when that is what failed."""
    if result.get("status") in ("down", "degraded") and not str(result.get("detail", "")).startswith("this Mac"):
        note = local_proxy_problem()
        if note:
            result = {**result, "detail": f"{note} ({result.get('detail')})"[:300], "cause": "local_proxy"}
    return result


def _probe_fred() -> Dict[str, Any]:
    from api.config import FRED_API_KEY
    if not FRED_API_KEY or FRED_API_KEY == "your_fred_api_key_here":
        return {"status": "down", "latency_ms": None, "detail": "FRED_API_KEY not configured"}
    import requests
    t0 = time.perf_counter()
    try:
        for attempt in range(2):
            try:
                r = requests.get(
                    "https://api.stlouisfed.org/fred/series/observations",
                    params={"series_id": "DGS10", "api_key": FRED_API_KEY,
                            "file_type": "json", "sort_order": "desc", "limit": 1},
                    timeout=(3, 8),
                )
                break
            except requests.exceptions.ReadTimeout:
                # Connected but no answer in time: slow (e.g. while the app's own startup
                # burst is in flight), not down. Retry once before reporting.
                if attempt == 1:
                    return {"status": "degraded", "latency_ms": round((time.perf_counter() - t0) * 1000),
                            "detail": "connected, but no response within 8s (twice)"}
        ms = round((time.perf_counter() - t0) * 1000)
        if r.status_code == 200:
            obs = r.json().get("observations") or []
            val = obs[0].get("value") if obs else None
            return {"status": _classify(ms, _FRED_DEGRADED_MS), "latency_ms": ms,
                    "detail": f"DGS10={val}" if val not in (None, ".") else "HTTP 200, no value"}
        return {"status": "degraded", "latency_ms": ms, "detail": f"HTTP {r.status_code}"}
    except Exception as e:
        return {"status": "down", "latency_ms": round((time.perf_counter() - t0) * 1000),
                "detail": str(e)[:120]}


def _probe_market() -> Dict[str, Any]:
    t0 = time.perf_counter()
    try:
        from api.providers.yahoo_provider import YahooFinanceProvider
        rec = YahooFinanceProvider().fetch_single("SPX")
        ms = round((time.perf_counter() - t0) * 1000)
        if rec is not None and getattr(rec, "price", None):
            return {"status": _classify(ms, _MARKET_DEGRADED_MS), "latency_ms": ms,
                    "detail": f"SPX {rec.price:.2f}"}
        return {"status": "degraded", "latency_ms": ms, "detail": "no price returned"}
    except Exception as e:
        return {"status": "down", "latency_ms": round((time.perf_counter() - t0) * 1000),
                "detail": str(e)[:120]}


# ── Market-quote freshness ──────────────────────────────────────────────────
# A reachable feed can still serve an old quote (Yahoo FX bars land a day late; a frozen quote
# looks "live"). Each instrument's latest 5-minute bar is compared with what its market's hours
# say it should be.
_FRESH_BASKET = [("SPY", "nyse"), ("^VIX", "nyse"), ("EURUSD=X", "fx"), ("CL=F", "cme")]
_FRESH_TTL = 300
_FRESH_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0}


def _nyse_open(t_ny) -> bool:
    import holidays as _hol
    if t_ny.weekday() >= 5 or t_ny.date() in _hol.financial_holidays("NYSE", years=t_ny.year):
        return False
    m = t_ny.hour * 60 + t_ny.minute
    return 9 * 60 + 30 <= m < 16 * 60


def _round_the_clock_open(t_ny, daily_break: bool) -> bool:
    """FX (Sun 17:00 – Fri 17:00 New York) and CME Globex (same week, with a 17:00–18:00 break)."""
    wd, m = t_ny.weekday(), t_ny.hour * 60 + t_ny.minute
    if wd == 5 or (wd == 4 and m >= 17 * 60) or (wd == 6 and m < (18 if daily_break else 17) * 60):
        return False
    return not (daily_break and 17 * 60 <= m < 18 * 60)


def market_open(kind: str, now_utc) -> bool:
    """Whether a market is open at `now_utc`: "nyse" regular hours, "cme" near-24h futures, otherwise round-the-clock
    FX.
    """
    from zoneinfo import ZoneInfo
    t = now_utc.astimezone(ZoneInfo("America/New_York"))
    return _nyse_open(t) if kind == "nyse" else _round_the_clock_open(t, kind == "cme")


def last_open_minute(kind: str, now_utc, step_min: int = 5, max_days: int = 6):
    """The most recent time (stepping back) its market was open — what the latest bar should be near."""
    from datetime import timedelta
    t = now_utc
    for _ in range(max_days * 24 * 60 // step_min):
        if market_open(kind, t):
            return t
        t -= timedelta(minutes=step_min)
    return None


def quote_staleness(kind: str, last_bar_utc, now_utc, tolerance_min: int = 30) -> Dict[str, Any]:
    """{status, age_min, expected_since}: stale when the last bar is more than `tolerance_min`
    older than the last moment the market was open (5-minute bars are stamped at their start)."""
    age = (now_utc - last_bar_utc).total_seconds() / 60
    ref = last_open_minute(kind, now_utc)
    lag = (ref - last_bar_utc).total_seconds() / 60 if ref else 0
    return {"status": "stale" if lag > tolerance_min else "fresh", "age_min": round(age),
            "open_now": market_open(kind, now_utc),
            "behind_market_min": round(max(lag, 0))}


def _probe_quote_freshness(_healed: bool = False) -> Dict[str, Any]:
    now = time.time()
    if _FRESH_CACHE["data"] and now - _FRESH_CACHE["ts"] < _FRESH_TTL:
        return _FRESH_CACHE["data"]
    t0 = time.perf_counter()
    rows, n_stale, n_missing = {}, 0, 0
    try:
        import yfinance as yf
        now_utc = datetime.now(timezone.utc)
        for sym, kind in _FRESH_BASKET:
            try:
                h = yf.Ticker(sym).history(period="5d", interval="5m")
                if h is None or h.empty:
                    raise ValueError("no bars")
                ts = h.index[-1]
                ts = ts.tz_convert("UTC") if ts.tzinfo else ts.tz_localize("UTC")
                r = quote_staleness(kind, ts.to_pydatetime(), now_utc)
                r["last_bar"] = ts.strftime("%Y-%m-%d %H:%M UTC")
                n_stale += r["status"] == "stale"
            except Exception as e:
                r = {"status": "missing", "detail": str(e)[:80]}
                n_missing += 1
            rows[sym] = r
        ms = round((time.perf_counter() - t0) * 1000)
        status = "live" if not (n_stale or n_missing) else ("down" if n_missing == len(rows) else "degraded")
        bad = [f"{k} {v.get('behind_market_min', '?')}m behind" if v["status"] == "stale" else f"{k} missing"
               for k, v in rows.items() if v["status"] != "fresh"]
        out = {"status": status, "latency_ms": ms, "instruments": rows,
               "detail": ("all quotes current for their market hours" if not bad else "; ".join(bad))}
    except Exception as e:
        out = {"status": "down", "latency_ms": round((time.perf_counter() - t0) * 1000), "detail": str(e)[:120]}
    if out.get("status") == "down" and not _healed:
        # SPY, VIX, EUR/USD and crude all empty at once is never the market: it is a stuck Yahoo session. Yahoo's
        # rate limit can also stick to that session (a new process gets through while the server cools down for
        # hours), so during a cool-down a fresh session gets one try — at most every 10 minutes; if Yahoo refuses
        # that too, the guard trips again and backs off as usual.
        from api.marketdata import core as _core
        cooling = bool(_core._yahoo_cooling())
        if _core.yahoo_reset_session(min_interval=600 if cooling else 120):
            if cooling:
                _core._YH["until"] = 0.0
            return _probe_quote_freshness(_healed=True)
    _FRESH_CACHE.update(data=out, ts=now)
    return out


def _resolve_sqlite_path() -> str | None:
    from api.config import DATABASE_URL
    if not DATABASE_URL or not DATABASE_URL.startswith("sqlite"):
        return None
    # sqlite:///relative.db  or  sqlite:////absolute.db
    path = DATABASE_URL.split("sqlite:///", 1)[-1]
    import os
    if not os.path.isabs(path):
        here = os.path.dirname(os.path.abspath(__file__))  # api/
        for base in (here, os.path.dirname(here)):
            candidate = os.path.join(base, path)
            if os.path.exists(candidate):
                return candidate
        return os.path.join(here, path)
    return path


def _probe_db() -> Dict[str, Any]:
    from api.config import DATABASE_URL
    if not DATABASE_URL:
        return {"status": "down", "latency_ms": None, "detail": "DATABASE_URL not configured"}
    if not DATABASE_URL.startswith("sqlite"):
        # Non-sqlite backend: report configured but unprobed rather than guess.
        return {"status": "degraded", "latency_ms": None,
                "detail": f"unprobed backend: {DATABASE_URL.split('://', 1)[0]}"}
    import sqlite3
    path = _resolve_sqlite_path()
    t0 = time.perf_counter()
    try:
        conn = connect_db(path, timeout=3)
        conn.execute("SELECT 1")
        conn.close()
        ms = round((time.perf_counter() - t0) * 1000)
        return {"status": _classify(ms, _DB_DEGRADED_MS), "latency_ms": ms, "detail": "sqlite OK"}
    except Exception as e:
        return {"status": "down", "latency_ms": round((time.perf_counter() - t0) * 1000),
                "detail": str(e)[:120]}


def _connections() -> Dict[str, Dict[str, Any]]:
    """Optional data connections the user runs or subscribes to. Reported beside the core feeds, never counted in the
    overall status: FutuOpenD or TWS being closed is a choice, not an outage. No network calls except local sockets."""
    out: Dict[str, Dict[str, Any]] = {}
    try:
        from api.providers import futu_provider as fp
        out["futu"] = {"status": "connected" if fp.opend_running() else "off", "label": "Futu OpenD",
                       "detail": "real-time HK, US depth, capital flow, holdings" if fp.opend_running() else "FutuOpenD not running"}
    except Exception as e:
        out["futu"] = {"status": "error", "label": "Futu OpenD", "detail": str(e)[:80]}
    try:
        from api.providers import ibkr_tws as it
        out["ibkr"] = {"status": "connected" if it.tws_running() else "off", "label": "IBKR TWS",
                       "detail": "quotes and history (read-only API)" if it.tws_running() else "TWS / IB Gateway not running"}
    except Exception as e:
        out["ibkr"] = {"status": "error", "label": "IBKR TWS", "detail": str(e)[:80]}
    try:
        from api.providers import massive
        st = massive.status()
        days, missing = st["stored_days"], st["missing"]
        state = ("off" if not st["available"] else "backfilling" if st["backfill"]["running"] else
                 "connected" if missing is not None and missing <= 3 else "incomplete")
        out["massive"] = {"status": state, "label": "Massive store",
                          "detail": f"{days} days stored, last {st['last'] or '—'}" + (f", {missing} missing" if missing else "")
                                    + (f" — {st['backfill']['error']}" if st["backfill"].get("error") else "")}
    except Exception as e:
        out["massive"] = {"status": "error", "label": "Massive store", "detail": str(e)[:80]}
    try:
        from api.providers import benzinga, fmp
        out["benzinga"] = {"status": "connected" if benzinga.available() else "off", "label": "Benzinga",
                           "detail": "ratings, guidance, news" if benzinga.available() else "BENZINGA_API_KEY not set"}
        b = fmp.budget()
        out["fmp"] = {"status": "connected" if fmp.available() else "off", "label": "FMP",
                      "detail": f"{b['used_today']} of {b['daily_budget']} requests used today" if fmp.available() else "FMP_API_KEY not set"}
    except Exception as e:
        out["keys"] = {"status": "error", "label": "API keys", "detail": str(e)[:80]}
    try:
        from api.providers import sec_edgar
        dirs = sec_edgar.bulk_dirs()
        out["sec_bulk"] = {"status": "connected" if dirs else "off", "label": "SEC bulk files",
                           "detail": str(dirs[0]) if dirs else "not found (SEC_BULK_DIR)"}
    except Exception as e:
        out["sec_bulk"] = {"status": "error", "label": "SEC bulk files", "detail": str(e)[:80]}
    return out


def get_sources_health(force: bool = False) -> Dict[str, Any]:
    """Probe every upstream (cached ~30s) and return an aggregate health report."""
    now = time.time()
    cached = _CACHE.get("data")
    if not force and cached and now - _CACHE["ts"] < _CACHE_TTL:
        return cached

    sources = {
        "fred": _with_proxy_note(_probe_fred()),
        "market_data": _with_proxy_note(_probe_market()),
        "quote_freshness": _with_proxy_note(_probe_quote_freshness()),
        "database": _probe_db(),
    }
    checked = _now_iso()
    for v in sources.values():
        v["last_checked"] = checked

    live = sum(1 for v in sources.values() if v["status"] == "live")
    degraded = sum(1 for v in sources.values() if v["status"] == "degraded")
    total = len(sources)
    overall = "healthy" if live == total else ("down" if live == 0 and degraded == 0 else "degraded")

    data = {
        "overall": overall,
        "live": live,
        "degraded": degraded,
        "down": total - live - degraded,
        "total": total,
        "sources": sources,
        "connections": _connections(),
        "checked_at": checked,
        "cache_ttl_seconds": _CACHE_TTL,
    }
    _CACHE["data"] = data
    _CACHE["ts"] = now
    return data
