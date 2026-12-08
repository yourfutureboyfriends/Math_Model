"""
Alert fields beyond prices: model outputs (composite, regime, recession probability, the four signals), market
gauges (VIX, 10Y), survey and options sentiment, nowcasts, valuation, any FRED series (``fred:SERIES_ID``) and news
headlines (``news:keyword``). Values come from caches the platform already keeps — checking alerts never forces a
dashboard rebuild.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)


def _dash():
    from api.handlers.dashboard_handler import served_cache
    hit = served_cache().get("live")
    return hit[1] if hit else None


def _d(fn: Callable[[Any], Any]) -> Callable[[], Any]:
    def get():
        d = _dash()
        if d is None:
            raise LookupError("dashboard not built yet")
        return fn(d)
    return get


def _free(fn_name: str, path: Tuple[str, ...]) -> Callable[[], Any]:
    def get():
        from api.marketdata import freedata
        v: Any = getattr(freedata, fn_name)()
        for k in path:
            v = v[k]
        return v
    return get


FIELDS: Dict[str, Tuple[str, str, Callable[[], Any]]] = {
    # id: (label, "number" | "text", getter)
    "macro.composite": ("Composite signal (0–1)", "number", _d(lambda d: d.ensemble.score)),
    "macro.regime": ("Macro regime", "text", _d(lambda d: d.regime.current)),
    "macro.conviction": ("Conviction", "text", _d(lambda d: d.ensemble.conviction)),
    "macro.recession": ("Recession probability (0–1)", "number", _d(lambda d: d.recession.probability)),
    "macro.growth": ("Growth signal (0–100)", "number", _d(lambda d: d.scores.growth)),
    "macro.inflation": ("Inflation signal (0–100)", "number", _d(lambda d: d.scores.inflation)),
    "macro.liquidity": ("Liquidity signal (0–100)", "number", _d(lambda d: d.scores.liquidity)),
    "macro.risk": ("Risk appetite (0–100)", "number", _d(lambda d: d.scores.risk)),
    "market.vix": ("VIX", "number", _d(lambda d: d.keyMetrics.vix)),
    "market.ten_year": ("US 10Y yield (%)", "number", _d(lambda d: d.keyMetrics.tenYearYield)),
    "sentiment.aaii_spread": ("AAII bull − bear (pts)", "number", _free("aaii_sentiment", ("latest", "spread"))),
    "sentiment.put_call_equity": ("CBOE equity put/call", "number", _free("cboe_put_call", ("latest", "equity"))),
    "nowcast.nyfed": ("NY Fed Staff Nowcast (% SAAR)", "number", _free("nyfed_nowcast", ("nowcast",))),
    "valuation.cape": ("Shiller CAPE", "number", _free("shiller_cape", ("latest",))),
}
FRED_RE = re.compile(r"^fred:[A-Z0-9_]{2,30}$")
# KPI tripwires: a company's figure, e.g. fund:AAPL:gross_margin, fund:7203.T:operating_margin, fund:SAP.DE:eps_fy.
# Each (stock, metric) reads from one of three places, in this order:
#   sec    the SEC-based fundamental table (US filers; rebuilt each weekday morning from new 10-Q / 10-K filings)
#   world  the world screener (the largest stocks in 49 markets; Yahoo figures recorded in the nightly snapshot)
#   cons   the nightly consensus snapshot (this and next fiscal year's consensus EPS, every market)
FUND_RE = re.compile(r"^fund:([A-Z0-9]{1,12}(?:-[A-Z0-9]{1,3})?(?:\.[A-Z]{1,4})?):([a-z0-9_]{2,40})$")
FUND_FILED = "filed"                      # fund:SYM:filed — a tripwire on "a new periodic filing was processed" (SEC)
CONS_METRICS = {
    "eps_fy": ("0y", "Consensus EPS, this fiscal year"),
    "eps_next_fy": ("+1y", "Consensus EPS, next fiscal year"),
}


def sec_metrics() -> Dict[str, Dict[str, Any]]:
    from api.marketdata import fundamental_screen as fs
    out = {m["key"]: {k: m.get(k) for k in ("label", "unit", "group", "better", "desc")} for m in fs.METRICS}
    out[FUND_FILED] = {"label": "New periodic filing", "unit": "text", "group": "Filings", "better": None,
                       "desc": "The date of the latest 10-Q / 10-K / 20-F / 40-F in the table — changes when a new one lands."}
    return out


def world_metrics() -> Dict[str, Dict[str, Any]]:
    from api.marketdata import world_screen as ws
    return {m["key"]: {k: m.get(k) for k in ("label", "unit", "group", "better", "desc")} for m in ws.METRICS}


def cons_metrics() -> Dict[str, Dict[str, Any]]:
    return {k: {"label": lbl, "unit": "num", "group": "Estimates", "better": "high",
                "desc": f"The analyst consensus for {'this' if p == '0y' else 'next'} fiscal year's EPS in the company's reporting "
                        "currency, recorded nightly. When the fiscal year rolls over it moves to the next year's figure."}
            for k, (p, lbl) in CONS_METRICS.items()}


def fund_metrics() -> Dict[str, Dict[str, Any]]:
    """Every metric a tripwire can name (any source) — for labels when the source doesn't matter."""
    return {**world_metrics(), **sec_metrics(), **cons_metrics()}


