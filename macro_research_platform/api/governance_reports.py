"""
The monthly internal reporting pack and the board-level scorecard (api/governance.py holds the controls).

Monthly pack, as the plan lists it: returns (monthly and cumulative net return, account cash flows, trading costs,
realised / unrealised P&L), risk (drawdown, volatility, gross / net exposure, limit exceptions), attribution (P&L by
strategy sleeve, instrument and market regime), implementation (signal-to-fill delay, slippage, rejected orders,
outages), research changes (model versions, promotions, retirements) and validation (reconciliations, sign-offs,
calculation conventions). Every figure comes from the fund's own ledger and NAV record; what cannot be computed is
said, not estimated. Paper / simulated results carry that label.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from api.portfolio_store import _conn


def _month_bounds(month: str):
    y, m = int(month[:4]), int(month[5:7])
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def _flows() -> Dict[str, float]:
    """Capital changes by date — prefers the dedicated immutable `capital_flow_ledger` (Phase 3),
    falling back to legacy `decision_log` fund-settings diffs when no dedicated ledger entries exist."""
    out: Dict[str, float] = {}
    with _conn() as c:
        tabs = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "capital_flow_ledger" in tabs:
            rows = c.execute("SELECT flow_date, SUM(amount_base) AS net FROM capital_flow_ledger GROUP BY flow_date").fetchall()
            if rows:
                return {str(r["flow_date"])[:10]: float(r["net"]) for r in rows}
        if "decision_log" not in tabs:
            return out
        for r in c.execute("SELECT ts, before_state, after_state FROM decision_log WHERE action = 'fund_settings_update' ORDER BY id"):
            try:
                b, a = json.loads(r["before_state"] or "{}"), json.loads(r["after_state"] or "{}")
            except ValueError:
                continue
            if b.get("capital") is not None and a.get("capital") is not None and a["capital"] != b["capital"]:
                if (a.get("base_currency") or "USD") == (b.get("base_currency") or "USD"):
                    d = str(r["ts"])[:10]
                    out[d] = out.get(d, 0.0) + float(a["capital"]) - float(b["capital"])
    return out


def aligned_flows(history: List[Dict[str, Any]], extra: Optional[List[str]] = None) -> List[float]:
    """Capital flows lined up with a NAV record, for `twr_index` / `track_record`.

    Each observation gets the flows dated after the previous observation and on or before its own date (the first gets
    none), the same rule as `_daily_returns`.

    Args:
        history: NAV observations with a `date` (ISO), oldest first.
        extra: Labels of observations appended after `history` (e.g. today's live NAV as ``"YYYY-MM-DDT"``, which
            sorts after every flow dated that day).

    Returns:
        One flow per observation in `history` followed by one per `extra` label.
    """
    flows = _flows()
    labels = [str(h["date"]) for h in history] + list(extra or [])
    out: List[float] = []
    for i, d in enumerate(labels):
        out.append(0.0 if i == 0 else sum(v for fd, v in flows.items() if labels[i - 1] < fd <= d))
    return out


def _daily_returns(rows: List[Dict[str, Any]], flows: Dict[str, float]) -> List[Dict[str, Any]]:
    """Flow-adjusted daily returns of the NAV record: r = (NAV_t − flow_t) / NAV_{t−1} − 1."""
    out = []
    for i in range(1, len(rows)):
        a, b = rows[i - 1], rows[i]
        if not a.get("nav"):
            continue
        f = sum(v for d, v in flows.items() if a["date"] < d <= b["date"])
        out.append({"date": b["date"], "r": (float(b["nav"]) - f) / float(a["nav"]) - 1, "flow": f,
                    "regime": a.get("regime")})
    return out


def _to_base(t: Dict[str, Any], v: float) -> float:
    return v * (t.get("usd_per_unit") or 1.0) * (t.get("base_per_usd") or 1.0)


SCENARIOS = [
    {"id": "equity_crash", "label": "Equity crash — COVID sell-off", "start": "2020-02-19", "end": "2020-03-23", "kind": "historical"},
    {"id": "fx_gap", "label": "FX gap — Brexit referendum (sterling −8%)", "start": "2016-06-23", "end": "2016-06-27", "kind": "historical"},
    {"id": "fx_gbp_up", "label": "FX gap — sterling +10% against every currency", "kind": "hypothetical"},
    {"id": "rate_shock", "label": "Rate shock — UK gilt / LDI crisis", "start": "2022-09-22", "end": "2022-09-27", "kind": "historical"},
    {"id": "correlations_to_one", "label": "Simultaneous risk-asset sell-off — stocks and bonds fell together (2022)",
     "start": "2022-01-03", "end": "2022-10-12", "kind": "historical"},
    {"id": "liquidity", "label": "Sudden withdrawal of liquidity — March 2020 dash for cash", "start": "2020-03-09", "end": "2020-03-18", "kind": "historical"},
]


def stress_tests(holdings: List[Dict[str, Any]], base: str) -> Dict[str, Any]:
    """The plan's stress conditions on a book: {symbol, market_value (base)} rows. Historical scenarios replay each
    holding's own base-currency return over a real episode (no invented shocks); a holding without history then is
    excluded and the coverage is reported. The sterling scenario is exact arithmetic on currency exposure. The data
    outage is a procedure check (price-feed control), not a P&L."""
    from api.calculations import benchmark as bm
    from api.handlers.portfolio_analytics import _usd_per_unit
    from api.markets import minor_unit_factor
    hold = [h for h in holdings if h.get("market_value")]
    gross = sum(abs(float(h["market_value"])) for h in hold)
    px = {}
    for h in hold:
        try:
            px[h["symbol"]] = bm.in_base(h["symbol"], base)
        except Exception:                                                     # noqa: BLE001 — excluded, reported
            px[h["symbol"]] = None
    out = []
    for sc in SCENARIOS:
        pnl, covered, missing = 0.0, 0.0, []
        for h in hold:
            mv = float(h["market_value"])
            if sc["kind"] == "hypothetical":
                ccy, _ = _usd_per_unit(h["symbol"])
                major, _ = minor_unit_factor(ccy)
                if major != base.upper():
                    pnl += mv * (1 / 1.10 - 1)                                 # foreign value falls in sterling terms
                covered += abs(mv)
                continue
            s = px.get(h["symbol"])
            if s is None or s.empty:
                missing.append(h["symbol"])
                continue
            a, b = s[s.index <= sc["start"]], s[s.index <= sc["end"]]
            if a.empty or b.empty or a.index[-1] == b.index[-1] or s.index[0] > __import__("pandas").Timestamp(sc["start"]):
                missing.append(h["symbol"])
                continue
            pnl += mv * float(b.iloc[-1] / a.iloc[-1] - 1)
            covered += abs(mv)
        out.append({**sc, "pnl": round(pnl, 2), "pnl_pct_gross": round(pnl / gross * 100, 2) if gross else None,
                    "coverage": round(covered / gross, 3) if gross else None, "excluded": missing})
    from api import governance as gov
    pol = gov.settings()["risk_policy"]
    halts = [h for h in _halts() if h["test"]]
    out.append({"id": "data_outage", "label": "Data outage — procedure check", "kind": "procedure",
                "result": (f"Orders are blocked when a price is older than {pol['max_price_age_days']} days or missing; "
                           f"price-band breaches open an incident. Kill-switch tests on record: {len(halts)}"
                           + (f" (last {max(h['started_at'] for h in halts)[:10]})" if halts else "") + ".")})
    return {"currency": base, "gross": round(gross, 2), "scenarios": out,
            "note": "Historical replays of today's holdings (base-currency returns, so FX moves are included); a holding "
                    "without history in an episode is excluded (see coverage). Not a forecast of future losses."}


def monthly_report(month: Optional[str] = None) -> Dict[str, Any]:
    """The monthly internal reporting pack for `month` ("YYYY-MM", default last month): returns, risk and stress,
    attribution, implementation, research changes and validation.
    """
    from api import fund_store, governance as gov, trade_lifecycle as tl, blotter_store
    blotter_store.init_db()
    gov.init_db()
    month = month or date.today().strftime("%Y-%m")
    m0, m1 = _month_bounds(month)
    st = gov.settings()
    base = st["base_currency"]
    nav = fund_store.nav_history()
    flows = _flows()
    rets = _daily_returns(nav, flows)
    in_m = [r for r in rets if m0 <= r["date"] < m1]
    upto = [r for r in rets if r["date"] < m1]
    month_ret = math.prod(1 + r["r"] for r in in_m) - 1 if in_m else None
    cum_ret = math.prod(1 + r["r"] for r in upto) - 1 if upto else None
    nav_m = [r for r in nav if m0 <= r["date"] < m1]
    # drawdown and volatility on the flow-adjusted index up to month end
    idx, peak, mdd = 1.0, 1.0, 0.0
    for r in upto:
        idx *= 1 + r["r"]
        peak = max(peak, idx)
        mdd = min(mdd, idx / peak - 1)
    vol = None
    if len(in_m) >= 5:
        mu = sum(r["r"] for r in in_m) / len(in_m)
        vol = math.sqrt(sum((r["r"] - mu) ** 2 for r in in_m) / (len(in_m) - 1)) * math.sqrt(252)
    with _conn() as c:
        trades = [dict(r) for r in c.execute("SELECT * FROM trades WHERE ts >= ? AND ts < ? ORDER BY id", (m0, m1))]
        logs = [dict(r) for r in c.execute("SELECT ts, user, action, target, rationale FROM decision_log WHERE ts >= ? AND ts < ? "
                                           "ORDER BY id", (m0, m1))] if c.execute(
            "SELECT 1 FROM sqlite_master WHERE name='decision_log'").fetchone() else []
        events = [dict(r) for r in c.execute("SELECT e.*, m.name FROM gov_model_events e JOIN gov_models m ON m.id = e.model_id "
                                             "WHERE e.ts >= ? AND e.ts < ? ORDER BY e.id", (m0, m1))]
        recs = [dict(r) for r in c.execute("SELECT * FROM gov_reconciliations WHERE ts >= ? AND ts < ? ORDER BY id", (m0, m1))]
        incs = [dict(r) for r in c.execute("SELECT * FROM gov_incidents WHERE ts >= ? AND ts < ? ORDER BY id", (m0, m1))]
        halts = [dict(r) for r in c.execute("SELECT * FROM gov_halts WHERE started_at >= ? AND started_at < ? ORDER BY id", (m0, m1))]
    costs_comm = sum(_to_base(t, float(t.get("commission") or 0)) for t in trades)
    costs_tax = sum(_to_base(t, float(t.get("taxes") or 0)) for t in trades)
    realised = sum(_to_base(t, float(t.get("realized_pnl") or 0)) for t in trades)
    by_book: Dict[str, Dict[str, float]] = {}
    by_sym: Dict[str, Dict[str, float]] = {}
    for t in trades:
        for key, agg in ((t["book"], by_book), (str(t["symbol"]).upper(), by_sym)):
            g = agg.setdefault(key, {"realised": 0.0, "costs": 0.0, "fills": 0})
            g["realised"] += _to_base(t, float(t.get("realized_pnl") or 0))
            g["costs"] += _to_base(t, float(t.get("commission") or 0) + float(t.get("taxes") or 0))
            g["fills"] += 1
    current_month = month == date.today().strftime("%Y-%m")
    unreal_by_book, unreal_by_sym, unreal_total = {}, {}, None
    snap0 = fund_store.position_snapshot((date.fromisoformat(m0) - __import__("datetime").timedelta(days=1)).isoformat(), base)
    snap1 = fund_store.position_snapshot((date.fromisoformat(m1) - __import__("datetime").timedelta(days=1)).isoformat(), base)
    if snap1["date"] and snap1["date"] >= m0:            # month-end books: P&L = realised + change in unrealised
        for agg, key in ((by_book, "book"), (by_sym, "symbol")):
            start = {}
            for r in snap0["rows"]:
                start[r[key]] = start.get(r[key], 0.0) + float(r["unrealized_pnl"] or 0)
            end = {}
            for r in snap1["rows"]:
                end[r[key]] = end.get(r[key], 0.0) + float(r["unrealized_pnl"] or 0)
            for k in set(start) | set(end):
                g = agg.setdefault(k, {"realised": 0.0, "costs": 0.0, "fills": 0})
                g["unrealised_change"] = end.get(k, 0.0) - start.get(k, 0.0)
                g["pnl"] = g["realised"] + g["unrealised_change"]
        unreal_total = sum(float(r["unrealized_pnl"] or 0) for r in snap1["rows"])
    elif current_month:
        from api.handlers.portfolio_analytics import book_in_base
        bk = book_in_base(None)
        unreal_total = 0.0
        for p in bk["positions"]:
            u = float(p.get("unrealized_pnl") or 0)
            unreal_total += u
            unreal_by_book[p.get("book") or "—"] = unreal_by_book.get(p.get("book") or "—", 0.0) + u
            unreal_by_sym[p["symbol"]] = unreal_by_sym.get(p["symbol"], 0.0) + u
    elif nav_m:
        unreal_total = nav_m[-1].get("unrealized_pnl")
    by_regime: Dict[str, Dict[str, float]] = {}
    for r in in_m:
        g = by_regime.setdefault(r["regime"] or "unrecorded", {"days": 0, "return": 1.0})
        g["days"] += 1
        g["return"] *= 1 + r["r"]
    # implementation: lifecycle rows filled this month
    lc = tl.lifecycle(limit=500)["orders"]
    filled = [o for o in lc if o.get("fill") and m0 <= str(o["fill"]["ts"])[:10] < m1]
    delays = []
    for o in filled:
        start = (o.get("assessment") or {}).get("ts") or o.get("created_at")
        try:
            delays.append((datetime.fromisoformat(str(o["fill"]["ts"]).replace("Z", "+00:00")) -
                           datetime.fromisoformat(str(start).replace("Z", "+00:00"))).total_seconds() / 3600)
        except (TypeError, ValueError):
            pass
    slip = [o["tca"]["actual"]["execution_bps"] for o in filled if o.get("tca") and o["tca"]["actual"]["execution_bps"] is not None]
    rejected = [l for l in logs if l["action"] == "order_rejected"]
    not_filled = [l for l in logs if l["action"] == "order_not_filled"]
    exceptions = [l for l in logs if l["action"] in ("order_created", "order_approved") and
                  ("WARN" in (l["rationale"] or "") or "BLOCK" in (l["rationale"] or ""))]
    sim = any(str((o.get("fill") or {}).get("source") or "").startswith("simulated") for o in filled) or st["stage"] == "research"
    holdings = ([{"symbol": r["symbol"], "market_value": r["market_value"]} for r in snap1["rows"]]
                if snap1["date"] and snap1["date"] >= m0 and not current_month else None)
    if holdings is None:
        from api.handlers.portfolio_analytics import book_in_base
        holdings = [{"symbol": p["symbol"], "market_value": p.get("market_value")} for p in book_in_base(None)["positions"]]
    try:
        stress = stress_tests(holdings, base) if holdings else {"scenarios": [], "note": "No holdings."}
    except Exception as e:                                                     # noqa: BLE001 — the pack still renders
        stress = {"scenarios": [], "note": f"Stress tests unavailable: {type(e).__name__}"}
    bench = None
    code = (fund_store.get_settings().get("benchmark") or "").upper()
    try:
        from api.calculations import benchmark as bm
        if code in bm.BENCHMARKS and in_m:
            br = bm.series(code, base)["returns"]
            first = in_m[0]["date"]
            prev = [r["date"] for r in nav if r["date"] < first]
            seg = br[(br.index > (prev[-1] if prev else first)) & (br.index <= in_m[-1]["date"])]
            b_ret = float((1 + seg).prod() - 1) if len(seg) else None
            bench = {"code": code, "label": bm.BENCHMARKS[code]["label"],
                     "month_return": round(b_ret * 100, 2) if b_ret is not None else None,
                     "active_return": round((month_ret - b_ret) * 100, 2) if b_ret is not None and month_ret is not None else None}
    except Exception:                                                          # noqa: BLE001 — shown as unavailable
        bench = None
    r2 = lambda v: round(v, 2) if v is not None else None
    return {
        "fund": st["fund_name"], "month": month, "currency": base, "stage": st["stage_label"],
        "label": gov.results_label(st["stage"], simulated=sim),
        "returns": {"month_return": r2(month_ret * 100) if month_ret is not None else None,
                    "cumulative_return": r2(cum_ret * 100) if cum_ret is not None else None,
                    "series_start": nav[0]["date"] if nav else None, "sessions_in_month": len(in_m),
                    "nav_start": nav_m[0]["nav"] if nav_m else None, "nav_end": nav_m[-1]["nav"] if nav_m else None,
                    "cash_flows": {d: v for d, v in flows.items() if m0 <= d < m1},
                    "trading_costs": {"commission": r2(costs_comm), "taxes": r2(costs_tax), "total": r2(costs_comm + costs_tax)},
                    "realised_pnl": r2(realised), "unrealised_pnl": r2(unreal_total) if unreal_total is not None else None,
                    "benchmark": bench, "unit": "% (returns), base currency (amounts)"},
        "risk": {"max_drawdown_to_date": r2(mdd * 100), "volatility_ann": r2(vol * 100) if vol is not None else None,
                 "gross": nav_m[-1].get("gross") if nav_m else None, "net": nav_m[-1].get("net") if nav_m else None,
                 "var95_1d": nav_m[-1].get("var95_1d") if nav_m else None,
                 "limit_exceptions": [{"ts": l["ts"], "text": l["rationale"]} for l in exceptions],
                 "incidents": [{"id": i["id"], "kind": i["kind"], "status": i["status"], "description": i["description"]} for i in incs],
                 "halts": [{"kind": h["kind"], "reason": h["reason"], "started": h["started_at"], "ended": h["ended_at"],
                            "test": bool(h["test"])} for h in halts],
                 "stress": stress},
        "attribution": {"by_sleeve": {k: {**{a: r2(b) for a, b in v.items()}, "unrealised_now": r2(unreal_by_book.get(k))}
                                      for k, v in (by_book or {k: {"realised": 0.0, "costs": 0.0, "fills": 0} for k in unreal_by_book}).items()},
                        "by_instrument": {k: {**{a: r2(b) for a, b in v.items()}, "unrealised_now": r2(unreal_by_sym.get(k))}
                                          for k, v in (by_sym or {k: {"realised": 0.0, "costs": 0.0, "fills": 0} for k in unreal_by_sym}).items()},
                        "by_regime": {k: {"days": v["days"], "return_pct": r2((v["return"] - 1) * 100)} for k, v in by_regime.items()},
                        "month_end_books": {"start": snap0["date"], "end": snap1["date"]},
                        "note": ("P&L = realised (this month's fills) + change in unrealised between the month-end position "
                                 "snapshots, in the base currency; before snapshots exist, unrealised is shown for the "
                                 "current month only. Regime = the model regime recorded with each day's NAV snapshot.")},
        "implementation": {"fills": len(filled),
                           "signal_to_fill_hours_median": r2(sorted(delays)[len(delays) // 2]) if delays else None,
                           "slippage_bps_avg": r2(sum(slip) / len(slip)) if slip else None,
                           "rejected_orders": len(rejected), "not_filled": len(not_filled),
                           "outages": [i for i in incs if i["kind"] in ("price_feed", "data_outage")],
                           "note": "Delay = pre-trade assessment (or order) → fill. Slippage = reference price → fill."},
        "research_changes": [{"ts": e["ts"], "model": f"#{e['model_id']} {e['name']}", "action": e["action"],
                              "gate": e.get("gate_to") or e.get("gate_from"), "by": e["user"], "note": e.get("note")} for e in events],
        "validation": {"reconciliations": len(recs), "clean": sum(1 for r in recs if r["ok"]),
                       "breaks": sum(len(json.loads(r["breaks"] or "[]")) for r in recs),
                       "incidents_signed_off": sum(1 for i in incs if i["status"] == "signed_off"),
                       "conventions": (f"Returns: daily, flow-adjusted (capital changes as cash flows), geometrically "
                                       f"linked, net of all booked costs, in {base}. NAV marked at the daily close. "
                                       "Positions reconciled to the fills ledger; no broker statement is connected.")},
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def scorecard() -> Dict[str, Any]:
    """The board-level scorecard: what the platform can measure, and what must be entered by the team."""
    from api import governance as gov, trade_lifecycle as tl
    gov.init_db()
    models = gov.list_models()
    approved = [m for m in models if gov.GATES.index(m["gate"]) >= 2 and m["status"] != "rejected"]
    rejected = [m for m in models if m["status"] == "rejected"]
    recs = gov.reconciliations(90)
    lc = tl.lifecycle(limit=500)["summary"]
    incs = gov.incidents()
    with _conn() as c:
        tabs = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        breaches = c.execute("SELECT COUNT(*) FROM decision_log WHERE action IN ('order_created','order_approved') AND "
                             "(rationale LIKE '%BLOCK%' OR rationale LIKE '%WARN%')").fetchone()[0] if "decision_log" in tabs else 0
    ms = gov.milestones()
    b = gov.budget()
    from api import fund_store
    nav = fund_store.nav_history()
    peak, mdd = 0.0, 0.0
    for r in nav:
        peak = max(peak, float(r["nav"] or 0))
        if peak:
            mdd = min(mdd, float(r["nav"]) / peak - 1)
    return {
        "research": {"models": len(models), "approved_g2_plus": len(approved), "rejected": len(rejected),
                     "approved_to_rejected": f"{len(approved)}:{len(rejected)}",
                     "out_of_sample_robust": sum(1 for m in approved if m.get("result_ref")),
                     "point_in_time_completeness": "enter at G1 (data approval evidence per model)"},
        "trading_and_risk": {"reconciliations_90d": len(recs),
                             "reconciliation_rate": round(sum(1 for r in recs if r["ok"]) / len(recs), 3) if recs else None,
                             "cost_vs_estimate_bps": (round(lc["avg_shortfall_bps"] - lc["avg_estimated_bps"], 2)
                                                      if lc["avg_shortfall_bps"] is not None and lc["avg_estimated_bps"] is not None else None),
                             "max_drawdown_pct": round(mdd * 100, 2), "limit_exceptions": breaches},
        "organisation": {"milestones": len(ms), "with_owner": sum(1 for m in ms if m.get("owner")),
                         "done": sum(1 for m in ms if m["status"] == "done"),
                         "signed_off": sum(1 for m in ms if m.get("signed_off_by")),
                         "incidents_open": sum(1 for i in incs if i["status"] != "signed_off"),
                         "kill_switch_tests": sum(1 for h in _halts() if h["test"]),
                         "budget": {"total": b["total_budget"], "spent": b["total_spent"], "variance": b["variance"]}},
        "data": {"sources": len(srcs := gov.data_sources()), "unreviewed": sum(1 for x in srcs if x["status"] == "unreviewed"),
                 "not_allowed_or_restricted": sum(1 for x in srcs if x["status"] in ("restricted", "not_allowed"))},
        "commercial": {"note": "Qualified diligence discussions, an independently verified record and committed eligible "
                               "seed capital are not tracked by the platform: record them in the milestones."},
        "label": gov.results_label(),
    }


def _halts() -> List[Dict[str, Any]]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM gov_halts")]


# ── track record and the monthly-pack archive ───────────────────────────────
def _archive_dir():
    from pathlib import Path
    from api import funds
    return Path(__file__).resolve().parents[1] / "data" / "processed" / "reports" / "monthly" / funds.current()


def track_record() -> Dict[str, Any]:
    """The one-page track record: monthly net returns (year × month), year totals and the summary statistics an
    allocator reads first, all from the fund's own flow-adjusted NAV record. Paper / simulated periods carry that label;
    nothing is backfilled or extrapolated, and fewer than 12 months is said, not annualised away.
    """
    from api import fund_store, governance as gov
    gov.init_db()
    st = gov.settings()
    nav = fund_store.nav_history()
    rets = _daily_returns(nav, _flows())
    months: Dict[str, float] = {}
    for r in rets:
        k = str(r["date"])[:7]
        months[k] = months.get(k, 1.0) * (1 + r["r"])
    monthly = {k: v - 1 for k, v in sorted(months.items())}
    grid: Dict[str, Dict[str, Any]] = {}
    for k, v in monthly.items():
        y = grid.setdefault(k[:4], {"months": {}, "year": 1.0})
        y["months"][k[5:7]] = round(v * 100, 2)
        y["year"] *= 1 + v
    years = [{"year": y, "months": g["months"], "total": round((g["year"] - 1) * 100, 2),
              "partial": len(g["months"]) < 12} for y, g in sorted(grid.items(), reverse=True)]
    vals = list(monthly.values())
    n = len(vals)
    cum = math.prod(1 + v for v in vals) - 1 if vals else None
    idx, peak, mdd = 1.0, 1.0, 0.0
    for r in rets:
        idx *= 1 + r["r"]
        peak = max(peak, idx)
        mdd = min(mdd, idx / peak - 1)
    stats: Dict[str, Any] = {"months": n, "cumulative_pct": round(cum * 100, 2) if cum is not None else None,
                             "max_drawdown_pct": round(mdd * 100, 2) if rets else None,
                             "positive_months_pct": round(100 * sum(v > 0 for v in vals) / n) if n else None,
                             "best_month_pct": round(max(vals) * 100, 2) if n else None,
                             "worst_month_pct": round(min(vals) * 100, 2) if n else None}
    if len(rets) >= 20:
        d = [r["r"] for r in rets]
        mu = sum(d) / len(d)
        sd = math.sqrt(sum((x - mu) ** 2 for x in d) / (len(d) - 1))
        stats["volatility_ann_pct"] = round(sd * math.sqrt(252) * 100, 2)
        stats["sharpe_ann"] = round(mu / sd * math.sqrt(252), 2) if sd > 0 else None      # excess over zero, not cash
    if n >= 12:
        stats["return_ann_pct"] = round(((1 + cum) ** (12 / n) - 1) * 100, 2)
    return {"fund": st["fund_name"], "currency": st["base_currency"], "stage": st["stage_label"],
            "label": gov.results_label(st["stage"]), "inception": nav[0]["date"] if nav else None,
            "as_of": nav[-1]["date"] if nav else None, "years": years, "stats": stats,
            "archived_packs": archived_months(),
            "notes": ["Net of all booked costs; daily NAV, flow-adjusted (capital changes are cash flows), geometrically linked.",
                      "Annualised figures appear only after 12 months of record; Sharpe is against zero, not cash.",
                      "Paper or simulated periods are labelled as such — they are not an audited track record.",
                      "Each month's internal pack is archived on the 1st, so past figures cannot drift as data are restated."]}


def archive_month(month: Optional[str] = None) -> Dict[str, Any]:
    """Freeze a month's pack (default: last month) to disk. An existing archive is not overwritten."""
    if month is None:
        t = date.today().replace(day=1)
        month = (date(t.year - (t.month == 1), (t.month - 2) % 12 + 1, 1)).strftime("%Y-%m")
    d = _archive_dir()
    path = d / f"{month}.json"
    if path.exists():
        return {"month": month, "archived": False, "reason": "already archived", "file": path.name}
    pack = monthly_report(month)
    d.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pack, default=str, indent=1))
    return {"month": month, "archived": True, "file": path.name}


def archived_months() -> List[str]:
    d = _archive_dir()
    return sorted((p.stem for p in d.glob("*.json")), reverse=True) if d.exists() else []


def archived_pack(month: str) -> Optional[Dict[str, Any]]:
    p = _archive_dir() / f"{month}.json"
    return json.loads(p.read_text()) if p.exists() else None
