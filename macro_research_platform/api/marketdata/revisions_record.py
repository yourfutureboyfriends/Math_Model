"""
A prospective record of analysts' estimate revisions, so their value can be tested on this platform's own data.

Yahoo publishes only today's revisions (the EPS consensus against 7/30/60/90 days ago and the count of analysts revising
up or down); no free source keeps the history. So the record starts now: after each US close, every symbol in the
universe gets one row — its revision direction (votes.revisions), the figures behind it and the closing price.
`score` compares the forward return of names whose revisions were rising with those falling, against the universe's
median, once observations are old enough; until then it says how much history there is.

Universe: REVISIONS_UNIVERSE (comma-separated), default 63 US large caps across sectors (docs §85, §93).
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import logging
import os
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)
DB = Path(__file__).resolve().parents[2] / "data" / "processed" / "revisions_record.sqlite"
DEFAULT_UNIVERSE = ("AAPL MSFT NVDA ORCL ADBE CRM CSCO TXN QCOM INTC GOOGL META NFLX DIS CMCSA VZ T KO PEP PG WMT COST MDLZ CL "
                    "KMB GIS JNJ PFE MRK ABBV AMGN LLY UNH BMY CAT HON UNP UPS LMT GE DE RTX AMZN HD MCD NKE SBUX LOW TJX BKNG "
                    "XOM CVX COP EOG SLB LIN SHW APD NEM NEE DUK SO D")
HORIZON_DAYS = 91           # forward return measured over about three months
MIN_DAYS_TO_SCORE = 20      # distinct capture days with a matured forward return before a comparison is shown


def universe() -> List[str]:
    raw = os.getenv("REVISIONS_UNIVERSE") or DEFAULT_UNIVERSE
    return list(dict.fromkeys(s.strip().upper() for s in raw.replace(",", " ").split() if s.strip()))


def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    p = path or DB
    p.parent.mkdir(parents=True, exist_ok=True)
    c = connect_db(p, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS observations(
        day TEXT, symbol TEXT, observed TEXT, direction TEXT, eps REAL, change_30d REAL, change_90d REAL,
        breadth_30d REAL, close REAL, payload TEXT, PRIMARY KEY(day, symbol))""")
    return c


def observe(symbol: str) -> Optional[Dict[str, Any]]:
    """Today's revisions and close for one symbol (None when Yahoo has neither)."""
    import yfinance as yf
    from api.marketdata.votes import _frame_dict, revisions
    tk = yf.Ticker(symbol)
    rev = revisions(_frame_dict(tk.eps_trend), _frame_dict(tk.eps_revisions))
    close = None
    try:
        close = float(tk.fast_info["last_price"])
    except Exception:                                                  # noqa: BLE001
        close = None
    if rev is None and close is None:
        return None
    row = (rev or {}).get("next_year") or (rev or {}).get("this_year") or {}
    return {"direction": (rev or {}).get("direction"), "eps": row.get("eps"), "change_30d": row.get("change_30d"),
            "change_90d": row.get("change_90d"), "breadth_30d": row.get("breadth_30d"), "close": close, "revisions": rev}


def collect(day: Optional[str] = None, symbols: Optional[List[str]] = None, path: Optional[Path] = None,
            observer=observe, pause: float = 0.3) -> Dict[str, Any]:
    """One row per symbol for `day` (today by default); a symbol already recorded that day is not fetched again."""
    day = day or date.today().isoformat()
    names = symbols or universe()
    saved, failed = 0, []
    with connect(path) as c:
        have = {r[0] for r in c.execute("SELECT symbol FROM observations WHERE day=?", (day,))}
        for s in names:
            if s in have:
                continue
            try:
                o = observer(s)
            except Exception as e:                                     # noqa: BLE001 — one symbol, not the run
                failed.append(s)
                logger.info("[revisions] %s: %s", s, e)
                continue
            if not o:
                failed.append(s)
                continue
            c.execute("INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (day, s, datetime.now(timezone.utc).isoformat(timespec="seconds"), o.get("direction"), o.get("eps"),
                       o.get("change_30d"), o.get("change_90d"), o.get("breadth_30d"), o.get("close"),
                       json.dumps(o.get("revisions"), default=str)))
            saved += 1
            if pause:
                time.sleep(pause)
    out = {"day": day, "saved": saved, "already": len(have), "failed": failed, "universe": len(names)}
    logger.info("[revisions] record %s: %d saved, %d already, %d failed", day, saved, len(have), len(failed))
    return out


def score(today: Optional[date] = None, path: Optional[Path] = None, horizon_days: int = HORIZON_DAYS) -> Dict[str, Any]:
    """Forward return (close `horizon_days` later, the nearest capture at or after it) of rising and falling names
    against the universe median on each capture day; averaged over the capture days whose horizon has passed."""
    today = today or date.today()
    with connect(path) as c:
        rows = [dict(r) for r in c.execute("SELECT day, symbol, direction, close FROM observations WHERE close IS NOT NULL")]
    days = sorted({r["day"] for r in rows})
    by_day: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for r in rows:
        by_day.setdefault(r["day"], {})[r["symbol"]] = r
    out = {"capture_days": len(days), "first_day": days[0] if days else None, "last_day": days[-1] if days else None,
           "horizon_days": horizon_days, "matured_days": 0, "rising_minus_median": None, "falling_minus_median": None}
    spreads_up, spreads_down = [], []
    for d in days:
        target = (date.fromisoformat(d) + timedelta(days=horizon_days)).isoformat()
        if target > today.isoformat():
            continue
        later = next((x for x in days if x >= target), None)
        if later is None:
            continue
        rets = {s: by_day[later][s]["close"] / r["close"] - 1 for s, r in by_day[d].items()
                if s in by_day[later] and r["close"] and by_day[later][s]["close"]}
        if len(rets) < 10:
            continue
        m = median(rets.values())
        up = [v - m for s, v in rets.items() if by_day[d][s]["direction"] == "rising"]
        down = [v - m for s, v in rets.items() if by_day[d][s]["direction"] == "falling"]
        if up:
            spreads_up.append(sum(up) / len(up))
        if down:
            spreads_down.append(sum(down) / len(down))
        out["matured_days"] += 1
    if out["matured_days"] >= MIN_DAYS_TO_SCORE:
        out["rising_minus_median"] = round(sum(spreads_up) / len(spreads_up), 4) if spreads_up else None
        out["falling_minus_median"] = round(sum(spreads_down) / len(spreads_down), 4) if spreads_down else None
        out["status"] = "scored"
    else:
        out["status"] = (f"collecting: {out['capture_days']} capture day(s); a comparison needs {MIN_DAYS_TO_SCORE} days whose "
                         f"{horizon_days}-day forward return has matured (first possible around "
                         f"{(date.fromisoformat(days[0]) + timedelta(days=horizon_days + 28)).isoformat() if days else 'three months after the first capture'})")
    return out
