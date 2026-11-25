"""
Data layer: series contracts, ordered fallback sources, provenance and per-source telemetry.

Contract (per headline series): source chain, units, frequency, release lag, expected range and a freshness window.
`resolve(series_id)` walks the chain in order and returns the first source whose observation passes the contract,
with a provenance record {source, fetched_at, as_of, vintage} and a status:

  ok           the first source answered and the observation is in range and fresh;
  degraded     a fallback source answered, or the observation is older than its freshness window — the reasons are
               named; the value is still the source's own number (never 0, never a substituted constant);
  unavailable  no source produced a valid observation — value None, every attempt's error listed.

Telemetry: every source call through `track()` counts calls, errors, cache hits and latency, and remembers the last
success and the last error. `/api/v1/data/health` reports it next to the source monitor (api/source_monitor.py).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)
UA = {"User-Agent": "macro-research-platform/1.0 (research use)"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── telemetry ────────────────────────────────────────────────────────────────
class _Stats:
    __slots__ = ("calls", "errors", "cache_hits", "lat", "last_success", "last_error", "last_error_at")

    def __init__(self):
        self.calls = self.errors = self.cache_hits = 0
        self.lat: List[float] = []
        self.last_success: Optional[str] = None
        self.last_error: Optional[str] = None
        self.last_error_at: Optional[str] = None


_STATS: Dict[str, _Stats] = {}
_lock = threading.Lock()
_LAT_KEEP = 200


def record(source: str, ok: bool, latency_ms: Optional[float] = None, cache_hit: bool = False,
           error: Optional[str] = None) -> None:
    """Count one call to `source` (a cache hit is a call that did not reach the network)."""
    with _lock:
        s = _STATS.setdefault(source, _Stats())
        s.calls += 1
        if cache_hit:
            s.cache_hits += 1
        if ok:
            s.last_success = _now()
        else:
            s.errors += 1
            s.last_error = (error or "failed")[:300]
            s.last_error_at = _now()
        if latency_ms is not None and not cache_hit:
            s.lat.append(float(latency_ms))
            if len(s.lat) > _LAT_KEEP:
                del s.lat[: len(s.lat) - _LAT_KEEP]


@contextmanager
def track(source: str):
    """`with track("bls"): …` — records latency and success; an exception is recorded and re-raised."""
    t0 = time.perf_counter()
    try:
        yield
    except Exception as e:                                     # noqa: BLE001 — recorded, then re-raised
        record(source, False, (time.perf_counter() - t0) * 1000, error=f"{type(e).__name__}: {e}")
        raise
    record(source, True, (time.perf_counter() - t0) * 1000)


def _pct(xs: List[float], q: float) -> Optional[float]:
    if not xs:
        return None
    ys = sorted(xs)
    return round(ys[min(len(ys) - 1, int(q * (len(ys) - 1) + 0.5))], 1)


def telemetry() -> List[Dict[str, Any]]:
    """Per-source counters since this process started."""
    with _lock:
        out = []
        for name, s in sorted(_STATS.items()):
            net = s.calls - s.cache_hits
            out.append({"source": name, "calls": s.calls, "errors": s.errors, "cache_hits": s.cache_hits,
                        "error_rate": round(s.errors / net, 4) if net else None,
                        "cache_hit_rate": round(s.cache_hits / s.calls, 4) if s.calls else None,
                        "latency_p50_ms": _pct(s.lat, 0.5), "latency_p95_ms": _pct(s.lat, 0.95),
                        "last_success": s.last_success, "last_error": s.last_error,
                        "last_error_at": s.last_error_at})
        return out


def reset_telemetry() -> None:
    with _lock:
        _STATS.clear()


# ── contracts ────────────────────────────────────────────────────────────────
Obs = Tuple[str, float]          # (as_of YYYY-MM-DD or YYYY-MM, value)


@dataclass
class Source:
    name: str                                    # telemetry key, e.g. "fred", "bls", "bis"
    ref: str                                     # series id at that source
    fetch: Callable[[], Optional[Obs]]           # latest observation, or None / raise
    vintage: str = "latest"


@dataclass
class SeriesContract:
    id: str
    label: str
    units: str
    frequency: str                               # daily / monthly / quarterly
    release_lag_days: int                        # normal gap between the period end and publication
    expected_range: Tuple[float, float]
    freshness_days: int                          # older than this (period end → today) = degraded
    sources: List[Source] = field(default_factory=list)


def _period_end(as_of: str) -> date:
    s = str(as_of)
    if len(s) == 7:
        import calendar
        y, m = int(s[:4]), int(s[5:7])
        return date(y, m, calendar.monthrange(y, m)[1])
    return date.fromisoformat(s[:10])


def resolve(c: SeriesContract, today: Optional[date] = None) -> Dict[str, Any]:
    """Walk the contract's source chain; the first valid observation wins. See the module docstring."""
    today = today or date.today()
    attempts: List[Dict[str, Any]] = []
    for i, src in enumerate(c.sources):
        t0 = time.perf_counter()
        try:
            with track(src.name):
                obs = src.fetch()
            if obs is None:
                raise ValueError("no observation")
            as_of, v = obs
            v = float(v)
        except Exception as e:                                 # noqa: BLE001 — try the next source
            attempts.append({"source": src.name, "ref": src.ref, "ok": False, "error": str(e)[:200],
                             "latency_ms": round((time.perf_counter() - t0) * 1000, 1)})
            continue
        lo, hi = c.expected_range
        if not (lo <= v <= hi) or v != v:
            attempts.append({"source": src.name, "ref": src.ref, "ok": False,
                             "error": f"value {v} outside the expected range [{lo}, {hi}]"})
            continue
        age = (today - _period_end(as_of)).days
        reasons = []
        if i > 0:
            reasons.append("fallback source: " + "; ".join(f"{a['source']} — {a['error']}" for a in attempts))
        if age > c.freshness_days:
            reasons.append(f"stale: period {as_of} is {age} days old (freshness window {c.freshness_days} days)")
        attempts.append({"source": src.name, "ref": src.ref, "ok": True})
        return {"id": c.id, "label": c.label, "value": v, "units": c.units, "frequency": c.frequency,
                "status": "degraded" if reasons else "ok", "reasons": reasons,
                "provenance": {"source": src.name, "ref": src.ref, "fetched_at": _now(), "as_of": as_of,
                               "vintage": src.vintage, "age_days": age},
                "attempts": attempts}
    return {"id": c.id, "label": c.label, "value": None, "units": c.units, "frequency": c.frequency,
            "status": "unavailable", "reasons": ["all sources failed: " + "; ".join(
                f"{a['source']} — {a['error']}" for a in attempts)] if attempts else ["no sources"],
            "provenance": None, "attempts": attempts}


