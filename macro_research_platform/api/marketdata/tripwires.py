"""
KPI tripwires (on stock pages): alerts on a company's own reported figures — "tell me if gross margin falls below
44%", "if net debt rises above 3× EBITDA", "when the next 10-Q lands". They are ordinary field alerts on
fund:SYMBOL:metric (api/marketdata/field_alerts.py), checked with every other alert; the value moves when the
fundamental screener's nightly rebuild takes in a new filing. This module serves one stock's panel: the figures
with their current values, suggested tripwires from those values, and the user's tripwires on the stock.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# (metric, condition builder) — suggestions only where the current value makes the condition meaningful and not met
def _suggest(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    def v(k):
        x = row.get(k)
        return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None
    out: List[Dict[str, Any]] = []

    def add(metric, kind, value, text):
        out.append({"metric": metric, "kind": kind, "value": round(float(value), 6), "text": text})
    for m, name in (("gross_margin", "Gross margin"), ("operating_margin", "Operating margin")):
        if v(m) is not None and v(m) > 0.03:
            add(m, "field_below", v(m) - 0.02, f"{name} falls 2 points below today's {v(m) * 100:.1f}%")
    if v("revenue_growth") is not None:
        if v("revenue_growth") > 0:
            add("revenue_growth", "field_below", 0, "Revenue starts shrinking year on year")
        else:
            add("revenue_growth", "field_above", 0, "Revenue returns to growth")
    if v("fcf_margin") is not None and v("fcf_margin") > 0:
        add("fcf_margin", "field_below", 0, "Free cash flow turns negative")
    nd = v("net_debt_to_ebitda")
    if nd is not None and nd < 3:
        add("net_debt_to_ebitda", "field_above", 3, "Net debt rises above 3× EBITDA")
    if v("interest_coverage") is not None and v("interest_coverage") > 3:
        add("interest_coverage", "field_below", 3, "Interest cover falls below 3×")
    if v("share_change_1y") is not None and v("share_change_1y") < 0.05:
        add("share_change_1y", "field_above", 0.05, "Share count grows more than 5% in a year")
    if v("piotroski") is not None and v("piotroski") >= 4:
        add("piotroski", "field_below", 4, "Piotroski score drops below 4")
    if row.get("filed"):
        add("filed", "field_changes", 0, "The next 10-Q / 10-K is processed")
    return out


def _suggest_world(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Suggestions from world-screener figures (any market)."""
    def v(k):
        x = row.get(k)
        return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None
    out: List[Dict[str, Any]] = []

    def add(metric, kind, value, text):
        out.append({"metric": metric, "kind": kind, "value": round(float(value), 6), "text": text})
    for m, name in (("gross_margin", "Gross margin"), ("operating_margin", "Operating margin")):
        if v(m) is not None and v(m) > 0.03:
            add(m, "field_below", v(m) - 0.02, f"{name} falls 2 points below today's {v(m) * 100:.1f}%")
    if v("revenue_growth") is not None:
        add("revenue_growth", "field_below" if v("revenue_growth") > 0 else "field_above", 0,
            "Revenue starts shrinking year on year" if v("revenue_growth") > 0 else "Revenue returns to growth")
    if v("debt_to_equity") is not None and v("debt_to_equity") < 1:
        add("debt_to_equity", "field_above", 1.0, "Debt rises above equity (100%)")
    if v("current_ratio") is not None and v("current_ratio") > 1:
        add("current_ratio", "field_below", 1.0, "Current ratio falls below 1×")
    if v("buy_share") is not None and v("buy_share") > 0.5:
        add("buy_share", "field_below", 0.5, f"Analysts on buy fall below half (now {v('buy_share') * 100:.0f}%)")
    return out


def _suggest_eps(points: Dict[str, Optional[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    out = []
    fy = points.get("eps_fy")
    if fy and fy.get("eps_avg") and fy["eps_avg"] > 0:
        out.append({"metric": "eps_fy", "kind": "field_below", "value": round(fy["eps_avg"] * 0.95, 6),
                    "text": f"This year's consensus EPS is cut 5% (now {fy['eps_avg']:,.4g} {fy.get('currency') or ''})".rstrip()})
    return out


def panel(symbol: str, owner: str) -> Dict[str, Any]:
    """One stock's tripwire panel: its figures (SEC table for US filers, world screener elsewhere, consensus EPS for
    all), suggested tripwires and the user's own."""
    from api.marketdata import field_alerts as fa
    from api.marketdata import fundamental_screen as fs
    from api.marketdata import usertools
    from api.marketdata.tearsheet import normalize
    sym = normalize(symbol)
    sec_row = fa._fund_row(sym)
    world_row = None if sec_row else fa._world_row(sym)
    cons = {k: fa._cons_point(sym, p) for k, (p, _) in fa.CONS_METRICS.items()}
    if sec_row is None and world_row is None and not any(cons.values()):
        return {"symbol": sym, "available": False,
                "reason": f"{sym} isn't in the fundamental table or the world universe (the largest stocks in each covered market)."}
    metrics: List[Dict[str, Any]] = []
    if sec_row:
        for k, meta in fa.sec_metrics().items():
            if k != fa.FUND_FILED:
                metrics.append({"key": k, **meta, "value": sec_row.get(k), "sector_pct": (sec_row.get("pct") or {}).get(k)})
    elif world_row:
        for k, meta in fa.world_metrics().items():
            metrics.append({"key": k, **meta, "value": world_row.get(k), "sector_pct": (world_row.get("pct_sector") or {}).get(k)})
    for k, meta in fa.cons_metrics().items():
        if cons.get(k):
            metrics.append({"key": k, **meta, "value": cons[k].get("eps_avg"), "sector_pct": None})
    for m in metrics:
        m["value_text"] = fa.format_value(f"fund:{sym}:{m['key']}", m["value"]) if m["value"] is not None else None
    prefix = f"fund:{sym}:"
    mine = [a for a in usertools.list_alerts(owner) if str(a["symbol"]).startswith(prefix)]
    for a in mine:
        a["metric"] = a["symbol"][len(prefix):]
        cur = fa.fund_value(sym, a["metric"])
        a["current_text"] = fa.format_value(a["symbol"], cur) if cur is not None else None
    taken = {(a["metric"], a["kind"]) for a in mine if a["active"]}
    sugg = (_suggest(sec_row) if sec_row else _suggest_world(world_row or {})) + _suggest_eps(cons)
    if sec_row:
        basis = {"source": "sec", "period_end": sec_row.get("period_end"), "filed": sec_row.get("filed"),
                 "label": f"SEC figures to {sec_row.get('period_end') or '—'} · filed {sec_row.get('filed') or '—'}"}
    else:
        basis = {"source": "world", "period_end": None, "filed": None,
                 "label": f"Yahoo figures recorded {(world_row or {}).get('date') or '—'}"}
    t = fs.load_table() or {}
    return {"symbol": sym, "available": True, "name": (sec_row or world_row or {}).get("name"),
            "sector": (sec_row or world_row or {}).get("sector"), "period_end": basis["period_end"], "filed": basis["filed"],
            "basis": basis, "table_built": t.get("built_at") if sec_row else (world_row or {}).get("date"),
            "metrics": metrics, "suggestions": [x for x in sugg if (x["metric"], x["kind"]) not in taken], "tripwires": mine,
            "note": ("Checked with your other alerts every few minutes. " +
                     ("Reported figures change when the fundamental table takes in a new filing (rebuilt each weekday morning)"
                      if sec_row else "Figures change when the nightly snapshot records Yahoo's updated numbers (each weekday)") +
                     "; consensus EPS updates nightly. Each tripwire fires once.")}
