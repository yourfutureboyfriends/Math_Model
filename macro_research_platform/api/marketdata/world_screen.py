"""
World fundamental screener (WSCR): the largest stocks in 49 markets screened on fundamentals, valuation, growth,
momentum and analyst views, with percentiles within each global sector and within each market, and the same five factor
scores as the US screener (value, quality, growth, momentum, low volatility).

Every figure comes from the platform's nightly consensus snapshot (api/marketdata/consensus_snapshots.py): Yahoo's
trailing fundamentals and multiples, ownership and price statistics, ratings and targets — one request per stock, no
extra calls here. Yahoo's own ratios (P/E, EV/EBITDA, margins, returns) are used as given; ratios this module computes
across a currency boundary (free-cash-flow yield: reporting currency vs quote currency) are converted to USD first.

For US-listed companies the SEC-based screener (FSCR) is the more exact source (as-filed figures, sector percentiles over
4,800 filers); this one trades that precision for coverage of every major market.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

SOURCE = ("Platform consensus snapshot: Yahoo Finance trailing fundamentals, multiples, ownership, price statistics, "
          "ratings and targets for the largest stocks in 49 markets")
FINANCIAL_SECTORS = ("Financials", "Real Estate")

METRICS: List[Dict[str, Any]] = [
    {"key": "market_cap_usd", "label": "Market cap (USD)", "group": "Size", "unit": "usd", "better": None,
     "desc": "Market value converted to US dollars at the latest rate."},
    {"key": "trailing_pe", "label": "P/E", "group": "Valuation", "unit": "x", "better": "low", "desc": "Price ÷ trailing EPS (blank for losses)."},
    {"key": "forward_pe", "label": "Forward P/E", "group": "Valuation", "unit": "x", "better": "low", "desc": "Price ÷ consensus EPS for the next fiscal year."},
    {"key": "earnings_yield", "label": "Earnings yield", "group": "Valuation", "unit": "pct", "better": "high", "desc": "1 ÷ trailing P/E."},
    {"key": "fcf_yield", "label": "FCF yield", "group": "Valuation", "unit": "pct", "better": "high",
     "desc": "Trailing free cash flow ÷ market value, both in USD (they can be in different currencies)."},
    {"key": "ev_to_ebitda", "label": "EV / EBITDA", "group": "Valuation", "unit": "x", "better": "low", "desc": "Enterprise value ÷ trailing EBITDA (blank for most banks)."},
    {"key": "ev_to_revenue", "label": "EV / sales", "group": "Valuation", "unit": "x", "better": "low", "desc": "Enterprise value ÷ trailing revenue."},
    {"key": "price_to_book", "label": "P/B", "group": "Valuation", "unit": "x", "better": "low", "desc": "Price ÷ book value per share."},
    {"key": "dividend_yield", "label": "Dividend yield", "group": "Valuation", "unit": "pct", "better": "high", "desc": "Trailing dividends ÷ price."},
    {"key": "payout_ratio", "label": "Payout ratio", "group": "Valuation", "unit": "pct", "better": None, "desc": "Dividends ÷ earnings."},
    {"key": "roe", "label": "ROE", "group": "Quality", "unit": "pct", "better": "high", "desc": "Trailing net income ÷ equity."},
    {"key": "roa", "label": "ROA", "group": "Quality", "unit": "pct", "better": "high", "desc": "Trailing net income ÷ assets."},
    {"key": "gross_margin", "label": "Gross margin", "group": "Quality", "unit": "pct", "better": "high", "desc": "Gross profit ÷ revenue."},
    {"key": "operating_margin", "label": "Operating margin", "group": "Quality", "unit": "pct", "better": "high", "desc": "Operating income ÷ revenue."},
    {"key": "profit_margin", "label": "Net margin", "group": "Quality", "unit": "pct", "better": "high", "desc": "Net income ÷ revenue."},
    {"key": "debt_to_equity", "label": "Debt / equity", "group": "Quality", "unit": "pct", "better": "low", "desc": "Total debt ÷ equity, as a percentage."},
    {"key": "current_ratio", "label": "Current ratio", "group": "Quality", "unit": "x", "better": "high", "desc": "Current assets ÷ current liabilities."},
    {"key": "revenue_growth", "label": "Revenue growth", "group": "Growth", "unit": "pct", "better": "high", "desc": "Latest quarter's revenue vs a year earlier."},
    {"key": "earnings_growth", "label": "Earnings growth", "group": "Growth", "unit": "pct", "better": "high", "desc": "Latest quarter's earnings vs a year earlier."},
    {"key": "eps_growth_fwd", "label": "Expected EPS growth", "group": "Growth", "unit": "pct", "better": "high",
     "desc": "Consensus next-year EPS ÷ trailing EPS − 1 (blank when trailing EPS ≤ 0)."},
    {"key": "change_52w", "label": "12-month return", "group": "Momentum", "unit": "pct", "better": "high", "desc": "Price change over 52 weeks (local currency)."},
    {"key": "stretch_200d", "label": "vs 200-day average", "group": "Momentum", "unit": "pct", "better": None, "desc": "Price ÷ 200-day average − 1."},
    {"key": "off_52w_high", "label": "From 52-week high", "group": "Momentum", "unit": "pct", "better": "high", "desc": "Price ÷ 52-week high − 1."},
    {"key": "beta", "label": "Beta", "group": "Risk", "unit": "num", "better": None, "desc": "Sensitivity to the local market."},
    {"key": "held_institutions", "label": "Institutional ownership", "group": "Ownership", "unit": "pct", "better": None, "desc": "Share held by institutions."},
    {"key": "held_insiders", "label": "Insider ownership", "group": "Ownership", "unit": "pct", "better": None, "desc": "Share held by insiders."},
    {"key": "buy_share", "label": "Analysts on buy", "group": "Analysts", "unit": "pct", "better": None, "desc": "Strong buy + buy ÷ all ratings."},
    {"key": "target_upside", "label": "Target upside", "group": "Analysts", "unit": "pct", "better": None, "desc": "Average price target ÷ price − 1."},
    {"key": "analysts", "label": "Analysts", "group": "Analysts", "unit": "num", "better": None, "desc": "Analysts giving an opinion."},
]
FACTORS = [
    {"key": "factor_value", "label": "Value", "need": 2, "parts": [("earnings_yield", 1), ("fcf_yield", 1), ("ev_to_ebitda", -1), ("price_to_book", -1)]},
    {"key": "factor_quality", "label": "Quality", "need": 2, "parts": [("roe", 1), ("roa", 1), ("operating_margin", 1), ("debt_to_equity", -1)]},
    {"key": "factor_growth", "label": "Growth", "need": 1, "parts": [("revenue_growth", 1), ("earnings_growth", 1), ("eps_growth_fwd", 1)]},
    {"key": "factor_momentum", "label": "Momentum", "need": 1, "parts": [("change_52w", 1), ("off_52w_high", 1)]},
    {"key": "factor_low_vol", "label": "Low volatility", "need": 1, "parts": [("beta", -1)]},
]
PRESETS = [
    {"id": "quality", "name": "Global quality compounders", "desc": "High returns and margins for the sector, modest debt, still growing.",
     "spec": {"filters": [{"metric": "roe", "pct_min": 80}, {"metric": "operating_margin", "pct_min": 70},
                          {"metric": "debt_to_equity", "pct_max": 60}, {"metric": "revenue_growth", "min": 0}], "sort": "factor_quality"}},
    {"id": "cheap_growing", "name": "Cheap and growing", "desc": "Cheapest fifth of the sector on earnings, revenue still up 5%+.",
     "spec": {"filters": [{"metric": "earnings_yield", "pct_min": 80}, {"metric": "revenue_growth", "min": 0.05}], "sort": "earnings_yield"}},
    {"id": "income", "name": "Covered dividends", "desc": "Yield of 4%+ with a payout under 70% of earnings.",
     "spec": {"filters": [{"metric": "dividend_yield", "min": 0.04}, {"metric": "payout_ratio", "max": 0.7}], "sort": "dividend_yield"}},
    {"id": "favourites", "name": "Analyst favourites below target", "desc": "80%+ of analysts on buy and 20%+ to the average target.",
     "spec": {"filters": [{"metric": "buy_share", "min": 0.8}, {"metric": "target_upside", "min": 0.2}, {"metric": "analysts", "min": 5}],
              "sort": "target_upside"}},
    {"id": "momentum", "name": "Momentum leaders by market", "desc": "Top tenth of their own market on 12-month return.",
     "spec": {"filters": [{"metric": "change_52w", "pct_min": 90, "basis": "market"}], "sort": "change_52w"}},
]
_BY_KEY = {m["key"]: m for m in METRICS}


def _fx() -> Dict[str, float]:
    from api import global_universe
    try:
        return json.loads(Path(global_universe.FILE).read_text()).get("fx") or {}
    except Exception:                                            # noqa: BLE001
        return {}


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def derive(r: Dict[str, Any], fx: Dict[str, float]) -> Dict[str, Any]:
    """The screener's metrics for one stock from its snapshot fields."""
    from api.global_universe import usd
    pe = _num(r.get("trailing_pe"))
    mcap_usd = usd(_num(r.get("market_cap")), r.get("currency"), fx, already_major=True)
    fcf_usd = usd(_num(r.get("free_cashflow")), r.get("fin_currency"), fx, already_major=True)
    price, avg200, high = _num(r.get("price")), _num(r.get("avg_200d")), _num(r.get("high_52w"))
    teps, feps = _num(r.get("trailing_eps")), _num(r.get("forward_eps"))
    total = sum((r.get(k) or 0) for k in ("strong_buy", "buy", "hold", "sell", "strong_sell"))
    out = {k: _num(r.get(k)) for k in ("trailing_pe", "forward_pe", "ev_to_ebitda", "ev_to_revenue", "price_to_book",
                                          "dividend_yield", "payout_ratio", "roe", "roa", "gross_margin", "operating_margin",
                                          "profit_margin", "debt_to_equity", "current_ratio", "revenue_growth", "earnings_growth",
                                          "change_52w", "beta", "held_institutions", "held_insiders")}
    for k in ("trailing_pe", "forward_pe", "ev_to_ebitda", "ev_to_revenue", "price_to_book"):
        if out[k] is not None and out[k] <= 0:                    # a negative multiple ranks as cheap: blank it
            out[k] = None
    out.update(market_cap_usd=mcap_usd,
               earnings_yield=1 / pe if pe and pe > 0 else None,
               fcf_yield=fcf_usd / mcap_usd if fcf_usd is not None and mcap_usd else None,
               eps_growth_fwd=(feps / teps - 1) if feps is not None and teps and teps > 0 else None,
               stretch_200d=(price / avg200 - 1) if price and avg200 else None,
               off_52w_high=(price / high - 1) if price and high else None,
               buy_share=((r.get("strong_buy") or 0) + (r.get("buy") or 0)) / total if total >= 3 else None,
               target_upside=(r["target_mean"] / r["target_price"] - 1) if r.get("target_mean") and r.get("target_price") else None,
               analysts=_num(r.get("n_opinions")))
    return out