def contract_view(c: SeriesContract) -> Dict[str, Any]:
    return {"id": c.id, "label": c.label, "units": c.units, "frequency": c.frequency,
            "release_lag_days": c.release_lag_days, "expected_range": list(c.expected_range),
            "freshness_days": c.freshness_days, "sources": [{"name": s.name, "ref": s.ref} for s in c.sources]}


# ── sources ──────────────────────────────────────────────────────────────────
def _yoy(index: Dict[str, float]) -> Optional[Obs]:
    """Latest year-on-year % change of a monthly index {YYYY-MM: level}."""
    for m in sorted(index, reverse=True):
        y, mm = int(m[:4]), m[5:7]
        prev = index.get(f"{y - 1}-{mm}")
        if prev:
            return m, round((index[m] / prev - 1.0) * 100.0, 2)
    return None


def _fred_index(series_id: str) -> Dict[str, float]:
    from api.handlers.macro_inputs import _fetch_fred_history_sync
    ds = _fetch_fred_history_sync(series_id, 800)
    return {d[:7]: float(v) for d, v in zip(ds.dates, ds.values) if v is not None}


def fred_cpi_yoy() -> Optional[Obs]:
    return _yoy(_fred_index("CPIAUCSL"))


def bls_cpi_yoy() -> Optional[Obs]:
    """BLS public API v1 (no key; a small daily quota): CPI-U all items, NSA (CUUR0000SA0)."""
    y = date.today().year
    r = requests.post("https://api.bls.gov/publicAPI/v1/timeseries/data/",
                      json={"seriesid": ["CUUR0000SA0"], "startyear": str(y - 2), "endyear": str(y)},
                      headers=UA, timeout=20)
    r.raise_for_status()
    body = r.json()
    if body.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS: {body.get('status')} {'; '.join(body.get('message') or [])[:150]}")
    idx = {}
    for o in body["Results"]["series"][0]["data"]:
        p = o.get("period", "")
        if p.startswith("M") and p != "M13" and o.get("value") not in (None, "", "-"):
            idx[f"{o['year']}-{p[1:]}"] = float(o["value"])
    return _yoy(idx)


