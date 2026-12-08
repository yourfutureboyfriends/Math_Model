"""
Event feeds for every major market (EVNT, worldwide tabs) — what the nightly consensus snapshot can tell about the
largest stocks in 49 markets, where SEC filings can't:

  revisions    the largest 30-day changes in consensus EPS (consensus_snapshots.revisions), by region and market
  surprises    the last reported quarter's EPS against the consensus estimate (Yahoo earningsHistory), recent quarters
  calendar     who reports in the coming days (Yahoo calendarEvents), with the consensus for the quarter
  reactions    the share-price move against the home index around each report: report dates are taken from snapshots
               recorded *before* the report (so the date was known in advance), prices from Yahoo

Insider buying, 13D stakes, 8-K red flags and 13F positions come from SEC filings and stay US-only (event_feeds.py).
"""
from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

SOURCE = "Platform consensus snapshots (Yahoo earnings calendar, earnings history and consensus); Yahoo daily prices"
RECENT_QUARTER_DAYS = 120          # surprises only for quarters that ended within this many days
MAX_SURPRISE = 1.0                 # beyond ±100% the estimate was near zero: set aside, listed by name
REACTION_DAYS = 21                 # reports in the last 21 calendar days
SESSIONS_AROUND = 1                # close the session before → close the session after the reaction day


def _rows(sql: str, args: tuple = (), db=None) -> List[Dict[str, Any]]:
    from api.marketdata import consensus_snapshots as cs
    c = cs._conn(db)
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()


def _latest_day(table: str, db=None) -> Optional[str]:
    r = _rows(f"SELECT MAX(date) AS d FROM {table}", (), db)
    return r[0]["d"] if r else None


def _filter(rows: List[Dict[str, Any]], region: Optional[str], country: Optional[str]) -> List[Dict[str, Any]]:
    return [r for r in rows if (not region or r.get("region") == region) and (not country or r.get("country") == country)]


def surprises(region: Optional[str] = None, country: Optional[str] = None, limit: int = 30, today: Optional[date] = None,
              db=None) -> Dict[str, Any]:
    """The biggest beats and misses on the last reported quarter, for quarters that ended recently."""
    day = _latest_day("earnings", db)
    if not day:
        raise LookupError("No earnings data recorded yet — the nightly consensus snapshot records it.")
    cutoff = ((today or date.today()) - timedelta(days=RECENT_QUARTER_DAYS)).isoformat()
    rows = _rows("SELECT e.*, s.name, s.country, s.region, s.sector FROM earnings e JOIN stocks s USING (symbol) "
                 "WHERE e.date = ? AND e.last_quarter >= ? AND e.surprise IS NOT NULL AND e.eps_estimate IS NOT NULL", (day, cutoff), db)
    rows = [r for r in _filter(rows, region, country) if r["eps_estimate"] != 0]
    large = sorted(r["symbol"] for r in rows if abs(r["surprise"]) > MAX_SURPRISE)
    rows = [r for r in rows if abs(r["surprise"]) <= MAX_SURPRISE]
    rows.sort(key=lambda r: -r["surprise"])
    keep = ("symbol", "name", "country", "region", "sector", "last_quarter", "eps_actual", "eps_estimate", "surprise", "beats_4", "quarters")
    def trim(rs):
        return [{k: r[k] for k in keep} for r in rs]
    beat = sum(1 for r in rows if r["surprise"] > 0)
    return {"date": day, "count": len(rows), "beat_share": round(beat / len(rows), 3) if rows else None, "excluded_large": large,
            "beats": trim([r for r in rows if r["surprise"] > 0][:limit]), "misses": trim([r for r in reversed(rows) if r["surprise"] < 0][:limit]),
            "source": SOURCE,
            "note": ("Last reported quarter's EPS against the consensus estimate just before the report (Yahoo). Quarters ending "
                     f"in the last {RECENT_QUARTER_DAYS} days. Surprises beyond ±100% (an estimate near zero) are set aside.")}


def calendar(days: int = 14, region: Optional[str] = None, country: Optional[str] = None, today: Optional[date] = None,
             db=None) -> Dict[str, Any]:
    """Stocks reporting in the next `days` days, with the consensus EPS for the quarter and the number of analysts."""
    day = _latest_day("earnings", db)
    if not day:
        raise LookupError("No earnings data recorded yet — the nightly consensus snapshot records it.")
    t0 = today or date.today()
    rows = _rows("SELECT e.symbol, e.next_date, s.name, s.country, s.region, s.sector, q.eps_avg AS eps_estimate, q.eps_n AS analysts, "
                 "q.currency, e.beats_4, e.quarters FROM earnings e JOIN stocks s USING (symbol) "
                 "LEFT JOIN estimates q ON q.symbol = e.symbol AND q.date = e.date AND q.period = '0q' "
                 "WHERE e.date = ? AND e.next_date >= ? AND e.next_date <= ?",
                 (day, t0.isoformat(), (t0 + timedelta(days=days)).isoformat()), db)
    rows = _filter(rows, region, country)
    rows.sort(key=lambda r: (r["next_date"], -(r["analysts"] or 0)))
    by_day: Dict[str, int] = {}
    for r in rows:
        by_day[r["next_date"]] = by_day.get(r["next_date"], 0) + 1
    return {"date": day, "days": days, "count": len(rows), "rows": rows, "by_day": sorted(by_day.items()), "source": SOURCE,
            "note": "Report dates as Yahoo lists them (some are estimated by the exchange or Yahoo until the company confirms)."}


