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
# AAPL, BRK-B, 7203.T, 0700.HK, VOLV-B.ST, 005930.KS, RELIANCE.NS
_SYMBOL = re.compile(r"^[A-Z0-9]{1,12}(-[A-Z0-9]{1,3})?(\.[A-Z]{1,4})?$")


EXCHANGE_LETTERS = {"L", "T", "F", "V"}


def normalize(symbol: str) -> str:
    """Upper case; a US share class written with a dot (BRK.B) becomes Yahoo's dash (BRK-B); exchange suffixes stay."""
    s = symbol.strip().upper()
    m = re.fullmatch(r"([A-Z]{1,5})\.([A-Z])", s)
    # single-letter exchange suffixes (London, Tokyo, Frankfurt, TSX Venture) are not share classes
    return f"{m.group(1)}-{m.group(2)}" if m and m.group(2) not in EXCHANGE_LETTERS else s


def is_us(sym: str) -> bool:
    """A US listing has no exchange suffix."""
    return "." not in sym
FUNDAMENTALS = [  # (metric, label, unit, which end is better)
    ("revenue_growth", "Revenue growth", "pct", "high"), ("revenue_cagr_3y", "Revenue 3-yr CAGR", "pct", "high"),
    ("gross_margin", "Gross margin", "pct", "high"), ("operating_margin", "Operating margin", "pct", "high"),
    ("fcf_margin", "FCF margin", "pct", "high"), ("roic", "ROIC", "pct", "high"), ("roe", "ROE", "pct", "high"),
    ("net_debt_to_ebitda", "Net debt / EBITDA", "x", "low"), ("interest_coverage", "Interest cover", "x", "high"),
    ("piotroski", "Piotroski score", "score", "high"), ("share_change_1y", "Share count change 1y", "pct", "low"),
    ("pe", "P/E", "x", "low"), ("ev_ebit", "EV / EBIT", "x", "low"), ("ev_sales", "EV / sales", "x", "low"),
    ("fcf_yield", "FCF yield", "pct", "high"), ("dividend_yield", "Dividend yield", "pct", None),
]
WORLD_FUNDAMENTALS = [  # world screener metrics shown for companies outside the SEC table
    ("revenue_growth", "Revenue growth (quarter y/y)", "pct", "high"), ("earnings_growth", "Earnings growth (quarter y/y)", "pct", "high"),
    ("gross_margin", "Gross margin", "pct", "high"), ("operating_margin", "Operating margin", "pct", "high"),
    ("profit_margin", "Net margin", "pct", "high"), ("roe", "ROE", "pct", "high"), ("roa", "ROA", "pct", "high"),
    ("debt_to_equity", "Debt / equity", "pct", "low"), ("current_ratio", "Current ratio", "x", "high"),
    ("trailing_pe", "P/E", "x", "low"), ("forward_pe", "Forward P/E", "x", "low"), ("ev_to_ebitda", "EV / EBITDA", "x", "low"),
    ("price_to_book", "P/B", "x", "low"), ("fcf_yield", "FCF yield", "pct", "high"), ("dividend_yield", "Dividend yield", "pct", None),
    ("payout_ratio", "Payout ratio", "pct", None),
]
SOURCES = {
    "company": "Yahoo Finance profile", "price": "Daily prices (Massive for US, Yahoo elsewhere) vs the home-market index",
    "estimates": "Platform consensus snapshots (Yahoo analyst consensus, recorded daily)",
    "positioning": "Crowding (CRWD): ratings, momentum, ownership, regulator short positions, IBKR borrow",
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
    from api.marketdata.consensus_snapshots import SECTOR_GICS
    out = {k: p.get(k) for k in ("name", "type", "exchange", "currency", "sector", "industry", "country", "website",
                                 "employees")} | {"description": desc, "valuation": p.get("valuation") or {},
                                                  "analyst_snapshot": p.get("analysts") or {}}
    out["sector"] = SECTOR_GICS.get(out["sector"], out["sector"])        # the same sector names as the screeners
    return out


def _ret(c: List[float], n: int) -> Optional[float]:
    if len(c) <= n or not c[-1 - n] or c[-1 - n] <= 0:
        return None
    return c[-1] / c[-1 - n] - 1


def _yahoo_closes(sym: str) -> List[tuple]:
    """[(date, close)] oldest first for a year, from the platform's Yahoo history (newest-first rows)."""
    from api.marketdata import security
    h = security.history(sym, "1y", "1d")
    pts = [(r["date"][:10], _num(r.get("close"))) for r in reversed(h.get("rows") or [])]
    return [(d, c) for d, c in pts if c]


def price(sym: str) -> Dict[str, Any]:
    """A year of closes, returns against the home market's main index (SPY for US listings), the 52-week range."""
    series: List[tuple] = []
    bench_series: List[tuple] = []
    if is_us(sym):
        from api.providers import massive
        closes = massive.panel([sym, "SPY"], days=260, field="c")
        if closes is not None and not closes.empty and sym in closes.columns:
            s = closes[sym].dropna()
            series = [(ts.date().isoformat(), float(v)) for ts, v in s.items()]
            bench_series = [(ts.date().isoformat(), float(v)) for ts, v in closes["SPY"].reindex(s.index).ffill().items()]
            source, bench = "Massive daily prices", "SPY"
    if not series:
        from api.marketdata import security
        series = _yahoo_closes(sym)
        bench = "SPY" if is_us(sym) else security.home_benchmark(sym)
        try:
            bench_series = _yahoo_closes(bench)
        except Exception as e:                                   # noqa: BLE001 — returns without the comparison
            logger.debug("[tear] benchmark %s: %s", bench, e)
        source = "Yahoo daily prices"
    # align the benchmark on the stock's dates (markets close on different holidays)
    bmap = dict(bench_series)
    last_b, spy = None, []
    for d, _ in series:
        last_b = bmap.get(d, last_b)
        spy.append(last_b)
    if len(series) < 20:
        raise LookupError("Not enough price history.")
    c = [v for _, v in series]
    year = str(date.today().year)
    ytd_i = next((i for i, (d, _) in enumerate(series) if d >= f"{year}-01-01"), None)

    def rel(n):
        a = _ret(c, n)
        b = _ret(spy, n) if len(spy) == len(c) and all(x is not None for x in (spy[-1], spy[-1 - n] if len(spy) > n else None)) else None
        return {"stock": a, "vs_bench": (a - b) if a is not None and b is not None else None}
    out = {"last": c[-1], "as_of": series[-1][0], "high_52w": max(c), "low_52w": min(c), "benchmark": bench,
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
    """The company's SEC-filed figures where it files with the SEC; otherwise the world screener's (any market)."""
    from api.marketdata import fundamental_screen as fs
    t = fs.load_table() if is_us(sym) else None
    row = next((r for r in t["rows"] if r["symbol"] == sym), None) if t else None
    if row is None:
        return world_fundamentals(sym)
    pct = row.get("pct") or {}
    metrics = [{"key": k, "label": lbl, "unit": u, "better": b, "value": _num(row.get(k)), "sector_pct": pct.get(k)}
               for k, lbl, u, b in FUNDAMENTALS]
    prof = fs.profile(sym)
    return {"sector": row.get("sector"), "industry": row.get("industry"), "market_cap": row.get("market_cap"),
            "enterprise_value": row.get("enterprise_value"), "period_end": row.get("period_end"), "filed": row.get("filed"),
            "currency": row.get("currency"), "metrics": metrics,
            "factors": [{"key": f["key"], "label": f["label"], "score": f["score"], "verdict": f["evidence"]["verdict"]}
                        for f in prof.get("factors", [])], "peers": prof.get("peers")}


def world_fundamentals(sym: str) -> Dict[str, Any]:
    from api.marketdata import world_screen as ws
    try:
        row = ws.one(sym)
    except LookupError:
        raise LookupError(f"{sym} is neither an SEC filer in the fundamental table nor in the world universe "
                          "(the largest stocks in each covered market).")
    pct = row.get("pct_sector") or {}
    peers = sum(1 for r in ws.table()["rows"] if r["sector"] == row["sector"])
    labels = {f["key"]: f["label"] for f in ws.FACTORS}
    return {"sector": row.get("sector"), "industry": None, "market_cap": row.get("market_cap_usd"), "enterprise_value": None,
            "period_end": None, "filed": None, "currency": row.get("fin_currency"), "basis": "world",
            "metrics": [{"key": k, "label": lbl, "unit": u, "better": b, "value": _num(row.get(k)), "sector_pct": pct.get(k)}
                        for k, lbl, u, b in WORLD_FUNDAMENTALS],
            "factors": [{"key": k, "label": labels[k], "score": row.get(k), "verdict": "not tested"} for k in labels],
            "peers": peers, "as_of": row.get("date"),
            "_source": "Yahoo trailing figures in the platform's nightly snapshot (world screener, WSCR); percentiles within the global sector"}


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
    """US: the short-side screen (score, FINRA, IBKR). Elsewhere: the market regulator's published short positions."""
    if not is_us(sym):
        from api.marketdata import crowding as cr
        r = cr.one(sym)
        i = r["inputs"]
        if i.get("short_pct") is None:
            raise LookupError("No public short-position data for this market — regulators publish it for the US, UK, "
                              "Hong Kong, Japan and Australia.")
        fee = i.get("borrow_fee")
        src = cr.build()["short_sources"].get(i.get("short_market") or "") or {}
        # JPX and the FCA only publish positions above a threshold: zero means "below it", not "none"
        below = {"JP": 0.005, "UK": 0.002}.get(i.get("short_market") or "") if not i["short_pct"] else None
        return {"score": None, "rank": None, "of": None, "parts": {}, "short": {"pct_shares": i["short_pct"],
                "days_to_cover": i.get("days_to_cover"), "below_threshold": below},
                "borrow": {"fee": fee, "tier": None if fee is None else "general collateral" if fee < 0.5 else "warm" if fee < 5
                           else "hard to borrow"} if fee is not None else None,
                "short_interest_date": src.get("as_of"), "borrow_as_of": None,
                "_source": f"{src.get('source', 'Market regulator')}; IBKR stock-loan file"}
    from api.marketdata import short_screen as ss
    t = ss.table()
    row = next((r for r in t["rows"] if r["symbol"] == sym), None)
    if row is None:
        raise LookupError("No short-screen score (needs enough figures in at least three of the four parts).")
    rank = 1 + sum(1 for r in t["rows"] if r["score"] > row["score"])
    return {"score": row["score"], "rank": rank, "of": len(t["rows"]), "parts": row["parts"], "short": row["short"],
            "borrow": row["borrow"], "short_interest_date": t.get("short_interest_date"), "borrow_as_of": t.get("borrow_as_of")}


def ownership(sym: str) -> Dict[str, Any]:
    """Institutional and insider ownership (any market); for US listings also tracked 13F funds and Form 4 trades."""
    out: Dict[str, Any] = {"funds": [], "insiders": None, "institutions_pct": None, "insiders_pct": None}
    try:
        from api.marketdata import world_screen as ws
        w = ws.one(sym)
        out["institutions_pct"], out["insiders_pct"] = w.get("held_institutions"), w.get("held_insiders")
    except Exception:                                            # noqa: BLE001 — not in the world universe
        pass
    if not is_us(sym):
        if out["institutions_pct"] is None and out["insiders_pct"] is None:
            raise LookupError("No ownership figures for this listing.")
        out["_source"] = "Yahoo ownership figures in the platform's nightly snapshot"
        return out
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
    if not out["funds"] and out["insiders"] is None and out["institutions_pct"] is None:
        raise LookupError("No 13F, Form 4 or ownership data for this company.")
    return out


def world_events(sym: str) -> Dict[str, Any]:
    """Outside the US: the last 30 days of the company's exchange announcements (routine filings left out)."""
    from api.marketdata import world_announcements as wa
    src = wa.source_of(sym)
    if not src:
        raise LookupError("No free exchange announcement feed for this market yet (covered: Japan, Hong Kong, China, "
                          "Australia, UK, Nordics, Norway, Korea).")
    f = wa.feed(symbol=sym, days=30, notable=False, limit=200)
    rows = [r for r in f["rows"] if r["kind"] != "routine"]
    keep = ("day", "title", "kind", "kind_label", "direction", "sensitive", "url", "lang", "reaction")
    # a repeated headline (daily buyback notices, holdings forms) shows once, newest, with how many times it was filed
    out: List[Dict[str, Any]] = []
    first: Dict[tuple, Dict[str, Any]] = {}
    for r in rows:
        k = (r["kind"], r["title"].strip().lower())
        if k in first:
            first[k]["repeats"] += 1
            continue
        first[k] = {**{x: r[x] for x in keep}, "repeats": 1}
        out.append(first[k])
    return {"insiders": [], "activists": [], "red_flags": [], "earnings": [], "fund_adds": [], "revision": None,
            "announcements": out[:12], "announcements_total": len(rows),
            "routine_left_out": f["count"] - len(rows),
            "coverage": {"first": None, "last": None, "days_read": None, "business_days": None},
            "_source": f"{wa.SOURCES[src]['label']}; event types by keyword rules"}


def events(sym: str) -> Dict[str, Any]:
    if not is_us(sym):
        return world_events(sym)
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


def estimates(sym: str) -> Dict[str, Any]:
    """The recorded consensus: this and next fiscal year's EPS, its 30-day change and revisions, days on record."""
    from api.marketdata import consensus_snapshots as cs
    h = cs.history(sym)
    out = {"days": h["days"], "periods": {}}
    for p in ("0y", "+1y"):
        pts = h["estimates"].get(p) or []
        if not pts:
            continue
        last, first = pts[-1], pts[0]
        a, b = last.get("eps_avg"), last.get("eps_30d")
        ok = a is not None and b and abs(b) > 1e-9 and abs(b) >= 0.05 * abs(a) and abs(a / b - 1) <= 1 and \
            not (last.get("eps_7d") and abs(last["eps_7d"] / a - 1) > 0.25 if a else False)
        out["periods"][p] = {"end_date": last.get("end_date"), "currency": last.get("currency"), "eps": a, "eps_30d_ago": b,
                             "change_30d": (a / b - 1) if ok else None, "analysts": last.get("eps_n"),
                             "up_30d": last.get("up_30d"), "down_30d": last.get("down_30d"), "revenue": last.get("rev_avg"),
                             "recorded_since": first["date"], "eps_first_recorded": first.get("eps_avg")}
    if not out["periods"]:
        raise LookupError("No analyst estimates recorded for this stock.")
    return out


def positioning(sym: str) -> Dict[str, Any]:
    from api.marketdata import crowding as cr
    r = cr.one(sym)
    top = lambda parts, labels: [{"label": labels[k], "rank": v} for k, v in sorted(parts.items(), key=lambda kv: -(kv[1] or -1))
                                 if v is not None][:3]
    return {"long": r["long"], "short": r["short"], "label": r["label"], "rank_group": r["rank_group"],
            "long_top": top(r["long_parts"], r["long_parts_labels"]), "short_top": top(r["short_parts"], r["short_parts_labels"]),
            "inputs": r["inputs"]}


SECTIONS: Dict[str, Callable[[str], Dict[str, Any]]] = {
    "company": company, "price": price, "fundamentals": fundamentals, "estimates": estimates, "earnings": earnings,
    "analysts": analysts, "short_side": short_side, "positioning": positioning, "ownership": ownership, "events": events,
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
        r12 = (pr["returns"].get("12m") or {}).get("vs_bench")
        if r12 is not None and abs(r12) >= 0.25:
            add("neutral", f"{'Ahead of' if r12 > 0 else 'Behind'} {pr.get('benchmark') or 'the index'} by {abs(r12) * 100:.0f} "
                           "points over 12 months")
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
        if ss.get("score") is not None and ss["score"] >= 75:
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
        for r in (ev.get("announcements") or [])[:12]:
            rx = (r.get("reaction") or {}).get("excess_return")
            if rx is not None and abs(rx) >= 0.05 and (r.get("reaction") or {}).get("window_complete"):
                add("positive" if rx > 0 else "negative",
                    f"{r['kind_label']} announcement ({r['day']}): {rx * 100:+.0f}% vs the home index")
            elif r["kind"] in ("risk", "guidance") and rx is None:
                add("neutral", f"{r['kind_label']} announcement ({r['day']})")
    es = (s.get("estimates") or {}).get("data")
    if es:
        fy = es["periods"].get("0y") or {}
        ch = fy.get("change_30d")
        if ch is not None and abs(ch) >= 0.05:
            add("positive" if ch > 0 else "negative", f"This year's consensus EPS {'raised' if ch > 0 else 'cut'} {abs(ch) * 100:.0f}% in 30 days")
    po = (s.get("positioning") or {}).get("data")
    if po and po.get("label"):
        short_txt = "—" if po["short"] is None else f"{po['short']:.0f}"
        long_txt = "—" if po["long"] is None else f"{po['long']:.0f}"
        add("negative" if po["label"] == "Crowded short" else "neutral",
            f"{po['label']} within its market (long score {long_txt}, short score {short_txt})")
    ea = (s.get("earnings") or {}).get("data")
    if ea and ea.get("beat_rate") is not None and (ea.get("sample") or 0) >= 4:
        if ea["beat_rate"] >= 0.9 or ea["beat_rate"] <= 0.4:
            add("neutral", f"Beat consensus EPS in {ea['beat_rate'] * 100:.0f}% of the last {ea['sample']} quarters")
    return out


def build(symbol: str) -> Dict[str, Any]:
    """The tearsheet: every section fetched in parallel, each with its own result or reason."""
    from api.marketdata.core import _cached
    sym = normalize(symbol)
    if not _SYMBOL.match(sym):
        raise ValueError("Use a stock's ticker with its exchange suffix where it has one (AAPL, BRK-B, 7203.T, SAP.DE, 0700.HK).")

    def fetch():
        sections: Dict[str, Dict[str, Any]] = {}
        ex = ThreadPoolExecutor(len(SECTIONS), thread_name_prefix="tearsheet")
        futs = {k: ex.submit(fn, sym) for k, fn in SECTIONS.items()}
        deadline = time.monotonic() + SECTION_TIMEOUT                # one shared budget, not one per section
        for k, fut in futs.items():
            try:
                data = fut.result(timeout=max(0.0, deadline - time.monotonic()))
                sections[k] = {"ok": True, "data": data, "source": data.pop("_source", None) or SOURCES[k]}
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
