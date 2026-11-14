"""
ALFRED — FRED's archive of past data vintages (St. Louis Fed, free, uses FRED_API_KEY).

Most macro series are revised after release (GDP several times, payrolls twice, then
benchmarked yearly). A backtest that uses today's revised history sees numbers nobody had
at the time. ALFRED returns a series as it stood on any past date, the first-release
values, or the full revision history.

  as_of(series, date)        observations as published on `date`
  first_release(series)      each observation's first published value + its release date
  revisions(series)          first release vs latest, per observation, with summary stats
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)
API = "https://api.stlouisfed.org/fred/series/observations"
CACHE = Path(__file__).resolve().parents[2] / "data" / "processed" / "alfred"
TTL = 12 * 3600


class AlfredError(RuntimeError):
    """ALFRED could not be reached, refused the request, or is rate-limiting."""
    pass


def _key() -> str:
    from api.config import FRED_API_KEY
    if not FRED_API_KEY:
        raise AlfredError("FRED_API_KEY is not set.")
    return FRED_API_KEY


def _fetch(params: Dict[str, Any], cache_name: str) -> List[Dict[str, Any]]:
    path = CACHE / f"{cache_name}.json"
    try:
        if time.time() - path.stat().st_mtime < TTL:
            return json.loads(path.read_text())
    except Exception:
        pass
    try:
        from api import fred_guard
        if fred_guard.is_open():
            raise AlfredError("FRED is rate-limiting requests right now — try again shortly.")
    except ImportError:
        pass
    try:
        from api.workflows.telemetry import stage
        with stage('alfred_provider'):
            r = requests.get(API, params={**params, "api_key": _key(), "file_type": "json"}, timeout=40)
        if r.status_code == 400:
            raise AlfredError(r.json().get("error_message", "Bad request"))
        r.raise_for_status()
        result = r.json()
        obs = result.get("observations", [])
        if int(result.get('count', len(obs))) > len(obs):
            raise AlfredError('ALFRED response is truncated; complete vintage history is unavailable.')
    except AlfredError:
        raise
    except Exception as e:
        try:
            return json.loads(path.read_text())
        except Exception:
            raise AlfredError(f"ALFRED request failed: {e}") from e
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obs))
    return obs


def _num(v: str) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None                                      # FRED uses "." for missing


def as_of(series: str, vintage_date: str, start: str = "1990-01-01") -> List[Dict[str, Any]]:
    """A series exactly as it was published on `vintage_date` (later revisions excluded).

    Args:
        series: FRED series id.
        vintage_date: YYYY-MM-DD.
        start: first observation date.
    """
    obs = _fetch({"series_id": series, "realtime_start": vintage_date, "realtime_end": vintage_date,
                  "observation_start": start}, f"{series}_asof_{vintage_date}_{start}")
    return [{"date": o["date"], "value": _num(o["value"])} for o in obs]


def first_release(series: str, start: str = "1990-01-01") -> List[Dict[str, Any]]:
    """output_type=4: initial release only, each with the date it was published."""
    obs = _fetch({"series_id": series, "realtime_start": "1776-07-04", "realtime_end": "9999-12-31",
                  "output_type": 4, "observation_start": start}, f"{series}_first_{start}")
    return [{"date": o["date"], "value": _num(o["value"]), "released": o.get("realtime_start")} for o in obs]


def vintage_history(series: str, start: str = '1990-01-01') -> List[Dict[str, Any]]:
    """Bounded complete revision intervals; reject truncation rather than backfill today's values."""
    obs = _fetch({'series_id':series,'realtime_start':'1776-07-04','realtime_end':'9999-12-31',
                  'observation_start':start,'output_type':1,'limit':100000},f'{series}_intervals_v1_{start}')
    return [{'date':o['date'],'value':_num(o['value']),'available_from':o['realtime_start'],
             'available_until':o['realtime_end']} for o in obs]


def first_release_changes(series: str, start: str = "1990-01-01") -> List[Dict[str, Any]]:
    """Each observation as first published, with the previous observation's value *in the same release* — so a change
    computed from the pair is the change the release reported, not one contaminated by a revision of the prior period
    (or an annual benchmark revision) published at the same time. Uses all vintages (output_type=1): the previous
    value is the one whose real-time period covers the release date.

    Returns:
        [{date, released, value, prev}] oldest first; `prev` is None when no vintage of the prior period was current.
    """
    allv = _fetch({"series_id": series, "realtime_start": "1776-07-04", "realtime_end": "9999-12-31",
                   "output_type": 1, "observation_start": start}, f"{series}_allvintages_{start}")
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for o in allv:
        by_date.setdefault(o["date"], []).append(o)
    dates = sorted(by_date)
    out: List[Dict[str, Any]] = []
    for i, d in enumerate(dates):
        first = min(by_date[d], key=lambda o: o["realtime_start"])
        rel = first["realtime_start"]
        prev = None
        if i > 0:
            for o in by_date[dates[i - 1]]:
                if o["realtime_start"] <= rel <= o["realtime_end"]:
                    prev = _num(o["value"])
                    break
        out.append({"date": d, "released": rel, "value": _num(first["value"]), "prev": prev})
    return out