def _ranks(rows: List[Dict[str, Any]], key: str, group: str) -> None:
    """Percentile rank (0–100, ties averaged) of `key` within each `group`, written to row[f'pct_{group}'][key]."""
    from api.marketdata.crowding import pct_ranks
    vals = {i: r[key] for i, r in enumerate(rows)}
    grp = {i: r.get(group) or "?" for i, r in enumerate(rows)}
    for i, v in pct_ranks(vals, grp).items():
        if v is not None:
            rows[i].setdefault(f"pct_{group}", {})[key] = v


def add_factor_scores(rows: List[Dict[str, Any]]) -> None:
    for r in rows:
        pct = r.get("pct_sector") or {}
        for f in FACTORS:
            vals = [(pct[m] if d > 0 else 100 - pct[m]) for m, d in f["parts"] if pct.get(m) is not None]
            r[f["key"]] = round(sum(vals) / len(vals), 1) if len(vals) >= f["need"] else None
    for f in FACTORS:                                            # the scores themselves, ranked, for filters
        _ranks(rows, f["key"], "sector")


def snapshot_rows(db=None) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    from api.marketdata import consensus_snapshots as cs
    c = cs._conn(db)
    try:
        day = c.execute("SELECT MAX(date) FROM fundamentals").fetchone()[0]
        if not day:
            return None, []
        rows = [dict(r) for r in c.execute(
            "SELECT s.symbol, s.name, s.country, s.region, s.market_class, s.sector, st.currency, st.price, st.market_cap, "
            "st.change_52w, st.avg_200d, st.high_52w, st.beta, st.held_institutions, st.held_insiders, f.*, "
            "t.target_mean, t.price AS target_price, t.n_opinions, t.strong_buy, t.buy, t.hold, t.sell, t.strong_sell "
            "FROM fundamentals f JOIN stocks s ON s.symbol = f.symbol "
            "LEFT JOIN stats st ON st.symbol = f.symbol AND st.date = f.date "
            "LEFT JOIN targets t ON t.symbol = f.symbol AND t.date = f.date WHERE f.date = ?", (day,))]
        return day, rows
    finally:
        c.close()