def bis_cpi_yoy() -> Optional[Obs]:
    """BIS long CPI series, US, year-on-year % (unit 771)."""
    from api.model.sources import _bis_fetch
    d = _bis_fetch(["US"], f"{date.today().year - 2}-01").get("US") or {}
    if not d:
        return None
    m = max(d)
    return m, round(float(d[m]), 2)


def _fred_latest(series_id: str) -> Callable[[], Optional[Obs]]:
    def f() -> Optional[Obs]:
        from api.handlers.macro_inputs import _fetch_fred_history_sync
        ds = _fetch_fred_history_sync(series_id, 800)
        pairs = [(d, v) for d, v in zip(ds.dates, ds.values) if v is not None]
        return (pairs[-1][0][:10], float(pairs[-1][1])) if pairs else None
    return f


def bls_unemployment() -> Optional[Obs]:
    """BLS public API v1 (no key): unemployment rate, seasonally adjusted (LNS14000000 — the series FRED's UNRATE copies)."""
    y = date.today().year
    r = requests.post("https://api.bls.gov/publicAPI/v1/timeseries/data/",
                      json={"seriesid": ["LNS14000000"], "startyear": str(y - 1), "endyear": str(y)}, headers=UA, timeout=20)
    r.raise_for_status()
    body = r.json()
    if body.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS: {body.get('status')} {'; '.join(body.get('message') or [])[:150]}")
    rows = [o for o in body["Results"]["series"][0]["data"]
            if str(o.get("period", "")).startswith("M") and o.get("period") != "M13" and o.get("value") not in (None, "", "-")]
    if not rows:
        return None
    o = max(rows, key=lambda o: (o["year"], o["period"]))
    return f"{o['year']}-{o['period'][1:]}", float(o["value"])


def nyfed_effr() -> Optional[Obs]:
    """New York Fed Markets API (no key): the effective fed funds rate it publishes each morning for the prior day."""
    r = requests.get("https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json", headers=UA, timeout=20)
    r.raise_for_status()
    rows = r.json().get("refRates") or []
    return (rows[0]["effectiveDate"], float(rows[0]["percentRate"])) if rows else None


