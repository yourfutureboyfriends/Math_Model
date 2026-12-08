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


def tally(votes: List[Optional[Dict[str, Any]]], relative: bool = False) -> Optional[Dict[str, Any]]:
    """The consensus of the votes given (None votes ignored); None when there are none. `relative` for levels such as
    prices: the outlier screen and the agreement grade use differences as a share of the median (2% / 5%), not
    absolute differences (2 / 5 points), which suit rates."""
    vs = _merge_panels([v for v in votes if v])
    if not vs:
        return None
    vals = sorted(v["value"] for v in vs)
    med = _median(vals)
    unit = abs(med) if relative and med else 1.0                # differences are measured in this unit
    if len(vs) >= 3:
        mad = _median(sorted(abs(x - med) / unit for x in vals))
        scale = max(1.4826 * mad, OUTLIER_FLOOR)
        for v in vs:
            z = abs(v["value"] - med) / unit / scale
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
    spread = math.sqrt(sum(v["weight"] * (v["value"] - mean) ** 2 for v in kept) / wsum) / unit
    return {"consensus": round(mean, 4), "median": round(med, 4), "spread": round(spread, 4),
            "spread_basis": "share of the median" if relative else "absolute",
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


STREET_TTL = 900            # analyst targets, ratings and revisions don't move within minutes
_INFO_KEYS = ("targetMeanPrice", "targetMedianPrice", "targetLowPrice", "targetHighPrice", "numberOfAnalystOpinions",
              "recommendationKey", "recommendationMean")


def street_raw(symbol: str) -> Dict[str, Any]:
    """The street view's raw inputs — Yahoo's target and rating fields, FMP's analyst view (US) and the estimate
    revisions — cached STREET_TTL (core._cached, kept on disk across restarts since §96, served while it refreshes). Fetched once per symbol per
    quarter-hour instead of on every DCF request (it added ~0.6–1.5 s to each, §94)."""
    import os
    if os.environ.get("MACRO_TEST_OFFLINE"):
        return {}
    from api.marketdata.core import _cached

    def fetch():
        info: Dict[str, Any] = {}
        rev = None
        try:
            import yfinance as yf
            tk = yf.Ticker(symbol)
            full = tk.info or {}
            info = {k: full.get(k) for k in _INFO_KEYS}
            try:
                rev = revisions(_frame_dict(tk.eps_trend), _frame_dict(tk.eps_revisions))
            except Exception:                                          # noqa: BLE001 — revisions are optional
                rev = None
        except Exception:                                              # noqa: BLE001
            info = {}
        fmp_view = None
        try:
            from api.providers import fmp
            if fmp.available():
                fmp_view = fmp.analyst_view(symbol)
        except Exception:                                              # noqa: BLE001 — non-US or budget: one fewer panel
            fmp_view = None
        return {"info": info, "fmp": fmp_view, "revisions": rev}
    return _cached(f"street:{symbol.upper()}", STREET_TTL, fetch) or {}


def street_view(symbol: str, price: Optional[float], model_value: Optional[float],
                raw: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """What analysts say about the price: their 12-month targets voted across panels — Yahoo's mean target (its
    analyst count) and, for US listings, FMP's average of the targets set in the last quarter (current) or its
    consensus — with the rating mix, recent rating changes and estimate revisions, and where the model's value sits.

    Price targets are a 12-month view and the DCF an intrinsic value: the comparison is context, not a check that one is
    right. Free sources only: Benzinga's analyst actions and FMP's per-analyst targets need paid plans."""
    raw = raw if raw is not None else street_raw(symbol)
    if not raw:
        return None
    out = street_from(raw.get("info") or {}, raw.get("fmp"), price, model_value)
    if out is not None and raw.get("revisions") is not None:
        out["revisions"] = raw["revisions"]
    return out


def street_from(info: Dict[str, Any], fmp_view: Optional[Dict[str, Any]], price: Optional[float],
                model_value: Optional[float]) -> Optional[Dict[str, Any]]:
    """street_view's arithmetic, from Yahoo's quote info and FMP's analyst view (either may be empty)."""
    def num(x):
        try:
            x = float(x)
            return x if math.isfinite(x) and x > 0 else None
        except (TypeError, ValueError):
            return None
    votes = [vote("Yahoo mean target", num(info.get("targetMeanPrice")), analysts=num(info.get("numberOfAnalystOpinions")))]
    lows, highs = [num(info.get("targetLowPrice"))], [num(info.get("targetHighPrice"))]
    ratings = None
    if fmp_view:
        recent = next((t for t in fmp_view.get("target_trend") or [] if t.get("window") == "last quarter"), None)
        tgt = fmp_view.get("target") or {}
        if recent and (recent.get("count") or 0) >= 5 and num(recent.get("average")):
            votes.append(vote("FMP targets set last quarter", num(recent["average"]), analysts=recent["count"]))
        elif num(tgt.get("consensus")):
            votes.append(vote("FMP target consensus", num(tgt["consensus"])))
        lows.append(num(tgt.get("low")))
        highs.append(num(tgt.get("high")))
        c = fmp_view.get("consensus") or {}
        if any(c.get(k) for k in ("strongBuy", "buy", "hold", "sell", "strongSell")):
            ratings = {"buy": (c.get("strongBuy") or 0) + (c.get("buy") or 0), "hold": c.get("hold") or 0,
                       "sell": (c.get("sell") or 0) + (c.get("strongSell") or 0), "label": c.get("label"), "source": "FMP"}
    t = tally(votes, relative=True)
    if not t:
        return None
    target = t["consensus"]
    lo = min((x for x in lows if x), default=None)
    hi = max((x for x in highs if x), default=None)
    out = {"target": round(target, 2), "votes": t["votes"], "agreement": t["agreement"],
           "low": lo, "high": hi, "analysts": num(info.get("numberOfAnalystOpinions")),
           "rating": info.get("recommendationKey"), "rating_mean": num(info.get("recommendationMean")),
           "rating_mix": ratings,
           "recent_changes": [g for g in (fmp_view or {}).get("grade_changes", [])[:5]],
           "upside_to_target": round(target / price - 1, 4) if price else None,
           "model_vs_target": round(model_value / target - 1, 4) if model_value else None,
           "note": "Analysts' 12-month price targets, voted across panels; the model's value is intrinsic, not a 12-month "
                   "target — context, not a check."}
    if model_value and lo and hi:
        out["model_position"] = ("below the lowest target" if model_value < lo else "above the highest target" if model_value > hi
                                 else "within the analysts' range")
    return out


REVISION_MOVE = 0.01      # a 90-day move in the EPS consensus of at least 1% …
REVISION_BREADTH = 0.2    # … with at least 20% more analysts revising that way than the other, over 30 days


def revisions(trend: Optional[Dict[str, Dict[str, Any]]], counts: Optional[Dict[str, Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """Which way analysts are moving their EPS forecasts — this fiscal year ('0y') and next ('+1y'): the change in the
    consensus over 30 and 90 days and the breadth of revisions over 30 days ((up − down) ÷ (up + down)). Rising when
    next year's consensus is up at least REVISION_MOVE over 90 days and breadth is at least REVISION_BREADTH, falling
    in the mirror case, else stable. `trend` / `counts` are Yahoo's eps_trend / eps_revisions as {period: {column: v}}."""
    def num(x):
        try:
            x = float(x)
            return x if math.isfinite(x) else None
        except (TypeError, ValueError):
            return None
    out: Dict[str, Any] = {}
    for period, label in (("0y", "this_year"), ("+1y", "next_year")):
        t = (trend or {}).get(period) or {}
        c = (counts or {}).get(period) or {}
        cur, d30, d90 = num(t.get("current")), num(t.get("30daysAgo")), num(t.get("90daysAgo"))
        up, down = num(c.get("upLast30days")), num(c.get("downLast30days"))
        row = {"eps": cur,
               "change_30d": round(cur / d30 - 1, 4) if cur is not None and d30 not in (None, 0) else None,
               "change_90d": round(cur / d90 - 1, 4) if cur is not None and d90 not in (None, 0) else None,
               "up_30d": up, "down_30d": down,
               "breadth_30d": round((up - down) / (up + down), 3) if up is not None and down is not None and up + down > 0 else None}
        if any(v is not None for v in row.values()):
            out[label] = row
    if not out:
        return None
    nxt = out.get("next_year") or out.get("this_year")
    ch, br = nxt.get("change_90d"), nxt.get("breadth_30d")
    out["direction"] = ("rising" if ch is not None and br is not None and ch >= REVISION_MOVE and br >= REVISION_BREADTH else
                        "falling" if ch is not None and br is not None and ch <= -REVISION_MOVE and br <= -REVISION_BREADTH else "stable")
    out["basis"] = ("next fiscal year's EPS consensus over 90 days and the balance of upward and downward revisions over 30 days"
                    if out.get("next_year") else "this fiscal year's EPS consensus (no next-year figures)")
    return out


def _frame_dict(df) -> Optional[Dict[str, Dict[str, Any]]]:
    try:
        return None if df is None or df.empty else {str(i): {str(k): v for k, v in row.items()} for i, row in df.iterrows()}
    except Exception:                                                  # noqa: BLE001
        return None