def build_rows(raw: List[Dict[str, Any]], fx: Dict[str, float]) -> List[Dict[str, Any]]:
    rows = []
    for r in raw:
        m = derive(r, fx)
        rows.append({"symbol": r["symbol"], "name": r.get("name"), "country": r.get("country"), "region": r.get("region"),
                     "market_class": r.get("market_class"), "sector": r.get("sector") or "Other", "currency": r.get("currency"),
                     "fin_currency": r.get("fin_currency"), **m})
    for m in METRICS:
        _ranks(rows, m["key"], "sector")
        _ranks(rows, m["key"], "country")
    add_factor_scores(rows)
    for r in rows:
        r.setdefault("pct_sector", {})
        r.setdefault("pct_country", {})
    return rows


def table() -> Dict[str, Any]:
    from api.marketdata.core import _cached
    from api.marketdata import consensus_snapshots as cs
    day = None
    try:
        c = cs._conn()
        day = c.execute("SELECT MAX(date) FROM fundamentals").fetchone()[0]
        c.close()
    except Exception:                                            # noqa: BLE001
        pass
    if not day:
        raise LookupError("No fundamentals recorded yet — the nightly consensus snapshot records them (CONS).")

    def fetch():
        d, raw = snapshot_rows()
        rows = build_rows(raw, _fx())
        return {"date": d, "rows": rows}
    stamp = int(cs.DB.stat().st_mtime) if cs.DB.exists() else 0      # any new snapshot write (or sector fill) rebuilds
    return _cached(f"wscreen:table:{day}:{stamp}", 6 * 3600, fetch)


