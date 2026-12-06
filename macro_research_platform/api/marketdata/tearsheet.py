"""
Stock tearsheet (TEAR): one page on one US-listed company, assembled from what the platform already has.

  company        name, sector, industry, country, employees, business summary, exchange (Yahoo profile)
  price          last price and day change; 1-, 3-, 12-month and year-to-date returns against SPY; 52-week range;
                 a year of closes for the chart (Massive store, Yahoo fallback)
  fundamentals   growth, margins, returns, balance sheet and valuation with sector percentiles; the factor profile
                 (fundamental screener, from the company's own SEC filings)
  earnings       next report date, the last four surprises, beat rate (Yahoo consensus)
  analysts       rating, number of analysts, price targets and implied move, latest rating changes (Yahoo)
  short side     short-screen score and parts, FINRA short interest, IBKR borrow fee (SHRT)
  ownership      tracked 13F funds holding it in their latest filing; insiders' open-market buying and selling
                 over six months (SEC Form 4)
  events         last 30 days from the event feeds: insider cluster buys, 13D stakes, 8-K red flags, earnings reaction

Every section is fetched on its own with a time limit; one that fails says why and the rest still render.
"Highlights" lists notable facts from the sections — descriptive, never a recommendation.
"""
from __future__ import annotations

import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)
SECTION_TIMEOUT = 45
_SYMBOL = re.compile(r"^[A-Z]{1,5}([.-][A-Z])?$")
FUNDAMENTALS = [  # (metric, label, unit, which end is better)
    ("revenue_growth", "Revenue growth", "pct", "high"), ("revenue_cagr_3y", "Revenue 3-yr CAGR", "pct", "high"),
    ("gross_margin", "Gross margin", "pct", "high"), ("operating_margin", "Operating margin", "pct", "high"),
    ("fcf_margin", "FCF margin", "pct", "high"), ("roic", "ROIC", "pct", "high"), ("roe", "ROE", "pct", "high"),
    ("net_debt_to_ebitda", "Net debt / EBITDA", "x", "low"), ("interest_coverage", "Interest cover", "x", "high"),
    ("piotroski", "Piotroski score", "score", "high"), ("share_change_1y", "Share count change 1y", "pct", "low"),
    ("pe", "P/E", "x", "low"), ("ev_ebit", "EV / EBIT", "x", "low"), ("ev_sales", "EV / sales", "x", "low"),
    ("fcf_yield", "FCF yield", "pct", "high"), ("dividend_yield", "Dividend yield", "pct", None),
]
SOURCES = {
    "company": "Yahoo Finance profile", "price": "Massive daily prices (Yahoo fallback); Yahoo quote",
    "fundamentals": "Company's SEC filings via the fundamental screener (FSCR)", "earnings": "Yahoo Finance consensus",
    "analysts": "Yahoo Finance", "short_side": "Short-side screen (SHRT): FINRA short interest, IBKR stock-loan file",
    "ownership": "SEC 13F filings of tracked funds; SEC Form 4 filings",
    "events": "Event feeds (EVNT): SEC Form 4, 8-K and Schedule 13D filings",
}


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


# ── Sections ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def company(sym: str) -> Dict[str, Any]:
    from api.marketdata import core
    p = core.profile(sym)
    desc = (p.get("description") or "").strip()
    if len(desc) > 900:
        cut = desc[:900].rsplit(". ", 1)[0]
        desc = cut + "." if cut else desc[:900] + "…"
    return {k: p.get(k) for k in ("name", "type", "exchange", "currency", "sector", "industry", "country", "website",
                                  "employees")} | {"description": desc, "valuation": p.get("valuation") or {},
                                                   "analyst_snapshot": p.get("analysts") or {}}


def _ret(c: List[float], n: int) -> Optional[float]:
    if len(c) <= n or not c[-1 - n] or c[-1 - n] <= 0:
        return None
    return c[-1] / c[-1 - n] - 1


