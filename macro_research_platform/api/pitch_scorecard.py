"""
Analyst and committee scorecard: were the fund's pitches right after the decision?

Everything is measured from the record the pitch workflow already keeps (api/pitches.py), in the current fund:

  per pitch      (approved or closed; rejected pitches are followed too, as the committee's "passed on" record)
    direction    long when the pitch's probability-weighted value is above the price at the decision, short when below
    return       total return (dividends in) in the fund's base currency from the decision day to the close day (or
                 today while open), and against the fund's benchmark over the same days; "signed" flips both for a
                 short so that positive always means the call worked
    hit          signed excess return above zero
    targets      the first day the price as traded reached the base fair value, reached the best case (bull for a long,
                 bear for a short) or broke the worst case (bear for a long, bull for a short); fair values are in the
                 listing's quote units, so they are compared with traded prices
    outcome      once the horizon has passed or the pitch is closed: which scenario the last price is nearest to
                 (bear / base / bull), for calibration

  per analyst    pitches, approval rate, hit rate, average and median signed excess, target and bear-break rates, and
                 a Brier score of the scenario probabilities against the outcomes (0 = perfect, 0.67 = no skill for a
                 uniform 1/3 guess) — every figure with its count, and flagged "small sample" under 5

  committee      approved against rejected pitches' signed excess since the decision: did the committee pick better
                 than it passed?

Prices: Yahoo adjusted closes converted to the base currency (the kill criteria's helpers), and closes as traded for
the fair-value checks. Benchmark: the fund's own (fund settings), total return in the base currency.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Dict, List, Optional

SMALL = 5


def _d(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s)[:19]).date()
    except ValueError:
        return date.fromisoformat(str(s)[:10])


def expected_value(payload: Dict[str, Any]) -> Optional[float]:
    try:
        return float(sum(s["value"] * s["probability"] for s in payload["scenarios"].values()))
    except Exception:                                                          # noqa: BLE001
        return None


def _at_or_before(s, d: date):
    import pandas as pd
    sub = s[s.index <= pd.Timestamp(d)]
    return (sub.index[-1].date(), float(sub.iloc[-1])) if len(sub) else (None, None)


def score_pitch(p: Dict[str, Any], px_base, raw, bench_idx, today: date) -> Dict[str, Any]:
    """One pitch's record. `px_base`: adjusted closes in the base currency; `raw`: closes as traded (quote units);
    `bench_idx`: the benchmark's total-return index in the base currency. All pandas Series indexed by date."""
    import pandas as pd
    cur = p.get("current") or {}
    start = _d(p.get("decided_at"))
    end = _d(p.get("closed_at")) if p.get("status") == "closed" and p.get("closed_at") else today
    out: Dict[str, Any] = {"id": p["id"], "symbol": p["symbol"], "title": p.get("title"), "analyst": p["analyst"],
                           "status": p["status"], "decided_at": str(start) if start else None, "decided_by": p.get("decided_by"),
                           "end": str(end) if end else None, "open": p["status"] == "approved"}
    if not start or px_base is None or len(px_base) == 0:
        return {**out, "measurable": False, "reason": "no decision date or no price history"}
    d0, p0 = _at_or_before(px_base, start)
    d1, p1 = _at_or_before(px_base, end)
    _, r0 = _at_or_before(raw, start) if raw is not None and len(raw) else (None, None)
    price_then = p.get("approved_price") or r0
    ev = expected_value(cur)
    if p0 is None or p1 is None:
        return {**out, "measurable": False, "reason": "no price on the decision day"}
    if d1 <= d0:
        return {**out, "measurable": False, "reason": "decided on the latest trading day — nothing to measure yet"}
    direction = -1 if (ev is not None and price_then and ev < price_then) else 1
    ret = p1 / p0 - 1
    bret = None
    if bench_idx is not None and len(bench_idx):
        _, b0 = _at_or_before(bench_idx, start)
        _, b1 = _at_or_before(bench_idx, end)
        if b0 and b1:
            bret = b1 / b0 - 1
    excess = (1 + ret) / (1 + bret) - 1 if bret is not None else None
    signed = None if excess is None else (excess if direction > 0 else (1 + bret) / (1 + ret) - 1)
    days = (d1 - d0).days if d0 and d1 else None
    sc = cur.get("scenarios") or {}
    reached_base = reached_best = broke_worst = None
    if raw is not None and len(raw) and all(k in sc for k in ("bear", "base", "bull")):
        path = raw[(raw.index >= pd.Timestamp(start)) & (raw.index <= pd.Timestamp(end))]

        def first(mask):
            hit = path[mask]
            return str(hit.index[0].date()) if len(hit) else None
        if direction > 0:                                   # long: up to base / bull is good, down to bear is bad
            reached_base, reached_best, broke_worst = first(path >= sc["base"]["value"]), first(path >= sc["bull"]["value"]), first(path <= sc["bear"]["value"])
        else:                                               # short: down to base / bear is good, up to bull is bad
            reached_base, reached_best, broke_worst = first(path <= sc["base"]["value"]), first(path <= sc["bear"]["value"]), first(path >= sc["bull"]["value"])
    horizon = cur.get("horizon_years")
    matured = p["status"] == "closed" or (horizon is not None and (today - start).days >= horizon * 365.25)
    outcome = None
    if matured and sc and raw is not None and len(raw):
        _, last = _at_or_before(raw, end)
        if last is not None:
            outcome = min(("bear", "base", "bull"), key=lambda k: abs(last - sc[k]["value"]) if k in sc else math.inf)
    brier = None
    if outcome and all(k in sc for k in ("bear", "base", "bull")):
        brier = sum((sc[k]["probability"] - (1.0 if k == outcome else 0.0)) ** 2 for k in ("bear", "base", "bull"))
    return {**out, "measurable": True, "direction": "long" if direction > 0 else "short", "price_then": price_then,
            "expected_value": ev, "return": ret, "benchmark_return": bret, "excess": excess, "signed_excess": signed,
            "hit": None if signed is None else signed > 0, "days": days, "reached_base": reached_base,
            "reached_best": reached_best, "broke_worst": broke_worst, "matured": matured, "outcome": outcome,
            "brier": brier, "probabilities": {k: (sc.get(k) or {}).get("probability") for k in ("bear", "base", "bull")}}