def _fund_row(sym: str) -> Optional[Dict[str, Any]]:
    from api.marketdata import fundamental_screen as fs
    t = fs.load_table() or {}
    return next((r for r in t.get("rows", []) if r["symbol"] == sym), None)


def _world_row(sym: str) -> Optional[Dict[str, Any]]:
    try:
        from api.marketdata import world_screen as ws
        return ws.one(sym)
    except Exception:                                            # noqa: BLE001 — not in the universe / no snapshot yet
        return None


def _cons_point(sym: str, period: str) -> Optional[Dict[str, Any]]:
    try:
        from api.marketdata import consensus_snapshots as cs
        pts = cs.history(sym)["estimates"].get(period) or []
        return pts[-1] if pts else None
    except Exception:                                            # noqa: BLE001
        return None


def fund_source(sym: str, metric: str) -> Optional[str]:
    """'sec', 'world' or 'cons' — where this stock's metric is read — or None if nowhere has it."""
    if metric in sec_metrics() and _fund_row(sym) is not None:
        return "sec"
    if metric in world_metrics() and _world_row(sym) is not None:
        return "world"
    if metric in CONS_METRICS and _cons_point(sym, CONS_METRICS[metric][0]) is not None:
        return "cons"
    return None


def fund_value(sym: str, metric: str) -> Optional[Any]:
    src = fund_source(sym, metric)
    if src == "sec":
        return (_fund_row(sym) or {}).get(metric)
    if src == "world":
        return (_world_row(sym) or {}).get(metric)
    if src == "cons":
        return (_cons_point(sym, CONS_METRICS[metric][0]) or {}).get("eps_avg")
    return None


def _unit(field: str) -> Optional[str]:
    m = FUND_RE.match(field or "")
    if not m:
        return None
    src = fund_source(m.group(1), m.group(2))
    cat = {"sec": sec_metrics, "world": world_metrics, "cons": cons_metrics}.get(src or "", fund_metrics)()
    return (cat.get(m.group(2)) or {}).get("unit")


def format_value(field: str, v: Any) -> str:
    """A value as people read it: 0.441 → '44.1%' for percentage figures, 3.2 → '3.2×' for multiples."""
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return str(v)
    unit = _unit(field)
    if unit == "pct":
        return f"{v * 100:.1f}%"
    if unit == "x":
        return f"{v:.1f}×"
    if unit == "usd":
        a = abs(v)
        return f"${v / 1e9:.1f}B" if a >= 1e9 else f"${v / 1e6:.0f}M" if a >= 1e6 else f"${v:,.0f}"
    return f"{v:,.4g}" if abs(v) < 1e6 else f"{v:,.0f}"


def context(field: str) -> str:
    """Where a tripwire's current value comes from, for the alert text ('' for other fields)."""
    m = FUND_RE.match(field or "")
    if not m:
        return ""
    sym, metric = m.group(1), m.group(2)
    src = fund_source(sym, metric)
    if src == "sec":
        row = _fund_row(sym) or {}
        return f" — figures to {row.get('period_end') or '?'}, filed {row.get('filed') or '?'}"
    if src == "world":
        return f" — Yahoo figures recorded {(_world_row(sym) or {}).get('date') or '?'}"
    if src == "cons":
        pt = _cons_point(sym, CONS_METRICS[metric][0]) or {}
        return f" — consensus of {pt.get('eps_n') or '?'} analysts for the year to {pt.get('end_date') or '?'}, recorded {pt.get('date') or '?'}"
    return ""


