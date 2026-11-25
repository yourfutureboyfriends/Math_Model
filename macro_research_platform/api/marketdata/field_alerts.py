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


def describe() -> Dict[str, Any]:
    """The fields alerts can watch, FRED series and news keywords — for the UI."""
    return {"fields": {k: {"label": v[0], "type": v[1]} for k, v in FIELDS.items()},
            "fred": "fred:SERIES_ID — any FRED series (latest observation)",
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
    return FIELDS[field][0] if field in FIELDS else (f"FRED {field[5:]}" if field.startswith("fred:") else field)


def value(field: str) -> Optional[Any]:
    """Current value of a field, or None when it can't be read now."""
    try:
        if field in FIELDS:
            return FIELDS[field][2]()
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