def price(sym: str) -> Dict[str, Any]:
    from api.providers import massive
    closes = massive.panel([sym, "SPY"], days=260, field="c")
    if closes is None or closes.empty or sym not in closes.columns:
        from api.marketdata import security
        h = security.history(sym, "1y", "1d")
        pts = [(r["date"][:10], _num(r.get("close"))) for r in h.get("bars") or h.get("data") or []]
        series = [(d, c) for d, c in pts if c]
        spy: List[float] = []
        source = "Yahoo daily prices"
    else:
        s = closes[sym].dropna()
        series = [(ts.date().isoformat(), float(v)) for ts, v in s.items()]
        spy = [float(v) for v in closes["SPY"].reindex(s.index).ffill().tolist()]
        source = "Massive daily prices"
    if len(series) < 20:
        raise LookupError("Not enough price history.")
    c = [v for _, v in series]
    year = str(date.today().year)
    ytd_i = next((i for i, (d, _) in enumerate(series) if d >= f"{year}-01-01"), None)

    def rel(n):
        a = _ret(c, n)
        b = _ret(spy, n) if len(spy) == len(c) else None
        return {"stock": a, "vs_spy": (a - b) if a is not None and b is not None else None}
    out = {"last": c[-1], "as_of": series[-1][0], "high_52w": max(c), "low_52w": min(c),
           "off_high": c[-1] / max(c) - 1, "returns": {"1m": rel(21), "3m": rel(63), "12m": rel(len(c) - 1)},
           "chart": [{"date": d, "close": round(v, 4)} for d, v in series], "source": source}
    if ytd_i and ytd_i > 0:
        n = len(c) - ytd_i
        out["returns"]["ytd"] = rel(n)
    try:
        from api.marketdata import core
        q = core.quote(sym)
        out["quote"] = {k: q.get(k) for k in ("price", "change", "change_pct", "time", "market_state", "currency")}
    except Exception as e:                                       # noqa: BLE001 — the daily close stands in
        logger.debug("[tear] quote %s: %s", sym, e)
    return out


def fundamentals(sym: str) -> Dict[str, Any]:
    from api.marketdata import fundamental_screen as fs
    t = fs.load_table()
    if not t:
        raise LookupError("The fundamental table hasn't been built yet.")
    row = next((r for r in t["rows"] if r["symbol"] == sym), None)
    if row is None:
        raise LookupError(f"{sym} isn't in the fundamental table (not a US-listed SEC filer with current statements).")
    pct = row.get("pct") or {}
    metrics = [{"key": k, "label": lbl, "unit": u, "better": b, "value": _num(row.get(k)), "sector_pct": pct.get(k)}
               for k, lbl, u, b in FUNDAMENTALS]
    prof = fs.profile(sym)
    return {"sector": row.get("sector"), "industry": row.get("industry"), "market_cap": row.get("market_cap"),
            "enterprise_value": row.get("enterprise_value"), "period_end": row.get("period_end"), "filed": row.get("filed"),
            "currency": row.get("currency"), "metrics": metrics,
            "factors": [{"key": f["key"], "label": f["label"], "score": f["score"], "verdict": f["evidence"]["verdict"]}
                        for f in prof.get("factors", [])], "peers": prof.get("peers")}


def earnings(sym: str) -> Dict[str, Any]:
    from api.marketdata import security
    e = security.earnings(sym)
    return {"next": (e.get("upcoming") or [None])[0], "history": (e.get("history") or [])[:4],
            "beat_rate": e.get("beat_rate"), "avg_surprise_pct": e.get("avg_surprise_pct"),
            "sample": e.get("surprise_sample"), "estimates": e.get("estimates")}


def analysts(sym: str) -> Dict[str, Any]:
    from api.marketdata import security
    a = security.analysts(sym)
    t = a.get("targets") or {}
    return {"recommendation": a.get("recommendation"), "recommendation_mean": a.get("recommendation_mean"),
            "analysts": a.get("analysts"), "target_mean": t.get("mean"), "target_low": t.get("low"),
            "target_high": t.get("high"), "target_median": t.get("median"), "summary": (a.get("summary") or [])[:1],
            "changes": (a.get("changes") or [])[:5]}


def short_side(sym: str) -> Dict[str, Any]:
    from api.marketdata import short_screen as ss
    t = ss.table()
    row = next((r for r in t["rows"] if r["symbol"] == sym), None)
    if row is None:
        raise LookupError("No short-screen score (needs enough figures in at least three of the four parts).")
    rank = 1 + sum(1 for r in t["rows"] if r["score"] > row["score"])
    return {"score": row["score"], "rank": rank, "of": len(t["rows"]), "parts": row["parts"], "short": row["short"],
            "borrow": row["borrow"], "short_interest_date": t.get("short_interest_date"), "borrow_as_of": t.get("borrow_as_of")}