def _stats(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    m = [r for r in rows if r.get("measurable") and r.get("signed_excess") is not None]
    xs = sorted(r["signed_excess"] for r in m)
    br = [r["brier"] for r in m if r.get("brier") is not None]
    n = len(m)
    return {"measured": n, "hit_rate": sum(1 for r in m if r["hit"]) / n if n else None,
            "avg_signed_excess": sum(xs) / n if n else None, "median_signed_excess": (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2) if n else None,
            "best": max(m, key=lambda r: r["signed_excess"])["id"] if m else None, "worst": min(m, key=lambda r: r["signed_excess"])["id"] if m else None,
            "reached_base_rate": sum(1 for r in m if r.get("reached_base")) / n if n else None,
            "broke_worst_rate": sum(1 for r in m if r.get("broke_worst")) / n if n else None,
            "matured": len(br), "brier": sum(br) / len(br) if br else None, "small_sample": n < SMALL}


def aggregate(scored: List[Dict[str, Any]], all_pitches: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-analyst and committee tables from scored pitches (approved / closed / rejected) and every pitch's status."""
    analysts: Dict[str, Dict[str, Any]] = {}
    for p in all_pitches:
        a = analysts.setdefault(p["analyst"], {"analyst": p["analyst"], "pitches": 0, "approved": 0, "rejected": 0, "open": 0, "rows": []})
        a["pitches"] += 1
        if p["status"] in ("approved", "closed"):
            a["approved"] += 1
        if p["status"] == "rejected":
            a["rejected"] += 1
        if p["status"] == "approved":
            a["open"] += 1
    for r in scored:
        if r["status"] in ("approved", "closed"):
            analysts[r["analyst"]]["rows"].append(r)
    table = []
    for a in analysts.values():
        decided = a["approved"] + a["rejected"]
        table.append({k: v for k, v in a.items() if k != "rows"} | {"approval_rate": a["approved"] / decided if decided else None}
                     | _stats(a["rows"]))
    table.sort(key=lambda x: (-(x["measured"] or 0), x["analyst"]))
    approved = [r for r in scored if r["status"] in ("approved", "closed")]
    rejected = [r for r in scored if r["status"] == "rejected"]
    return {"analysts": table, "firm": _stats(approved),
            "committee": {"approved": _stats(approved), "rejected": _stats(rejected),
                          "reading": "Rejected pitches are followed from the decision day in the direction the analyst proposed. "
                                     "If they did better than the approved ones, the committee passed on its better ideas."}}


def _inputs(decided: List[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """Prices for scoring `decided` pitches: the benchmark index, base-currency closes and closes as traded."""
    from concurrent.futures import ThreadPoolExecutor
    from api import fund_store
    from api.calculations import benchmark as bm
    from api.marketdata.basket_index import _closes_both
    st = fund_store.get_settings()
    base = (st.get("base_currency") or "USD").upper()
    code = (st.get("benchmark") or "SPY").upper()
    out: Dict[str, Any] = {"fund_benchmark": code, "base_currency": base, "errors": {}, "bench": None, "px": {}, "raw": {}}
    if code in bm.BENCHMARKS:
        try:
            r = bm.series(code, base)["returns"]
            out["bench"] = (1 + r).cumprod()
            out["benchmark_label"] = bm.BENCHMARKS[code]["label"]
        except Exception as e:                                                 # noqa: BLE001
            out["errors"]["benchmark"] = str(e)[:160]
    else:
        out["errors"]["benchmark"] = f"Benchmark {code} is not one the platform can price."
    syms = sorted({p["symbol"] for p in decided})
    years = max([(today - _d(p["decided_at"])).days / 365.25 for p in decided] or [0])
    period = next((p for y, p in ((0.9, "1y"), (1.9, "2y"), (4.9, "5y"), (9.9, "10y")) if years <= y), "max")

    def base_px(s):
        try:
            return s, bm.in_base(s, base)
        except Exception:                                                      # noqa: BLE001
            return s, None
    with ThreadPoolExecutor(max_workers=4) as ex:
        out["px"] = dict(ex.map(base_px, syms))
    if syms:
        try:
            _, raw_df = _closes_both(syms, period)
            out["raw"] = {s: raw_df[s].dropna() for s in raw_df.columns}
        except Exception as e:                                                 # noqa: BLE001
            out["errors"]["prices_as_traded"] = str(e)[:160]
    return out


def score_one(p: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """One pitch's record (as in the scorecard), for its post-mortem."""
    import pandas as pd
    today = today or date.today()
    if not p.get("decided_at"):
        return {"id": p["id"], "measurable": False, "reason": "the pitch was never decided"}
    i = _inputs([p], today)
    r = score_pitch(p, i["px"].get(p["symbol"]), i["raw"].get(p["symbol"], pd.Series(dtype=float)), i["bench"], today)
    return r | {"fund_benchmark": i["fund_benchmark"], "base_currency": i["base_currency"], "errors": i["errors"]}


def scorecard(today: Optional[date] = None) -> Dict[str, Any]:
    """The current fund's scorecard."""
    import pandas as pd
    from api import pitches
    today = today or date.today()
    allp = pitches.list_pitches()
    decided = [p for p in allp if p["status"] in ("approved", "closed", "rejected") and p.get("decided_at")]
    i = _inputs(decided, today)
    out: Dict[str, Any] = {"fund_benchmark": i["fund_benchmark"], "base_currency": i["base_currency"], "pitches": len(allp),
                           "errors": i["errors"]}
    if "benchmark_label" in i:
        out["benchmark_label"] = i["benchmark_label"]
    px, raw, bench = i["px"], i["raw"], i["bench"]
    scored = [score_pitch(p, px.get(p["symbol"]), raw.get(p["symbol"], pd.Series(dtype=float)), bench, today) for p in decided]
    out.update(aggregate(scored, allp))
    out["rows"] = sorted(scored, key=lambda r: r.get("decided_at") or "", reverse=True)
    out["computed"] = today.isoformat()
    out["method"] = ("Returns: total return in the base currency from the decision day to the close day (today while open), "
                     "against the fund's benchmark; signed so positive means the call worked (long or short, from the pitch's "
                     "expected value against the price at the decision). Targets: traded prices against the pitch's fair values. "
                     "Brier: the bear/base/bull probabilities against the scenario the last price is nearest to, once the horizon "
                     "has passed or the pitch is closed.")
    return out
