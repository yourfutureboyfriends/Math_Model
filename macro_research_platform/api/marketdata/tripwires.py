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


def panel(symbol: str, owner: str) -> Dict[str, Any]:
    from api.marketdata import field_alerts as fa
    from api.marketdata import fundamental_screen as fs
    from api.marketdata import usertools
    sym = symbol.strip().upper().replace(".", "-")
    t = fs.load_table()
    if not t:
        raise LookupError("The fundamental table hasn't been built yet.")
    row = next((r for r in t["rows"] if r["symbol"] == sym), None)
    if row is None:
        return {"symbol": sym, "available": False,
                "reason": f"{sym} isn't in the fundamental table (not a US-listed SEC filer with current statements)."}
    cat = fa.fund_metrics()
    metrics = [{"key": k, **meta, "value": row.get(k), "value_text": fa.format_value(f"fund:{sym}:{k}", row.get(k))
                if row.get(k) is not None else None, "sector_pct": (row.get("pct") or {}).get(k)}
               for k, meta in cat.items() if k != fa.FUND_FILED]
    prefix = f"fund:{sym}:"
    mine = [a for a in usertools.list_alerts(owner) if str(a["symbol"]).startswith(prefix)]
    for a in mine:
        a["metric"] = a["symbol"][len(prefix):]
        a["current_text"] = fa.format_value(a["symbol"], row.get(a["metric"])) if row.get(a["metric"]) is not None else None
    taken = {(a["metric"], a["kind"]) for a in mine if a["active"]}
    return {"symbol": sym, "available": True, "name": row.get("name"), "sector": row.get("sector"),
            "period_end": row.get("period_end"), "filed": row.get("filed"), "table_built": t.get("built_at"),
            "metrics": metrics, "suggestions": [s for s in _suggest(row) if (s["metric"], s["kind"]) not in taken],
            "tripwires": mine,
            "note": ("Checked with your other alerts every few minutes. A figure changes only when the fundamental table "
                     "takes in a new filing (rebuilt each weekday morning), so a tripwire fires within a day of the "
                     "10-Q or 10-K that crosses it. Each fires once.")}
