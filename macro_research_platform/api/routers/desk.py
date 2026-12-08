"""
GET /api/v1/desk — the signed-in user's role desk: their action queue plus the handful of
numbers their job turns on (see api/calculations/desk.py for the routing rules).

Each block degrades independently: a failing source becomes {"available": false, ...}
instead of failing the whole desk.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request

from api.calculations.desk import PRIORITY_ORDER, ROLE_FOCUS, build_queue
from api import governance

logger = logging.getLogger(__name__)
router = APIRouter(tags=["desk"])


async def _safe(coro, label: str, timeout: float = 20.0):
    try:
        return await asyncio.wait_for(coro, timeout)
    except Exception as e:
        why = "timed out" if isinstance(e, asyncio.TimeoutError) else f"{type(e).__name__}: {e}"
        logger.warning("[desk] %s unavailable (%s)", label, why)
        return {"available": False, "reason": f"{label} unavailable ({why})"}


async def _fund_block() -> Dict[str, Any]:
    from api import fund_store, portfolio_store
    from api.calculations.fund import track_record
    from api.calculations.limits import merge_limits, evaluate_limits
    from api.routers.fund import _book_state
    settings = await asyncio.to_thread(fund_store.get_settings)
    raw = await asyncio.to_thread(portfolio_store.list_positions, None)
    state = await _book_state(raw, settings, include_liquidity=False)
    limits = evaluate_limits(state["metrics"], merge_limits(await asyncio.to_thread(fund_store.get_limit_overrides)))
    history = await asyncio.to_thread(fund_store.nav_history)
    from api.governance_reports import aligned_flows
    rec = track_record([h["nav"] for h in history], risk_free_annual=0.0,
                       flows=await asyncio.to_thread(aligned_flows, history))
    day_pnl = (history[-1]["nav"] - history[-2]["nav"]) if len(history) >= 2 else None
    top = sorted((l for l in limits["limits"] if l.get("utilization") is not None),
                 key=lambda l: -l["utilization"])[:5]
    # P&L by book: unrealized, and the latest session's move on today's holdings (qty × close change)
    from api.handlers.market_handler import _fetch_closes_literal
    syms = sorted({str(p["symbol"]).upper() for p in raw})
    closes = dict(zip(syms, await asyncio.gather(*[_fetch_closes_literal(s) for s in syms]))) if syms else {}
    books: Dict[str, Dict[str, Any]] = {}
    for p in state.get("positions") or raw:
        s = str(p["symbol"]).upper()
        b = books.setdefault(p.get("book") or "—", {"book": p.get("book") or "—", "positions": 0, "gross": 0.0,
                                                     "unrealized_pnl": 0.0, "day_pnl": 0.0})
        b["positions"] += 1
        b["gross"] += abs(p.get("market_value") or 0)
        b["unrealized_pnl"] += p.get("unrealized_pnl") or 0
        c = closes.get(s) or []
        if len(c) >= 2:
            b["day_pnl"] += float(p["quantity"]) * (c[-1] - c[-2])
    by_book = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in b.items()} for b in books.values()]

    def _strategies():
        out = []
        with portfolio_store._conn() as c:
            for name, table, col in (("Technical trader (paper)", "auto_nav", "equity"),
                                     ("Macro trader (paper)", "macro_trader_nav", "nav")):
                try:
                    rows = c.execute(f"SELECT date, {col} AS v FROM {table} ORDER BY date DESC LIMIT 2").fetchall()
                except Exception:
                    continue
                if rows:
                    out.append({"strategy": name, "as_of": rows[0]["date"], "nav": round(rows[0]["v"], 2),
                                "day_pnl": round(rows[0]["v"] - rows[1]["v"], 2) if len(rows) > 1 else None})
        return out
    strategies = await asyncio.to_thread(_strategies)
    return {"available": True, "fund_name": settings.get("fund_name"),
            "by_book": by_book, "by_strategy": strategies,
            "base_currency": settings.get("base_currency"), "nav": state["nav"],
            "unrealized_pnl": state["summary"].get("total_unrealized_pnl"),
            "realized_pnl": state["realized_pnl"], "last_day_pnl": day_pnl,
            "exposures": state["exposures"], "var95_1d_usd": state["var95_1d_usd"],
            "positions": len(raw),
            "limits": {"overall": limits["overall"], "breaches": limits["breaches"],
                       "warnings": limits["warnings"], "top_utilization": top},
            "track_record": {**{k: rec.get(k) for k in ("available", "observations", "total_return",
                                                       "annualized_vol", "sharpe", "max_drawdown", "ratio_note")},
                             "label": (governance.results_label(settings.get("stage"))
                                       if settings.get("governance") else "Track record")}}


async def _macro_block() -> Dict[str, Any]:
    from api.handlers.dashboard_handler import get_dashboard_data
    d = (await get_dashboard_data(mode="live")).model_dump()
    reg, rec, ens = d.get("regime") or {}, d.get("recession") or {}, d.get("ensemble") or {}
    model_regime, model_prob = None, None
    try:                                     # the systematic model's regime (cached; never blocks)
        from api.model.engine import _CACHE
        runs = [v[1] for v in _CACHE.values() if v[1].get("available")]
        if runs:
            latest = max(runs, key=lambda r: r["run_at"])
            model_regime = latest["regime"]["most_likely"]
            model_prob = latest["regime"]["probabilities"][model_regime]
    except Exception:
        pass
    return {"available": True, "regime": reg.get("current"), "regime_confidence": reg.get("confidenceScore"),
            "model_regime": model_regime, "model_regime_probability": model_prob,
            "regime_months": reg.get("duration"), "recession_probability": rec.get("probability"),
            "sahm": rec.get("sahmValue"), "ensemble_score": ens.get("score"),
            "conviction": ens.get("conviction"), "risk_budget": ens.get("riskBudget")}


def recession_models(macro: Dict[str, Any], cycle: Dict[str, Any], rates: Dict[str, Any]) -> Dict[str, Any]:
    """12-month US recession probability: the headline (the scored ensemble) and, separately, the single-indicator
    models it is built from or compared with. The range and median are of the single indicators only — the headline is
    not one vote among them (it combines them and carries its own out-of-sample record)."""
    rows = []

    def add(name, value, basis, role="single indicator"):
        if isinstance(value, (int, float)):
            rows.append({"model": name, "probability": round(float(value), 4), "basis": basis, "role": role})

    add("Headline", macro.get("recession_probability"),
        "term spread + credit + payrolls ensemble, recalibrated; scored out of sample", role="headline")
    add("Yield curve (10Y–3M)", ((rates.get("yieldCurves") or {}).get("US") or {}).get("recessionProb"),
        "single-indicator probit, Estrella & Mishkin (1998)")
    add("Near-term forward spread", (cycle.get("near_term_forward_spread") or {}).get("recession_probability_12m"),
        "single-indicator probit, Engstrom & Sharpe (2019)")
    add("Excess bond premium", (cycle.get("excess_bond_premium") or {}).get("fed_recession_probability_12m"),
        "Federal Reserve's own EBP model, Gilchrist & Zakrajšek (2012)")
    singles = sorted(r["probability"] for r in rows if r["role"] != "headline")
    if not rows:
        return {"models": []}
    out: Dict[str, Any] = {"models": rows,
                           "headline": next((r["probability"] for r in rows if r["role"] == "headline"), None)}
    if singles:
        mid = len(singles) // 2
        out.update(min=singles[0], max=singles[-1],
                   median=round(singles[mid] if len(singles) % 2 else (singles[mid - 1] + singles[mid]) / 2, 4))
    return out


@router.get("/api/v1/desk/account")
async def desk_account(request: Request):
    """The account bar (status dock): NAV, day and unrealized P&L, gross / net exposure as a share of NAV, positions
    and the limits state of the current fund — the slim always-on summary a broker platform keeps in view. Only the
    fund block, so it is cheap enough to poll; the full desk is /api/v1/desk.
    """
    from api.core.access import current_user
    if not current_user(request):
        raise HTTPException(401, "Authentication required")
    f = await _safe(_fund_block(), "fund")
    if not f.get("available"):
        return {"available": False, "reason": f.get("reason")}
    nav, ex = f.get("nav") or 0, f.get("exposures") or {}
    day = f.get("last_day_pnl")
    return {"available": True, "fund_name": f.get("fund_name"), "base_currency": f.get("base_currency"),
            "nav": nav, "day_pnl": day, "day_pnl_pct": round(day / (nav - day), 4) if day is not None and nav - day else None,
            # exposures are already fractions of NAV (the limits read them as % NAV)
            "unrealized_pnl": f.get("unrealized_pnl"), "gross_pct": ex.get("gross"), "net_pct": ex.get("net"),
            "positions": f.get("positions"), "limits": (f.get("limits") or {}).get("overall"),
            "as_of": datetime.now().isoformat(timespec="seconds")}


@router.get("/api/v1/desk")
async def desk(request: Request):
    """My Desk: your position's workspace, a prioritised work queue (approvals, limits, stale data, central-bank
    moves), the fund snapshot and the macro backdrop.
    """
    from api.core.access import current_user
    from api import blotter_store, portfolio_store
    from api.data_freshness import get_live_freshness
    from api.routers.fund import _order_view

    user = current_user(request)
    if not user:
        raise HTTPException(401, "Authentication required")
    role, username = user["role"], user["username"]

    async def _orders():
        await asyncio.to_thread(blotter_store.init_db)
        ideas = await asyncio.to_thread(portfolio_store.list_trade_ideas, None)
        return [_order_view(i) for i in ideas if i.get("side") and i.get("quantity")]

    async def _users():
        if role != "admin":
            return None
        from api.core import accounts
        return await asyncio.to_thread(accounts.list_users)

    async def _cb_moves():
        from api.routers.research import get_global_macro_v1
        return (await get_global_macro_v1()).get("recent_policy_moves", [])

    async def _cycle():
        from api.routers.research import get_cycle_risk_v1
        return await get_cycle_risk_v1()

    async def _rates():
        from api.routers.market import get_rates
        r = await get_rates()
        return r.model_dump() if hasattr(r, "model_dump") else r

    fund, macro, freshness, orders, users, cb, cyc, rates = await asyncio.gather(
        _safe(_fund_block(), "fund"), _safe(_macro_block(), "macro"),
        _safe(asyncio.to_thread(get_live_freshness), "data freshness"),
        _safe(_orders(), "orders"), _safe(_users(), "users"), _safe(_cb_moves(), "global macro"),
        _safe(_cycle(), "cycle risk", timeout=60.0), _safe(_rates(), "rates"))
    # Every recession model the platform runs, side by side, so the four numbers shown on
    # different panels read as one view with a range rather than as contradictions.
    if macro.get("available"):
        macro["recession_models"] = recession_models(macro, cyc if isinstance(cyc, dict) else {},
                                                     rates if isinstance(rates, dict) else {})
    order_list = orders if isinstance(orders, list) else []
    queue = build_queue(role, username, orders=order_list,
                        limits=fund.get("limits") if fund.get("available") else None,
                        freshness=freshness if freshness.get("available") else None,
                        users=users if isinstance(users, list) else None,
                        cb_moves=cb if isinstance(cb, list) else None,
                        cycle=cyc if isinstance(cyc, dict) and "turbulence" in cyc else None)
    idea_items = []
    try:                                   # new system stock ideas today → queue item
        from api import stock_ideas as si
        ideas = si.latest()
        if ideas and ideas.get("date") == date.today().isoformat() and (ideas.get("changes") or {}).get("new") \
                and role in ("pm", "analyst", "quant", "admin"):
            new = ideas["changes"]["new"]
            idea_items.append({"priority": "medium", "kind": "ideas", "target": "stock-ideas", "ref": new,
                               "title": f"{len(new)} new buy idea{'s' if len(new) > 1 else ''}: {', '.join(new[:5])}{'…' if len(new) > 5 else ''}",
                               "detail": "Global screen (DM + EM + frontier) → full entry model; see Stock Ideas"})
    except Exception as e:
        logger.debug("[desk] stock ideas unavailable: %s", e)
    queue = sorted(queue + idea_items, key=lambda i: PRIORITY_ORDER.get(i.get("priority"), 9))
    counts: Dict[str, int] = {}
    for o in order_list:
        counts[o.get("state") or "?"] = counts.get(o.get("state") or "?", 0) + 1

    data = {"available": False}
    if freshness.get("available"):
        data = {"available": True, "score_pct": freshness.get("score_pct"),
                "categories": freshness.get("categories"), "unknown": freshness.get("unknown"),
                "prints": [{k: s.get(k) for k in ("metric", "name", "series_id", "latest_value", "unit",
                                                   "last_observation_date", "frequency", "status",
                                                   "state", "next_expected_release", "category",
                                                   "value_date", "note")}
                           for s in freshness.get("series", [])]}
    return {"user": {"username": username, "role": role},
            "focus": ({"title": user["position"]["title"], "panels": user["position"]["panels"],
                       "tier": user["position"]["tier"], "position": user["position"]["key"]}
                      if user.get("position") else ROLE_FOCUS.get(role, ROLE_FOCUS["analyst"])),
            "queue": queue, "fund": fund, "macro": macro, "data": data,
            "orders": {"by_state": counts, "available": isinstance(orders, list)},
            "as_of": datetime.now().isoformat()}