def _closes(symbols: List[str]) -> Dict[str, List[tuple]]:
    """{symbol: [(date, close)] oldest first} for two months, one batched Yahoo download."""
    from api.marketdata.core import _download_nolock
    out: Dict[str, List[tuple]] = {}
    if not symbols:
        return out
    df = _download_nolock(symbols, period="3mo", progress=False, group_by="ticker", threads=True, auto_adjust=True)
    for s in symbols:
        try:
            ser = (df[s]["Close"] if len(symbols) > 1 else df["Close"]).dropna()
            out[s] = [(ts.date().isoformat(), float(v)) for ts, v in ser.items() if math.isfinite(float(v))]
        except Exception:                                        # noqa: BLE001 — that symbol just has no reaction
            continue
    return out


def reaction(series: List[tuple], bench: List[tuple], report_day: str) -> Optional[Dict[str, Any]]:
    """Excess return from the close before the report day to the close after it (the report may come before the
    open, during the session or after the close — the window spans all three), against the home index."""
    days = [d for d, _ in series]
    i = next((k for k, d in enumerate(days) if d >= report_day), None)
    if i is None or i < 1:
        return None
    j = min(i + SESSIONS_AROUND, len(series) - 1)
    b = dict(bench)

    def bval(d):
        prior = [v for dd, v in bench if dd <= d]
        return b.get(d) or (prior[-1] if prior else None)
    s0, s1 = series[i - 1][1], series[j][1]
    b0, b1 = bval(series[i - 1][0]), bval(series[j][0])
    if not (s0 and s1 and b0 and b1):
        return None
    ex = (s1 / s0 - 1) - (b1 / b0 - 1)
    last = series[-1][1]
    drift = (last / s1 - 1) - ((bval(series[-1][0]) or b1) / b1 - 1) if j < len(series) - 1 else None
    return {"reaction_day": days[i], "window_complete": j == i + SESSIONS_AROUND, "excess_return": round(ex, 4),
            "drift_since": round(drift, 4) if drift is not None else None}


def reactions(region: Optional[str] = None, country: Optional[str] = None, limit: int = 30, today: Optional[date] = None,
              db=None, prices=None) -> Dict[str, Any]:
    """Price reactions to reports in the last REACTION_DAYS days, outside the US (US reactions come from 8-K filings).
    A report counts only if a snapshot taken before it already listed that date."""
    t0 = today or date.today()
    since = (t0 - timedelta(days=REACTION_DAYS)).isoformat()
    rows = _rows("SELECT e.symbol, e.next_date AS report_day, MAX(e.date) AS known_on, s.name, s.country, s.region, s.sector "
                 "FROM earnings e JOIN stocks s USING (symbol) WHERE e.next_date >= ? AND e.next_date < ? AND e.date < e.next_date "
                 "AND s.country != 'US' GROUP BY e.symbol, e.next_date", (since, t0.isoformat()), db)
    rows = _filter(rows, region, country)
    first = _rows("SELECT MIN(date) AS d FROM earnings", (), db)
    if not rows:
        return {"count": 0, "up": [], "down": [], "since": since, "recording_since": first[0]["d"] if first else None,
                "source": SOURCE, "note": ("No reports yet among dates recorded in advance. Reactions appear as report dates "
                                           "the snapshot has recorded pass — the record started on "
                                           f"{first[0]['d'] if first and first[0]['d'] else 'its first run'}.")}
    from api.marketdata import security
    bench = {r["symbol"]: security.home_benchmark(r["symbol"]) for r in rows}
    if prices is None:
        prices = _closes(sorted(set(bench) | set(bench.values())))
    out = []
    for r in rows:
        rx = reaction(prices.get(r["symbol"]) or [], prices.get(bench[r["symbol"]]) or [], r["report_day"])
        if rx:
            out.append({**{k: r[k] for k in ("symbol", "name", "country", "region", "sector", "report_day")},
                        "benchmark": bench[r["symbol"]], **rx})
    out.sort(key=lambda x: -x["excess_return"])
    return {"count": len(out), "up": [x for x in out if x["excess_return"] > 0][:limit],
            "down": [x for x in reversed(out) if x["excess_return"] < 0][:limit], "since": since,
            "recording_since": first[0]["d"] if first else None, "source": SOURCE,
            "note": ("Close before the report day to close after it, minus the home index over the same days. Only reports whose "
                     "date the snapshot had recorded beforehand are counted.")}


def build(kind: str, region: Optional[str] = None, country: Optional[str] = None, **kw) -> Dict[str, Any]:
    """One worldwide event feed, cached until the next snapshot."""
    from api.marketdata.core import _cached
    from api.marketdata import consensus_snapshots as cs
    fns = {"revisions": lambda: cs.revisions(region=region, country=country, limit=kw.get("limit", 30),
                                             min_analysts=kw.get("min_analysts", 3)),
           "surprises": lambda: surprises(region, country, kw.get("limit", 30)),
           "calendar": lambda: calendar(kw.get("days", 14), region, country),
           "reactions": lambda: reactions(region, country, kw.get("limit", 30))}
    if kind not in fns:
        raise ValueError(f"kind must be one of {', '.join(fns)}")
    stamp = int(cs.DB.stat().st_mtime) if cs.DB.exists() else 0
    key = f"wevents:{kind}:{region}:{country}:{sorted(kw.items())}:{stamp}:{date.today()}"
    return _cached(key, 6 * 3600, fns[kind])
