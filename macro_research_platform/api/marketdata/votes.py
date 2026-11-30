"""
Voting on a valuation input: several independent estimates of the same number (each analyst panel's consensus, the
company's own history, its industry) are each a vote, and the DCF uses their weighted mean once outliers are set aside.

  one panel, one vote   two sources quoting the same panel's numbers (Alpha Vantage resells the Yahoo/LSEG revenue
                        consensus to the dollar) are merged, so a panel cannot vote twice.
  weights               an analyst panel weighs √(number of analysts) — 49 analysts count 7, a lone one 1; non-analyst
                        votes (the firm's trend, its history) weigh what the caller gives them, normally 1.
  outliers              with three or more votes, one more than 3 robust deviations (1.4826 × median absolute
                        deviation, at least 1 point) from the median is set aside and shown, not used.
  result                the weighted mean of the votes kept (the "mean point"), with the median, the weighted spread
                        and an agreement grade, and every vote with why it was or wasn't counted.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

SAME_PANEL_TOL = 0.001          # two quotes within 0.1% of each other with the same analyst count: one panel
OUTLIER_Z = 3.0
OUTLIER_FLOOR = 0.01            # 1 percentage point: below this, a disagreement is not an outlier


def vote(source: str, value: Optional[float], *, analysts: Optional[float] = None, weight: Optional[float] = None,
         note: str = "") -> Optional[Dict[str, Any]]:
    """One vote; None when the source has no number. An analyst panel's weight is √analysts (1 when unknown)."""
    if value is None or not math.isfinite(value):
        return None
    w = weight if weight is not None else (math.sqrt(analysts) if analysts and analysts > 0 else 1.0)
    return {"source": source, "value": float(value), "analysts": analysts, "weight": round(float(w), 3), "note": note}


def _merge_panels(votes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for v in votes:
        twin = next((o for o in out if o.get("analysts") and o.get("analysts") == v.get("analysts")
                     and abs(o["value"] - v["value"]) <= SAME_PANEL_TOL * max(abs(o["value"]), 1e-9)), None)
        if twin:
            twin["source"] = f"{twin['source']} = {v['source']}"
            twin["note"] = (twin["note"] + "; " if twin["note"] else "") + f"{v['source']} quotes the same panel — counted once"
        else:
            out.append(dict(v))
    return out


def tally(votes: List[Optional[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """The consensus of the votes given (None votes ignored); None when there are none."""
    vs = _merge_panels([v for v in votes if v])
    if not vs:
        return None
    vals = sorted(v["value"] for v in vs)
    med = _median(vals)
    if len(vs) >= 3:
        mad = _median(sorted(abs(x - med) for x in vals))
        scale = max(1.4826 * mad, OUTLIER_FLOOR)
        for v in vs:
            z = abs(v["value"] - med) / scale
            v["kept"] = z <= OUTLIER_Z
            if not v["kept"]:
                v["note"] = (v["note"] + "; " if v["note"] else "") + f"set aside: {z:.1f} robust deviations from the median"
        if sum(v["kept"] for v in vs) < 2:                       # never let the screen leave a single voice
            for v in vs:
                v["kept"] = True
    else:
        for v in vs:
            v["kept"] = True
    kept = [v for v in vs if v["kept"]]
    wsum = sum(v["weight"] for v in kept)
    mean = sum(v["weight"] * v["value"] for v in kept) / wsum
    spread = math.sqrt(sum(v["weight"] * (v["value"] - mean) ** 2 for v in kept) / wsum)
    return {"consensus": round(mean, 4), "median": round(med, 4), "spread": round(spread, 4),
            "agreement": "single source" if len(kept) == 1 else "strong" if spread < 0.02 else "moderate" if spread < 0.05 else "weak",
            "counted": len(kept), "set_aside": len(vs) - len(kept),
            "votes": [{**v, "value": round(v["value"], 4)} for v in vs]}


def _median(xs: List[float]) -> float:
    n = len(xs)
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def fmp_revenue_path(symbol: str, last_fy_end: Optional[str], last_fy_revenue: Optional[float],
                     last_fy_margin: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """FMP's analyst panel (US listings, free plan): revenue growth for the first two fiscal years after the last
    reported one, the analyst counts, and the operating margin analysts expect two years out. Rows are matched by
    fiscal year-end date; a first-year estimate implausibly far from reported revenue (another currency or basis) is
    not used. None when FMP has nothing usable (non-US, no key, budget spent).

    FMP's EBIT is not always reported operating income (Coca-Cola's includes its bottlers' equity income: 41% against
    30%), so the margin is put on the reported basis: FMP's margin two years out, minus FMP's margin for the last
    reported year, plus the reported margin — the analysts' expected *change*. Without FMP's figure for the last
    reported year there is no margin vote."""
    import os
    if os.environ.get("MACRO_TEST_OFFLINE") or not last_fy_end or not last_fy_revenue or last_fy_revenue <= 0:
        return None
    try:
        from api.providers import fmp
        if not fmp.available():
            return None
        rows = fmp._get("analyst-estimates", {"symbol": fmp._us(symbol), "period": "annual", "limit": 10}, 12 * 3600) or []
    except Exception:                                                  # noqa: BLE001 — a missing voter, not an error
        return None
    fut = sorted((r for r in rows if str(r.get("date") or "") > last_fy_end[:10] and (r.get("revenueAvg") or 0) > 0),
                 key=lambda r: r["date"])
    if not fut:
        return None
    r0 = fut[0]
    if not 0.55 < r0["revenueAvg"] / last_fy_revenue < 1.8:
        return None
    out = {"year1": r0["revenueAvg"] / last_fy_revenue - 1, "analysts1": r0.get("numAnalystsRevenue"),
           "fiscal_year1": r0["date"]}
    if len(fut) > 1 and 0.6 < fut[1]["revenueAvg"] / r0["revenueAvg"] < 1.7:
        out.update(year2=fut[1]["revenueAvg"] / r0["revenueAvg"] - 1, analysts2=fut[1].get("numAnalystsRevenue"),
                   fiscal_year2=fut[1]["date"])
        past = [r for r in rows if str(r.get("date") or "")[:10] == last_fy_end[:10] and (r.get("revenueAvg") or 0) > 0]
        if fut[1].get("ebitAvg") is not None and past and past[0].get("ebitAvg") is not None and last_fy_margin is not None:
            m_then = past[0]["ebitAvg"] / past[0]["revenueAvg"]
            m_two = fut[1]["ebitAvg"] / fut[1]["revenueAvg"]
            out.update(margin2=last_fy_margin + (m_two - m_then), margin2_fmp_basis=m_two, margin_basis_gap=m_then - last_fy_margin)
    return out