def ownership(sym: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"funds": [], "insiders": None}
    try:
        from api.quant import smartmoney as sm
        import json as _json
        p = sm.CACHE / "panel.json"
        if p.exists():
            pn = _json.loads(p.read_text())["filings"]
            today = date.today().isoformat()
            for cik, f in sm._latest(pn, today, ("quant", "multi", "market_maker", "macro", "fundamental")).items():
                for r in f["top"]:
                    if r.get("ticker") == sym:
                        out["funds"].append({"name": sm.FUNDS[cik]["name"], "style": sm.FUNDS[cik]["style"],
                                             "weight": round(r["weight"], 4), "period": f["period"]})
            out["funds"].sort(key=lambda x: -x["weight"])
            out["funds_note"] = "Among the 21 funds the platform tracks, each filing's 60 largest positions."
    except Exception as e:                                       # noqa: BLE001
        logger.debug("[tear] 13F %s: %s", sym, e)
    try:
        from api.marketdata import extras
        d = extras.insiders(sym, limit=30)
        out["insiders"] = {k: d.get(k) for k in ("open_market_buys_6m", "open_market_sales_6m", "buyers_6m", "sellers_6m")}
        out["insiders"]["latest"] = [{k: r.get(k) for k in ("date", "insider", "role", "code", "value", "plan_10b5_1")}
                                     for r in d.get("transactions", []) if r.get("code") in ("P", "S")][:5]
    except Exception as e:                                       # noqa: BLE001
        logger.debug("[tear] insiders %s: %s", sym, e)
    if not out["funds"] and out["insiders"] is None:
        raise LookupError("No 13F or Form 4 data for this company.")
    return out


def events(sym: str) -> Dict[str, Any]:
    from api.marketdata import event_feeds as ef
    snap = ef.load_snapshot()
    if not snap:
        raise LookupError("The event feeds haven't been built yet.")
    f = snap.get("feeds") or {}
    pick = lambda rows: [r for r in rows or [] if r.get("symbol") == sym]
    earn = f.get("earnings") or {}
    return {"insiders": pick(f.get("insiders")), "activists": pick(f.get("activists")), "red_flags": pick(f.get("red_flags")),
            "earnings": pick((earn.get("up") or []) + (earn.get("down") or [])),
            "revision": next(iter(pick(((f.get("revisions") or {}).get("up") or []) + ((f.get("revisions") or {}).get("down") or []))), None),
            "fund_adds": pick((f.get("funds") or {}).get("names")),
            "coverage": {k: (snap.get("coverage") or {}).get(k) for k in ("first", "last", "days_read", "business_days")}}


SECTIONS: Dict[str, Callable[[str], Dict[str, Any]]] = {
    "company": company, "price": price, "fundamentals": fundamentals, "earnings": earnings, "analysts": analysts,
    "short_side": short_side, "ownership": ownership, "events": events,
}