def _validate(spec: Dict[str, Any]) -> Dict[str, Any]:
    keys = set(_BY_KEY) | {f["key"] for f in FACTORS}
    for f in spec.get("filters") or []:
        if f.get("metric") not in keys:
            raise ValueError(f"Unknown metric: {f.get('metric')}")
        if f.get("basis", "sector") not in ("sector", "market"):
            raise ValueError("basis must be sector or market")
        if all(f.get(k) is None for k in ("min", "max", "pct_min", "pct_max")):
            raise ValueError(f"Filter on {f['metric']} needs a min, max or percentile bound.")
    if spec.get("sort") and spec["sort"] not in keys:
        raise ValueError(f"Unknown sort metric: {spec['sort']}")
    return spec


def passes(r: Dict[str, Any], f: Dict[str, Any]) -> bool:
    v = r.get(f["metric"])
    pct = (r.get("pct_country") if f.get("basis") == "market" else r.get("pct_sector") or {}) or {}
    p = pct.get(f["metric"])
    for k, test in (("min", lambda: v is not None and v >= f["min"]), ("max", lambda: v is not None and v <= f["max"]),
                    ("pct_min", lambda: p is not None and p >= f["pct_min"]), ("pct_max", lambda: p is not None and p <= f["pct_max"])):
        if f.get(k) is not None and not test():
            return False
    return True


def run_spec(spec: Dict[str, Any], limit: int = 100, offset: int = 0) -> Dict[str, Any]:
    spec = _validate(spec or {})
    t = table()
    rows = [r for r in t["rows"]
            if (not spec.get("regions") or r["region"] in spec["regions"])
            and (not spec.get("countries") or r["country"] in spec["countries"])
            and (not spec.get("sectors") or r["sector"] in spec["sectors"])
            and not (spec.get("exclude_financials") and r["sector"] in FINANCIAL_SECTORS)
            and all(passes(r, f) for f in spec.get("filters") or [])]
    sort = spec.get("sort") or "market_cap_usd"
    desc = spec.get("desc", True)
    rows.sort(key=lambda r: (r.get(sort) is None, -(r.get(sort) or 0) if desc else (r.get(sort) or 0)))
    by_country: Dict[str, int] = {}
    for r in rows:
        by_country[r["country"]] = by_country.get(r["country"], 0) + 1
    return {"date": t["date"], "matched": len(rows), "total": len(t["rows"]), "rows": rows[offset:offset + limit],
            "countries": sorted(by_country.items(), key=lambda kv: -kv[1]), "source": SOURCE}


def meta() -> Dict[str, Any]:
    try:
        t = table()
        rows, day = t["rows"], t["date"]
    except LookupError as e:
        return {"available": False, "reason": str(e), "metrics": METRICS, "factors": FACTORS, "presets": PRESETS, "source": SOURCE}
    regions: Dict[str, Dict[str, int]] = {}
    for r in rows:
        regions.setdefault(r["region"] or "Other", {}).setdefault(r["country"], 0)
        regions[r["region"] or "Other"][r["country"]] += 1
    coverage = {m["key"]: sum(1 for r in rows if r.get(m["key"]) is not None) for m in METRICS}
    return {"available": True, "date": day, "stocks": len(rows), "metrics": METRICS,
            "factors": [{"key": f["key"], "label": f["label"], "parts": [p for p, _ in f["parts"]]} for f in FACTORS],
            "presets": PRESETS, "sectors": sorted({r["sector"] for r in rows}),
            "regions": {k: sorted(v.items(), key=lambda kv: -kv[1]) for k, v in regions.items()}, "coverage": coverage,
            "source": SOURCE,
            "method": ("Percentiles rank each metric within its global sector (or within its market, where a filter asks), 0 = lowest. "
                       "Factor scores average the sector percentiles of their parts, flipped where lower is better.")}


def one(symbol: str) -> Dict[str, Any]:
    sym = symbol.strip().upper()
    t = table()
    r = next((x for x in t["rows"] if x["symbol"] == sym), None)
    if r is None:
        raise LookupError(f"{sym} isn't in the world screener (the largest stocks in each covered market).")
    return {**r, "date": t["date"], "source": SOURCE}