def latest(series: str, start: str = "1990-01-01") -> List[Dict[str, Any]]:
    """A series as currently published (all revisions applied)."""
    obs = _fetch({"series_id": series, "observation_start": start}, f"{series}_latest_{start}")
    return [{"date": o["date"], "value": _num(o["value"])} for o in obs]


def revisions(series: str, start: str = "2000-01-01", transform: str = "level") -> Dict[str, Any]:
    """First release vs today's value for each observation. `transform`: level, or pct
    (period-over-period % change computed within each vintage — what models usually use)."""
    import numpy as np
    first = {o["date"]: o for o in first_release(series, start)}
    now = latest(series, start)
    rows = []
    prev_first = prev_now = None
    for o in now:
        f = first.get(o["date"])
        fv, nv = (f or {}).get("value"), o["value"]
        if transform == "pct":
            pf, pn = prev_first, prev_now
            prev_first, prev_now = fv, nv
            fv = (fv / pf - 1) * 100 if fv is not None and pf else None
            nv = (nv / pn - 1) * 100 if nv is not None and pn else None
        if fv is None or nv is None:
            continue
        rows.append({"date": o["date"], "first": round(fv, 4), "latest": round(nv, 4),
                     "revision": round(nv - fv, 4), "released": (f or {}).get("released")})
    rev = np.array([r["revision"] for r in rows]) if rows else np.array([])
    lat = np.array([r["latest"] for r in rows]) if rows else np.array([])
    fst = np.array([r["first"] for r in rows]) if rows else np.array([])
    stats = {}
    if rev.size >= 8:
        stats = {"mean_revision": round(float(rev.mean()), 4), "mean_abs_revision": round(float(np.abs(rev).mean()), 4),
                 "share_revised_up": round(float((rev > 0).mean()), 3),
                 "sign_flips": int(((fst > 0) != (lat > 0)).sum()) if transform == "pct" else None,
                 "correlation_first_vs_latest": round(float(np.corrcoef(fst, lat)[0, 1]), 3)}
    return {"series": series, "transform": transform, "rows": rows, "stats": stats, "source": "ALFRED (St. Louis Fed)"}


# ── Reproducible revision comparison (small supported set first) ─────────────────────────────────────────────────
REVISION_SERIES = {"PAYEMS": "Nonfarm payrolls (thousands, SA)", "CPIAUCSL": "CPI-U, all items (index, SA)",
                   "UNRATE": "Unemployment rate (%, SA)", "INDPRO": "Industrial production (index, SA)",
                   "GDPC1": "Real GDP (bn chained 2017 $, SAAR)"}


def revision_comparison(series: str, start: str = "2018-01-01") -> Dict[str, Any]:
    """Every observation's first official vintage vs its latest value, from ALFRED real-time periods.

    Dates are ALFRED vintage DATES (realtime_start), not publication timestamps — no time of day is invented. This is
    IMPORTED history: it documents what the publisher released, and it never counts as this application's prospective
    collection record or as live predictive evidence. The inputs' digest makes the comparison reproducible.
    """
    import hashlib
    import json as _json
    if series not in REVISION_SERIES:
        raise ValueError(f"Revision comparison supports {', '.join(REVISION_SERIES)} so far.")
    rows = vintage_history(series, start)
    by: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["date"], []).append(r)
    out = []
    for d in sorted(by):
        v = sorted(by[d], key=lambda r: r["available_from"])
        first, last = v[0], v[-1]
        out.append({"period": d, "first_value": first["value"], "first_vintage_date": first["available_from"],
                    "latest_value": last["value"], "latest_vintage_date": last["available_from"], "vintages": len(v),
                    "revision": None if first["value"] is None or last["value"] is None else round(last["value"] - first["value"], 6)})
    digest = hashlib.sha256(_json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()
    return {"series": series, "label": REVISION_SERIES[series], "start": start, "observations": out,
            "source": "ALFRED (St. Louis Fed) real-time periods, output_type=1", "inputs_sha256": digest,
            "date_semantics": "vintage dates are calendar dates of availability; no publication time of day is implied",
            "imported_history": True, "counts_as_prospective_evidence": False}