# ── Highlights ────────────────────────────────────────────────────────────────────────────────────────────────────────
def highlights(s: Dict[str, Dict[str, Any]]) -> List[Dict[str, str]]:
    """Notable facts drawn from the sections, each tagged positive / negative / neutral. Descriptive only."""
    out: List[Dict[str, str]] = []

    def add(tone, text):
        out.append({"tone": tone, "text": text})
    fd = (s.get("fundamentals") or {}).get("data")
    if fd:
        for f in fd.get("factors", []):
            if f["score"] is not None and f["score"] >= 85:
                add("positive" if f["key"] != "factor_low_vol" else "neutral", f"{f['label']} score {f['score']:.0f} of 100 within {fd['sector']}")
            elif f["score"] is not None and f["score"] <= 15 and f["key"] in ("factor_quality", "factor_value"):
                add("negative", f"{f['label']} score {f['score']:.0f} of 100 within {fd['sector']}")
    pr = (s.get("price") or {}).get("data")
    if pr:
        r12 = (pr["returns"].get("12m") or {}).get("vs_spy")
        if r12 is not None and abs(r12) >= 0.25:
            add("neutral", f"{'Ahead of' if r12 > 0 else 'Behind'} SPY by {abs(r12) * 100:.0f} points over 12 months")
        if pr["off_high"] <= -0.4:
            add("negative", f"{abs(pr['off_high']) * 100:.0f}% below its 52-week high")
    an = (s.get("analysts") or {}).get("data")
    if an and an.get("target_mean") and pr:
        up = an["target_mean"] / pr["last"] - 1
        if abs(up) >= 0.25:
            add("neutral", f"Average analyst target implies {up * 100:+.0f}% ({an.get('analysts') or '?'} analysts)")
    ss = (s.get("short_side") or {}).get("data")
    if ss:
        sp = (ss.get("short") or {}).get("pct_shares")
        if sp is not None and sp >= 0.1:
            add("negative", f"{sp * 100:.0f}% of shares sold short")
        if ss["score"] >= 75:
            add("negative", f"Short-screen score {ss['score']:.0f} (rank {ss['rank']:,} of {ss['of']:,})")
        fee = (ss.get("borrow") or {}).get("fee")
        if fee is not None and fee >= 5:
            add("negative", f"Costly to borrow: {fee:.0f}% a year")
    ev = (s.get("events") or {}).get("data")
    if ev:
        for r in ev["insiders"]:
            add("positive", f"{r['buyers']} insider{'s' if r['buyers'] > 1 else ''} bought ${r['value'] / 1e6:.1f}M in the open market (to {r['last_date']})")
        for r in ev["activists"]:
            add("neutral", f"New 13D stake by {r.get('filer') or 'a holder'} ({r['filed']})")
        for r in ev["red_flags"]:
            add("negative", f"8-K: {'; '.join(r['labels'])} ({r['filed']})")
        for r in ev["earnings"]:
            add("positive" if r["excess_return_3d"] > 0 else "negative",
                f"Earnings reaction {r['excess_return_3d'] * 100:+.0f}% vs SPY ({r['reaction_day']})")
        for r in ev["fund_adds"]:
            add("neutral", f"New position for {', '.join(x['name'] for x in r['funds'][:3])} (13F)")
    ea = (s.get("earnings") or {}).get("data")
    if ea and ea.get("beat_rate") is not None and (ea.get("sample") or 0) >= 4:
        if ea["beat_rate"] >= 0.9 or ea["beat_rate"] <= 0.4:
            add("neutral", f"Beat consensus EPS in {ea['beat_rate'] * 100:.0f}% of the last {ea['sample']} quarters")
    return out


def build(symbol: str) -> Dict[str, Any]:
    """The tearsheet: every section fetched in parallel, each with its own result or reason."""
    from api.marketdata.core import _cached
    sym = symbol.strip().upper().replace(".", "-")
    if not _SYMBOL.match(sym):
        raise ValueError("Tearsheets cover US-listed stocks (tickers like AAPL or BRK-B).")

    def fetch():
        sections: Dict[str, Dict[str, Any]] = {}
        ex = ThreadPoolExecutor(len(SECTIONS), thread_name_prefix="tearsheet")
        futs = {k: ex.submit(fn, sym) for k, fn in SECTIONS.items()}
        deadline = time.monotonic() + SECTION_TIMEOUT                # one shared budget, not one per section
        for k, fut in futs.items():
            try:
                sections[k] = {"ok": True, "data": fut.result(timeout=max(0.0, deadline - time.monotonic())),
                               "source": SOURCES[k]}
            except FutureTimeout:
                sections[k] = {"ok": False, "reason": "Took too long — try again shortly.", "source": SOURCES[k]}
            except Exception as e:                               # noqa: BLE001 — one section never sinks the page
                msg = str(e) if isinstance(e, (LookupError, ValueError)) or type(e).__name__ == "NotFound" else \
                    f"Unavailable ({type(e).__name__})."
                sections[k] = {"ok": False, "reason": msg, "source": SOURCES[k]}
        ex.shutdown(wait=False, cancel_futures=True)             # a slow provider call finishes in the background
        comp = sections["company"].get("data") or {}
        if not sections["company"]["ok"] and not sections["fundamentals"]["ok"] and not sections["price"]["ok"]:
            raise LookupError(f"No data found for {sym}.")
        if comp.get("type") and comp["type"] != "Stock":
            raise ValueError(f"{sym} is a {comp['type'].lower()}, not a stock — tearsheets cover companies.")
        return {"symbol": sym, "name": comp.get("name") or ((sections["fundamentals"].get("data") or {}).get("name")) or sym,
                "sections": sections, "highlights": highlights(sections),
                "source": "; ".join(dict.fromkeys(SOURCES.values())),
                "coverage": f"{sum(1 for v in sections.values() if v['ok'])} of {len(sections)} sections available",
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "disclaimer": "Compiled from public data for research. Not investment advice; figures may be delayed or "
                              "revised — check the filings before relying on them."}
    return _cached(f"tear:{sym}", 30 * 60, fetch)
