"""
Short-side screen (SHRT): US stocks ranked on what tends to go wrong for a share price, with what it would cost to
short them and the events that may explain it.

  Score (0–100, higher = more short-side features), the mean of four parts, each from sector percentiles in the
  fundamental screener's table (needs three of four):
    deteriorating   weak Piotroski score, high accruals, slowing revenue, shrinking margins, dilution
    balance sheet   high net debt to EBITDA, thin interest cover, weak current ratio
    expensive       low earnings and free-cash-flow yield, high EV / sales
    weak trend      poor 12-1 and 6-month returns
  Shown alongside, not scored:
    short interest  FINRA's latest bi-monthly file: shares short as % of shares outstanding, days to cover, change
    borrow          IBKR's stock-loan file: annual fee and lendable shares — the cost the screen must clear
    events          open-market insider selling and 8-K red flags in the last 30 days (event feeds, EVNT)

The score describes a stock; it is not a forecast. The platform's lab has tested the factors behind three of the four
parts (value, profitability, momentum) on the long side; the combined score itself is untested.
"""
from __future__ import annotations

import json
import logging
import math
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

STORE = Path(__file__).resolve().parents[2] / "data" / "processed" / "finra"
FINRA_SI = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
SOURCE = ("Fundamental screener table (SEC filings, Massive prices); FINRA consolidated short interest; Interactive "
          "Brokers stock-loan file; SEC Form 4 and 8-K filings (event feeds)")

# (metric, +1 if a high value is a short-side feature, -1 if a low one is)
PARTS: Dict[str, Dict[str, Any]] = {
    "deteriorating": {"label": "Deteriorating", "need": 3, "metrics": [
        ("piotroski", -1), ("accruals", 1), ("revenue_growth", -1), ("revenue_acceleration", -1),
        ("op_margin_change", -1), ("share_change_1y", 1)],
        "desc": "Weak Piotroski score, high accruals, slowing revenue, shrinking operating margin, share dilution"},
    "balance_sheet": {"label": "Balance sheet", "need": 2, "metrics": [
        ("net_debt_to_ebitda", 1), ("interest_coverage", -1), ("current_ratio", -1)],
        "desc": "High net debt to EBITDA, thin interest cover, weak current ratio"},
    "expensive": {"label": "Expensive", "need": 2, "metrics": [
        ("earnings_yield", -1), ("fcf_yield", -1), ("ev_sales", 1)],
        "desc": "Low earnings and free-cash-flow yield, high EV to sales"},
    "trend": {"label": "Weak trend", "need": 1, "metrics": [("ret_12_1", -1), ("ret_6m", -1)],
              "desc": "Poor 12-month (skipping the last month) and 6-month returns"},
}
LAB_FACTOR = {"deteriorating": "factor_quality", "balance_sheet": "factor_quality", "expensive": "factor_value",
              "trend": "factor_momentum"}
NEED_PARTS = 3
FINANCIAL_SECTORS = ("Financials", "Real Estate")


# ── Short interest (FINRA) ────────────────────────────────────────────────────────────────────────────────────────────
def _finra(body: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], int]:
    import requests
    for attempt in range(3):
        try:
            r = requests.post(FINRA_SI, json=body, headers={"Accept": "application/json"}, timeout=60)
        except requests.RequestException as e:
            err: Exception = e
        else:
            if r.status_code == 204:
                return [], 0
            if r.status_code == 200:
                return r.json(), int(r.headers.get("Record-Total") or 0)
            err = RuntimeError(f"HTTP {r.status_code}")
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"FINRA short interest unavailable ({err})")


def latest_settlement(today: Optional[date] = None, back: int = 45) -> Optional[str]:
    """The newest settlement date FINRA has published (they come mid-month and month-end, ~8 business days later)."""
    d = (today or date.today()) - timedelta(days=5)
    for _ in range(back):
        if d.weekday() < 5:
            _, n = _finra({"limit": 1, "compareFilters": [{"compareType": "EQUAL", "fieldName": "settlementDate",
                                                           "fieldValue": d.isoformat()}]})
            if n > 1000:                                           # a full market file, not a stray correction
                return d.isoformat()
        d -= timedelta(days=1)
    return None