def treasury_10y() -> Optional[Obs]:
    """Treasury's daily par yield curve (home.treasury.gov CSV, no key): the 10-year constant-maturity yield."""
    import csv
    import io
    y = date.today().year
    out: Optional[Obs] = None
    for year in (y, y - 1):                                          # early January: this year's file may be empty
        r = requests.get("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                         f"{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv",
                         headers=UA, timeout=30)
        r.raise_for_status()
        rows = [x for x in csv.DictReader(io.StringIO(r.text)) if (x.get("10 Yr") or "").strip()]
        if rows:
            last = max(rows, key=lambda x: datetime.strptime(x["Date"], "%m/%d/%Y"))
            out = datetime.strptime(last["Date"], "%m/%d/%Y").date().isoformat(), float(last["10 Yr"])
            break
    return out


def yahoo_tnx() -> Optional[Obs]:
    """Yahoo ^TNX (CBOE 10-year yield index, quoted in percent)."""
    from api.marketdata.basket_index import _closes
    s = _closes(["^TNX"], "1mo")
    if s.empty or "^TNX" not in s.columns:
        return None
    c = s["^TNX"].dropna()
    return (c.index[-1].strftime("%Y-%m-%d"), round(float(c.iloc[-1]), 3)) if len(c) else None


def dbnomics_gdp() -> Optional[Obs]:
    """DBnomics' copy of BEA NIPA table 1.1.1, line 1 (real GDP, % change at an annual rate) — no key needed."""
    r = requests.get("https://api.db.nomics.world/v22/series/BEA/NIPA-T10101/A191RL-Q?observations=1", headers=UA, timeout=30)
    r.raise_for_status()
    doc = (r.json().get("series") or {}).get("docs") or []
    if not doc:
        return None
    pairs = [(p, v) for p, v in zip(doc[0]["period"], doc[0]["value"]) if isinstance(v, (int, float))]
    if not pairs:
        return None
    p, v = pairs[-1]
    q = int(p[-1])
    return f"{p[:4]}-{q * 3:02d}", float(v)                          # the quarter's last month


CONTRACTS: Dict[str, SeriesContract] = {c.id: c for c in [
    SeriesContract("cpi_yoy", "US CPI, year on year", "percent", "monthly", 14, (-5.0, 25.0), 75, [
        Source("fred", "CPIAUCSL (index → YoY)", fred_cpi_yoy),
        Source("bls", "CUUR0000SA0 (NSA index → YoY)", bls_cpi_yoy),
        Source("bis", "WS_LONG_CPI M.US.771", bis_cpi_yoy)]),
    SeriesContract("gdp_growth", "US real GDP, q/q annualised", "percent", "quarterly", 30, (-35.0, 35.0), 200, [
        Source("fred", "A191RL1Q225SBEA", _fred_latest("A191RL1Q225SBEA")),
        Source("dbnomics", "BEA/NIPA-T10101/A191RL-Q", dbnomics_gdp)]),
    SeriesContract("unemployment", "US unemployment rate", "percent", "monthly", 7, (0.0, 30.0), 70, [
        Source("fred", "UNRATE", _fred_latest("UNRATE")),
        Source("bls", "LNS14000000", bls_unemployment)]),
    SeriesContract("fed_funds", "Effective fed funds rate", "percent", "daily", 1, (-1.0, 25.0), 7, [
        Source("fred", "DFF", _fred_latest("DFF")),
        Source("nyfed", "EFFR (markets.newyorkfed.org)", nyfed_effr)]),
    SeriesContract("ust_10y", "10-year Treasury yield", "percent", "daily", 1, (-2.0, 20.0), 7, [
        Source("fred", "DGS10", _fred_latest("DGS10")),
        Source("treasury", "Daily par yield curve, 10 Yr", treasury_10y),
        Source("yahoo", "^TNX", yahoo_tnx)]),
]}

_RESOLVED: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_TTL = 15 * 60


def get(series_id: str, max_age_s: float = _TTL) -> Dict[str, Any]:
    """resolve() with a short in-process cache (a cache hit is counted on the series key)."""
    hit = _RESOLVED.get(series_id)
    if hit and time.time() - hit[0] < max_age_s:
        record(f"series:{series_id}", True, cache_hit=True)
        return hit[1]
    r = resolve(CONTRACTS[series_id])
    _RESOLVED[series_id] = (time.time(), r)
    return r


def snapshot() -> Dict[str, Any]:
    """Every contract's last resolution (without triggering fetches) plus telemetry."""
    series = []
    for sid, c in CONTRACTS.items():
        hit = _RESOLVED.get(sid)
        series.append({**contract_view(c), "last": hit[1] if hit else None,
                       "resolved_at": datetime.fromtimestamp(hit[0], timezone.utc).isoformat(timespec="seconds")
                       if hit else None})
    return {"series": series, "sources": telemetry(), "as_of": _now()}


def dumps(x: Any) -> str:
    return json.dumps(x, default=str)