def describe() -> Dict[str, Any]:
    """The fields alerts can watch, FRED series and news keywords — for the UI."""
    return {"fields": {k: {"label": v[0], "type": v[1]} for k, v in FIELDS.items()},
            "fred": "fred:SERIES_ID — any FRED series (latest observation)",
            "fund": "fund:SYMBOL:metric — a company's figure in any covered market, e.g. fund:AAPL:gross_margin, "
                    "fund:7203.T:operating_margin, fund:SAP.DE:eps_fy",
            "news": "a keyword or phrase — fires on a new headline containing it"}


BASKET_RE = re.compile(r"^basket:([A-Za-z0-9_-]{1,40}):(\d{1,9}):(day|1m|dd)$")
BASKET_METRICS = {"day": "day change %", "1m": "1-month return %", "dd": "drawdown from 1-year high %"}


def _basket(field: str):
    """(fund, basket id, metric) of a basket field, or None."""
    m = BASKET_RE.match(field or "")
    return (m.group(1), int(m.group(2)), m.group(3)) if m else None


def _in_fund(fund: str, fn):
    from api import funds
    tok = funds.CURRENT.set(fund)
    try:
        return fn()
    finally:
        funds.CURRENT.reset(tok)


def valid_field(field: str) -> bool:
    """Whether an alert field is known, a fred:SERIES reference, or a basket of the fund this request works in (a
    basket alert can only be set from inside its own fund, and the basket must exist)."""
    if field in FIELDS or FRED_RE.match(field):
        return True
    m = FUND_RE.match(field or "")
    if m:
        return fund_source(m.group(1), m.group(2)) is not None
    b = _basket(field)
    if not b:
        return False
    from api import baskets, funds
    if b[0] != funds.current():
        return False
    try:
        baskets.get(b[1])
        return True
    except LookupError:
        return False


def field_type(field: str) -> str:
    """A field's value type (number by default)."""
    m = FUND_RE.match(field or "")
    if m:
        return "text" if m.group(2) == FUND_FILED else "number"
    return FIELDS[field][1] if field in FIELDS else "number"


def field_label(field: str) -> str:
    """A field's display label."""
    b = _basket(field)
    if b:
        from api import baskets
        try:
            name = _in_fund(b[0], lambda: baskets.get(b[1])["name"])
        except Exception:                                                      # noqa: BLE001
            name = f"#{b[1]}"
        return f"Basket {name} {BASKET_METRICS[b[2]]}"
    m = FUND_RE.match(field or "")
    if m:
        src = fund_source(m.group(1), m.group(2))
        cat = {"sec": sec_metrics, "world": world_metrics, "cons": cons_metrics}.get(src or "", fund_metrics)()
        lbl = (cat.get(m.group(2)) or {}).get("label", m.group(2))
        if len(lbl) > 1 and lbl[1].islower():                # "Gross margin" → "gross margin"; keep "ROIC", "P/E", "EBITDA"
            lbl = lbl[0].lower() + lbl[1:]
        return f"{m.group(1)} {lbl}"
    return FIELDS[field][0] if field in FIELDS else (f"FRED {field[5:]}" if field.startswith("fred:") else field)


def value(field: str) -> Optional[Any]:
    """Current value of a field, or None when it can't be read now."""
    try:
        if field in FIELDS:
            return FIELDS[field][2]()
        m = FUND_RE.match(field or "")
        if m:
            return fund_value(m.group(1), m.group(2))
        b = _basket(field)
        if b:                                       # read inside the basket's own fund; a deleted basket reads as None
            from api import baskets
            from api.marketdata.basket_index import latest_metrics
            v = _in_fund(b[0], lambda: latest_metrics(baskets.get(b[1])["definition"])[b[2]])
            return round(v, 4) if v is not None else None
        if FRED_RE.match(field):
            from api.handlers.macro_inputs import _fetch_fred_history_sync
            s = _fetch_fred_history_sync(field[5:], 400)
            return s.latest if s else None
    except Exception as e:
        logger.debug("[field-alerts] %s: %s", field, e)
    return None


def news_hits(keyword: str, since_iso: str) -> list:
    """Headlines containing `keyword` published after `since_iso`."""
    from api.marketdata.monitors import news_hub
    items = news_hub(q=keyword, limit=20).get("items") or []
    return [i for i in items if (i.get("time") or "") > since_iso]