def parse_short_interest(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{symbol (Yahoo style): shares short, previous, change %, days to cover, average daily volume}."""
    out = {}
    for r in rows:
        sym = str(r.get("symbolCode") or "").upper().replace(".", "-").replace("/", "-")
        cur = r.get("currentShortPositionQuantity")
        if not sym or cur is None:
            continue
        out[sym] = {"shares_short": float(cur), "previous": r.get("previousShortPositionQuantity"),
                    "change_pct": r.get("changePercent"), "days_to_cover": r.get("daysToCoverQuantity"),
                    "avg_daily_volume": r.get("averageDailyVolumeQuantity"), "settlement": r.get("settlementDate")}
    return out


def short_interest(today: Optional[date] = None) -> Dict[str, Any]:
    """The latest whole-market short-interest file (kept on disk per settlement date)."""
    from api.marketdata.core import _cached

    def fetch():
        sd = latest_settlement(today)
        if not sd:
            raise RuntimeError("No recent FINRA short-interest file found.")
        STORE.mkdir(parents=True, exist_ok=True)
        path = STORE / f"si_{sd}.json"
        if path.exists():
            return json.loads(path.read_text())
        rows, off = [], 0
        while True:
            page, total = _finra({"limit": 5000, "offset": off, "compareFilters": [
                {"compareType": "EQUAL", "fieldName": "settlementDate", "fieldValue": sd}]})
            rows += page
            off += len(page)
            if not page or off >= total:
                break
        out = {"settlement": sd, "rows": parse_short_interest(rows), "records": len(rows)}
        path.write_text(json.dumps(out))
        return out
    return _cached("short:finra_si", 12 * 3600, fetch)


# ── Scoring ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def part_scores(row: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Each part's 0–100 score from the row's sector percentiles (None without enough components)."""
    pct = row.get("pct") or {}
    out: Dict[str, Optional[float]] = {}
    for key, p in PARTS.items():
        vals = [(pct[m] if sign > 0 else 100 - pct[m]) for m, sign in p["metrics"] if pct.get(m) is not None]
        out[key] = round(sum(vals) / len(vals), 1) if len(vals) >= p["need"] else None
    return out


def composite(parts: Dict[str, Optional[float]]) -> Optional[float]:
    vals = [v for v in parts.values() if v is not None]
    return round(sum(vals) / len(vals), 1) if len(vals) >= NEED_PARTS else None


def insider_selling(today: Optional[date] = None) -> Dict[int, Dict[str, Any]]:
    """Per issuer CIK: open-market sales by officers and directors in the event-feed window, split by whether the
    filing says they were under a pre-set 10b5-1 plan. 10% holders are left out."""
    from api.marketdata import event_feeds as ef
    out: Dict[int, Dict[str, Any]] = {}
    seen = set()
    for d in ef.window_days(today):
        day = ef.load_day(d)
        for f in (day or {}).get("form4", []):
            for r in f["rows"]:
                if r["code"] != "S" or not r.get("value") or r.get("role") == "10% owner":
                    continue
                key = (f["issuer_cik"], r.get("date"), r.get("shares"), r.get("price"))
                if key in seen:                                    # one trade reported by related owners
                    continue
                seen.add(key)
                g = out.setdefault(f["issuer_cik"], {"value": 0.0, "unplanned_value": 0.0, "sellers": set(), "url": f["url"],
                                                     "last": ""})
                g["value"] += r["value"]
                if r.get("plan_10b5_1") is not True:
                    g["unplanned_value"] += r["value"]
                g["sellers"].add(r.get("owner_cik") or r["insider"])
                g["last"] = max(g["last"], r.get("date") or "")
    return {k: {**v, "sellers": len(v["sellers"]), "value": round(v["value"]), "unplanned_value": round(v["unplanned_value"])}
            for k, v in out.items()}


def red_flags_by_cik(today: Optional[date] = None) -> Dict[int, List[Dict[str, Any]]]:
    from api.marketdata import event_feeds as ef
    out: Dict[int, List[Dict[str, Any]]] = {}
    for d in ef.window_days(today):
        for e in (ef.load_day(d) or {}).get("eightk", []):
            flags = [c for c in e.get("items", []) if c in ef.RED_FLAGS and c != "3.01"]
            if flags and e.get("cik"):
                out.setdefault(e["cik"], []).append({"items": flags, "labels": [ef.RED_FLAGS[c] for c in flags],
                                                     "filed": e["filed"], "url": e["url"]})
    return out


def _borrow(sym: str, table: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    r = table.get(sym) or table.get(sym.replace("-", " ")) or table.get(sym.replace("-", "."))
    if not r:
        return None
    fee = r.get("fee")
    return {"fee": fee, "available": r.get("available"), "available_label": r.get("available_label"),
            "tier": None if fee is None else "general collateral" if fee < 0.5 else "warm" if fee < 5 else
            "hard to borrow" if fee < 50 else "extremely hard to borrow"}


def build_rows(table: Dict[str, Any], si: Dict[str, Dict[str, Any]], borrow: Dict[str, Dict[str, Any]],
               sales: Dict[int, Dict[str, Any]], flags: Dict[int, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    out = []
    for r in table.get("rows", []):
        parts = part_scores(r)
        score = composite(parts)
        if score is None or not r.get("price"):
            continue
        sym = r["symbol"]
        shares_out = r["market_cap"] / r["price"] if r.get("market_cap") and r.get("price") else None
        s = si.get(sym) or si.get(sym.replace("-", ""))        # FINRA writes class shares unseparated (BRKB)
        short = None
        if s:
            short = {**s, "pct_shares": round(s["shares_short"] / shares_out, 4) if shares_out else None}
        out.append({"symbol": sym, "name": r.get("name"), "sector": r.get("sector"), "industry": r.get("industry"),
                    "cik": r.get("cik"), "price": r.get("price"), "market_cap": r.get("market_cap"), "adv": r.get("adv_20d"),
                    "foreign": bool(r.get("foreign")), "score": score, "parts": parts,
                    "profile": {k: r.get(k) for k in ("factor_value", "factor_quality", "factor_growth", "factor_momentum", "factor_low_vol")},
                    "metrics": {m: r.get(m) for p in PARTS.values() for m, _ in p["metrics"]},
                    "short": short, "borrow": _borrow(sym, borrow), "insider_selling": sales.get(r.get("cik")),
                    "red_flags": flags.get(r.get("cik"), []), "period_end": r.get("period_end")})
    out.sort(key=lambda x: -x["score"])
    return out


def evidence() -> Dict[str, Any]:
    try:
        from api.marketdata import fundamental_screen as fs
        fe = fs.factor_evidence()["factors"]
    except Exception as e:                                       # noqa: BLE001
        logger.info("[short] factor evidence unavailable: %s", e)
        fe = {}
    parts = {k: {"lab_factor": LAB_FACTOR[k], "verdict": (fe.get(LAB_FACTOR[k]) or {}).get("verdict", "not tested"),
                 "tests": (fe.get(LAB_FACTOR[k]) or {}).get("tests", [])} for k in PARTS}
    return {"parts": parts,
            "short_interest": "Heavily shorted stocks have gone on to underperform on average (Asquith, Pathak & Ritter "
                              "2005; Boehmer, Huszar & Jordan 2010) — but crowded shorts can squeeze, and the effect is "
                              "concentrated where borrowing is expensive.",
            "borrow": "Stocks that are costly to borrow have underperformed, but much of that gap goes to the lender as "
                      "the fee (Drechsler & Drechsler 2014). A fee above a few percent a year is a cost the idea must beat.",
            "composite": "The combined score has not been tested by the platform. The lab tests each factor on the long "
                         "side over S&P 500 and S&P 1000 members since 2014."}


def table() -> Dict[str, Any]:
    """The full ranked table (cached 6 h): every scored stock with its parts, short interest, borrow and events."""
    from api.marketdata.core import _cached

    def fetch():
        from api.marketdata import bbgextra
        from api.marketdata import fundamental_screen as fs
        t = fs.load_table()
        if not t:
            raise LookupError("The fundamental table hasn't been built yet (FSCR rebuilds it nightly).")
        notes = []
        try:
            si = short_interest()
        except Exception as e:                                   # noqa: BLE001 — the screen works without it
            logger.warning("[short] short interest: %s", e)
            si, _ = {"rows": {}, "settlement": None}, notes.append(f"Short interest unavailable: {e}")
        try:
            bt = bbgextra.borrow_table("usa.txt")
        except Exception as e:                                   # noqa: BLE001
            logger.warning("[short] borrow file: %s", e)
            bt, _ = {"rows": {}, "as_of": None}, notes.append(f"Borrow fees unavailable: {e}")
        try:
            sales, flags = insider_selling(), red_flags_by_cik()
        except Exception as e:                                   # noqa: BLE001
            logger.warning("[short] events: %s", e)
            sales, flags = {}, {}
            notes.append(f"Insider and 8-K events unavailable: {e}")
        rows = build_rows(t, si["rows"], bt["rows"], sales, flags)
        return {"rows": rows, "built_at": t.get("built_at"), "price_date": t.get("price_date"),
                "short_interest_date": si.get("settlement"), "borrow_as_of": bt.get("as_of"), "notes": notes,
                "evidence": evidence(), "source": SOURCE}
    return _cached("short:table", 6 * 3600, fetch)


SORTS = ("score", "deteriorating", "balance_sheet", "expensive", "trend", "short_pct", "borrow_fee", "market_cap")


def screen(min_cap: float = 1e9, max_fee: Optional[float] = None, sectors: Optional[List[str]] = None,
           exclude_financials: bool = False, events_only: bool = False, min_short_pct: Optional[float] = None,
           sort: str = "score", limit: int = 100, offset: int = 0) -> Dict[str, Any]:
    """Filter and sort the ranked table."""
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {', '.join(SORTS)}")
    t = table()
    rows = t["rows"]
    keep = []
    for r in rows:
        if (r.get("market_cap") or 0) < min_cap:
            continue
        if sectors and r.get("sector") not in sectors:
            continue
        if exclude_financials and r.get("sector") in FINANCIAL_SECTORS:
            continue
        fee = (r.get("borrow") or {}).get("fee")
        if max_fee is not None and (r.get("borrow") is None or fee is None or fee > max_fee):
            continue                                              # not borrowable at IBKR, or too costly
        if events_only and not (r.get("red_flags") or (r.get("insider_selling") or {}).get("unplanned_value")):
            continue
        sp = (r.get("short") or {}).get("pct_shares")
        if min_short_pct is not None and (sp is None or sp < min_short_pct):
            continue
        keep.append(r)
    key = {
        "score": lambda r: r["score"], "market_cap": lambda r: r.get("market_cap") or 0,
        "short_pct": lambda r: (r.get("short") or {}).get("pct_shares") or -1,
        "borrow_fee": lambda r: (r.get("borrow") or {}).get("fee") or -1,
    }.get(sort) or (lambda r: r["parts"].get(sort) if r["parts"].get(sort) is not None else -1)
    keep.sort(key=key, reverse=True)
    sectors_all = sorted({r["sector"] for r in rows if r.get("sector")})
    return {"rows": keep[offset:offset + limit], "matched": len(keep), "total": len(rows), "sectors": sectors_all,
            "parts": {k: {"label": p["label"], "desc": p["desc"]} for k, p in PARTS.items()},
            **{k: t[k] for k in ("built_at", "price_date", "short_interest_date", "borrow_as_of", "notes", "evidence", "source")},
            "method": ("Each part is the average sector percentile of its components, flipped so 100 is the short-side "
                       "end; the score averages the parts (three of four needed). Short interest is shares short at the "
                       "settlement date as a share of shares outstanding (market value ÷ price), not of free float.")}
