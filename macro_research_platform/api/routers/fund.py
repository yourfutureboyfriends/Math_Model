"""
Hedge-fund layer endpoints: fund NAV & track record, risk limits with pre-trade
compliance, and the regime rebalance engine (target portfolio -> staged orders).

Math lives in api/calculations/{fund,limits,rebalance}.py (pure, tested); persistence in
api/fund_store.py. Pricing / VaR / liquidity reuse the existing portfolio helpers.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import asyncio
import logging
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from api import execution, fund_store, governance, liquidity
from api import regime_data
from api.routers import book
from api.routers import book as book_router
from api.core import web

logger = logging.getLogger(__name__)
router = APIRouter(tags=["fund"])


def _m():
    """api.main, imported lazily (it includes this router)."""
    from api import main
    return main


async def _thread(fn, *a):
    return await asyncio.to_thread(fn, *a)


async def _risk_free(settings: Dict[str, Any]) -> Optional[float]:
    if settings.get("risk_free_rate") is not None:
        return float(settings["risk_free_rate"])
    from api.handlers.macro_inputs import load_macro_inputs
    rf = (await load_macro_inputs())["dgs3mo"].latest
    return rf / 100.0 if rf is not None else None


async def _factor_dollar_exposures(positions: List[Dict[str, Any]]) -> Dict[str, float]:
    """$ exposure per factor = Σ market_value_i × beta_i,f (OLS betas on the long-short
    factor set, ~1y of daily returns). Positions without enough history are skipped."""
    from api.calculations.factor_model import (
        FACTOR_TICKERS, build_factor_returns, estimate_factor_loadings, returns_from_closes)
    from api.handlers.market_handler import _fetch_dated_closes_literal

    priced = [p for p in positions if isinstance(p.get("market_value"), (int, float))]
    if not priced:
        return {}
    tick = {t: await _fetch_dated_closes_literal(t) for t in FACTOR_TICKERS}
    common = None
    for d in tick.values():
        common = set(d) if common is None else common & set(d)
    common = sorted(common or [])
    out: Dict[str, float] = {}
    for p in priced:
        d = await _fetch_dated_closes_literal(str(p["symbol"]).upper())
        dates = [x for x in common if x in d]
        if len(dates) < 61:
            continue
        fac = build_factor_returns({t: returns_from_closes([tick[t][x] for x in dates]) for t in FACTOR_TICKERS})
        betas = estimate_factor_loadings(returns_from_closes([d[x] for x in dates]), fac)
        for f, b in betas.items():
            out[f] = out.get(f, 0.0) + p["market_value"] * b
    return out


async def _book_state(raw: List[Dict[str, Any]], settings: Dict[str, Any],
                      include_liquidity: bool = True, include_factors: bool = True) -> Dict[str, Any]:
    """NAV, cash, exposures and every limit metric for a (possibly hypothetical) set of positions."""
    from api import fund_store, blotter_store
    from api.calculations.fund import compute_nav, exposures_pct_nav, drawdown_from_peak
    from api.calculations.blotter import blotter_totals, cash_balance

    enriched = await book._enrich_positions(raw) if raw else {"positions": [], "summary": {}}
    summary = enriched.get("summary") or {}
    totals = blotter_totals(await _thread(blotter_store.list_trades))
    realized = totals["realized_pnl"] + float(settings.get("realized_pnl") or 0.0)  # + manual adj.
    nav = compute_nav(settings["capital"], summary.get("total_unrealized_pnl", 0.0),
                      realized - totals["commissions"])
    # cost basis in the base currency at the rate paid (enriched); raw rows only when nothing could be priced
    cash = cash_balance(settings["capital"], enriched.get("positions") or raw, realized, totals["commissions"])
    exp = exposures_pct_nav(summary, nav)

    positions = enriched.get("positions", [])
    by_symbol: Dict[str, float] = {}
    by_class: Dict[str, float] = {}
    for p in positions:
        mv = p.get("market_value")
        if isinstance(mv, (int, float)):
            # Net per symbol across rows/books, so one name split over rows can't dodge the limit.
            s = str(p["symbol"]).upper()
            by_symbol[s] = by_symbol.get(s, 0.0) + mv
            c = p.get("asset_class") or "Unassigned"
            by_class[c] = by_class.get(c, 0.0) + abs(mv)
    mvs = sorted((abs(v) for v in by_symbol.values()), reverse=True)

    risk = await book._risk_snapshot(raw) if raw else {"var_available": False}
    var95 = risk.get("var_95_1d") if risk.get("var_available") else None

    history = await _thread(fund_store.nav_history)
    try:                                             # drawdown of the time-weighted index (capital flows removed)
        from api.calculations.fund import twr_index
        from api.governance_reports import aligned_flows
        idx = twr_index([h["nav"] for h in history] + [nav],
                        await _thread(aligned_flows, history, [date.today().isoformat() + "T"]))
        dd = drawdown_from_peak(idx)
    except Exception:                                                          # noqa: BLE001 — fall back to raw NAV
        dd = drawdown_from_peak([h["nav"] for h in history] + [nav])

    liq_days = None
    if include_liquidity and raw:
        try:
            liq = await asyncio.wait_for(book.risk_liquidity_v1(None), timeout=20)
            vals = [r["days_to_liquidate"] for r in liq.get("positions", []) if r.get("days_to_liquidate") is not None]
            liq_days = max(vals) if vals else None
        except Exception as e:
            logger.warning(f"[fund] liquidity check unavailable: {e}")

    factor_usd: Dict[str, float] = {}
    if include_factors and positions:
        try:
            factor_usd = await asyncio.wait_for(_factor_dollar_exposures(positions), timeout=30)
        except Exception as e:
            logger.warning(f"[fund] factor exposure unavailable: {e}")

    def _pct(v):
        return (abs(v) / nav) if (v is not None and nav) else None

    metrics = {
        "gross_exposure": exp["gross"],
        "net_exposure_abs": abs(exp["net"]) if exp["net"] is not None else None,
        "single_name": (mvs[0] / nav) if mvs and nav else (0.0 if nav else None),
        "top5": (sum(mvs[:5]) / nav) if nav else None,
        "var95_1d": (var95 / nav) if var95 is not None and nav else None,
        "drawdown": abs(dd) if dd is not None else None,
        "liquidity_days": liq_days,
        "equity_beta_abs": _pct(factor_usd.get("equity")) if factor_usd else (0.0 if not positions else None),
        "rates_beta_abs": _pct(factor_usd.get("rates")) if factor_usd else (0.0 if not positions else None),
        "asset_class_max": (max(by_class.values()) / nav) if by_class and nav else (0.0 if nav else None),
    }
    return {"nav": nav, "cash": cash, "realized_pnl": round(realized, 2),
            "commissions": totals["commissions"], "summary": summary, "exposures": exp,
            "metrics": metrics, "var95_1d_usd": var95, "positions": positions,
            "factor_exposure_usd": {k: round(v, 2) for k, v in factor_usd.items()}}


# ── Fund settings & NAV ──────────────────────────────────────────────────────
class FundSettingsIn(BaseModel):
    """Fund settings to change: name, capital, base currency, benchmark, costs, mandate, governance, stage, risk
    policy, brand.
    """
    fund_name: Optional[str] = None
    capital: Optional[float] = None
    base_currency: Optional[str] = None
    inception_date: Optional[str] = None
    vol_target: Optional[float] = None
    risk_free_rate: Optional[float] = None
    realized_pnl: Optional[float] = None
    cost_bps: Optional[float] = None
    min_trade_pct: Optional[float] = None
    benchmark: Optional[str] = None          # BIFS | MSCI_WORLD | SPY (api/calculations/benchmark.py)
    mandate: Optional[Dict[str, Any]] = None  # long_only, developed_markets_only, max_position_pct, max_sector_pct,
                                              # min_cash_pct, max_participation, max_days_to_execute, fx_conversion_bps
    governance: Optional[bool] = None
    stage: Optional[str] = None               # research | prop_live | seed_readiness | fund
    require_approved_model: Optional[bool] = None
    risk_policy: Optional[Dict[str, Any]] = None
    capital_basis: Optional[str] = None
    mandate_text: Optional[str] = None
    brand: Optional[Dict[str, Any]] = None


@router.get("/api/v1/fund/settings")
async def fund_settings():
    """The current fund's settings."""
    from api import fund_store
    return await _thread(fund_store.get_settings)


@router.put("/api/v1/fund/settings")
async def update_fund_settings(body: FundSettingsIn, request: Request):
    """Change the fund's settings (risk role and the fund_settings capability); validated, audit-logged. Changing the
    base currency starts a new NAV series.
    """
    from api import fund_store, audit_store
    from api.core.access import require_roles
    require_roles(request, {"risk"})
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    web.require(request, "fund_settings")
    if "capital" in changes and changes["capital"] <= 0:
        raise HTTPException(400, "capital must be positive")
    if "vol_target" in changes and not (0 < changes["vol_target"] <= 1):
        raise HTTPException(400, "vol_target must be in (0, 1]")
    if "benchmark" in changes:
        from api.calculations.benchmark import BENCHMARKS
        changes["benchmark"] = changes["benchmark"].upper()
        if changes["benchmark"] not in BENCHMARKS:
            raise HTTPException(400, f"benchmark must be one of {', '.join(BENCHMARKS)}")
    if "mandate" in changes:
        from api.handlers.pretrade_feasibility import DEFAULT_MANDATE
        bad = [k for k in changes["mandate"] if k not in DEFAULT_MANDATE]
        if bad:
            raise HTTPException(400, f"unknown mandate keys: {', '.join(bad)}")
        for k, v in changes["mandate"].items():
            if isinstance(DEFAULT_MANDATE[k], bool):
                changes["mandate"][k] = bool(v)
            elif not isinstance(v, (int, float)) or v < 0:
                raise HTTPException(400, f"mandate.{k} must be a non-negative number")
        current = (await _thread(fund_store.get_settings)).get("mandate") or {}
        changes["mandate"] = {**DEFAULT_MANDATE, **current, **changes["mandate"]}
    if "stage" in changes:
        from api.governance import STAGES
        if changes["stage"] not in STAGES:
            raise HTTPException(400, f"stage must be one of {', '.join(STAGES)}")
    if "risk_policy" in changes:
        from api.governance import DEFAULT_RISK_POLICY
        bad = [k for k in changes["risk_policy"] if k not in DEFAULT_RISK_POLICY]
        if bad:
            raise HTTPException(400, f"unknown risk_policy keys: {', '.join(bad)}")
        for k, v in changes["risk_policy"].items():
            if isinstance(DEFAULT_RISK_POLICY[k], bool):
                changes["risk_policy"][k] = bool(v)
            elif not isinstance(v, (int, float)) or v < 0:
                raise HTTPException(400, f"risk_policy.{k} must be a non-negative number")
        current = (await _thread(fund_store.get_settings)).get("risk_policy") or {}
        changes["risk_policy"] = {**current, **changes["risk_policy"]}
    if "brand" in changes:                            # colours as "R G B" channels or #hex; short texts
        import re as _re
        clean = {}
        for k, v in changes["brand"].items():
            if k in ("accent_dark", "accent_light", "bg_dark", "surface_dark", "secondary", "band"):
                v = str(v).strip()
                if _re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                    v = " ".join(str(int(v[i:i + 2], 16)) for i in (1, 3, 5))
                if not _re.fullmatch(r"\d{1,3} \d{1,3} \d{1,3}", v) or any(int(x) > 255 for x in v.split()):
                    raise HTTPException(400, f"brand.{k} must be #RRGGBB or 'R G B'")
                clean[k] = v
            elif k in ("tagline", "short_name"):
                clean[k] = str(v)[:60]
            elif k == "mark_fill" and v in ("gradient", "text"):
                clean[k] = v
            elif k == "word_height" and isinstance(v, (int, float)) and 6 <= v <= 24:
                clean[k] = int(v)
            else:
                raise HTTPException(400, f"unknown brand key: {k}")
        changes["brand"] = clean
    for k in ("capital_basis", "mandate_text"):
        if k in changes:
            changes[k] = str(changes[k])[:20000]
    if "base_currency" in changes:
        changes["base_currency"] = changes["base_currency"].upper()
        if changes["base_currency"] not in ("USD", "GBP", "EUR", "JPY", "CHF", "CAD", "AUD", "HKD", "SGD", "SEK", "NOK", "DKK"):
            raise HTTPException(400, "base_currency must be a major ISO currency code (e.g. GBP)")
    before = await _thread(fund_store.get_settings)
    after = await _thread(fund_store.update_settings, changes)
    await _thread(lambda: audit_store.add_decision(
        "fund_settings_update", f"Fund settings changed: {sorted(changes)}",
        user=web.username(request), target="fund", before_state=before, after_state=after))
    if (before.get("base_currency") or "USD") != (after.get("base_currency") or "USD"):
        runs = await _thread(fund_store.nav_series)
        if runs:                                       # the old record stays, in its own currency; a new series starts
            return {**after, "nav_series": runs,
                    "nav_note": (f"The NAV record so far is in {before.get('base_currency') or 'USD'} and is kept as it "
                                 f"is; a new {after['base_currency']} series starts with the next snapshot.")}
    return after


@router.get("/api/v1/fund/overview")
async def fund_overview():
    """NAV, exposures as % NAV, risk-limit status, and the recorded track record
    (plus a clearly-labelled pro-forma path for context)."""
    from api import fund_store, portfolio_store
    from api.calculations.fund import track_record, proforma_nav
    from api.calculations.limits import merge_limits, evaluate_limits
    from api.handlers.market_handler import _fetch_dated_closes_literal

    settings = await _thread(fund_store.get_settings)
    raw = await _thread(portfolio_store.list_positions, None)
    state = await _book_state(raw, settings)
    limits = merge_limits(await _thread(fund_store.get_limit_overrides))
    rf = await _risk_free(settings)

    history = await _thread(fund_store.nav_history)
    # NAV does not accrue interest on uninvested cash, so its P&L is already a return in
    # excess of cash; subtracting the T-bill rate again would penalize idle capital twice.
    from api.governance_reports import aligned_flows
    record = track_record([h["nav"] for h in history], risk_free_annual=0.0,
                          flows=await _thread(aligned_flows, history))

    mv_by_sym: Dict[str, float] = {}
    for p in state["positions"]:
        if isinstance(p.get("market_value"), (int, float)):
            s = str(p["symbol"]).upper()
            mv_by_sym[s] = mv_by_sym.get(s, 0.0) + p["market_value"]
    dated = {s: await _fetch_dated_closes_literal(s) for s in mv_by_sym}
    pf = proforma_nav(state["nav"], mv_by_sym, dated)
    pf_stats = track_record(pf.get("nav", []), risk_free_annual=0.0) if pf else {"available": False}

    return {
        "fund": {**{k: settings[k] for k in ("fund_name", "capital", "base_currency", "inception_date",
                                            "vol_target", "realized_pnl")}, "capital_basis": settings.get("capital_basis")},
        "nav": state["nav"],
        "cash": state["cash"],
        "realized_pnl": state["realized_pnl"],
        "commissions": state["commissions"],
        "factor_exposure_usd": state["factor_exposure_usd"],
        "unrealized_pnl": state["summary"].get("total_unrealized_pnl"),
        "exposures": state["exposures"],
        "var95_1d_usd": state["var95_1d_usd"],
        "risk_free_rate": rf,
        "limits": evaluate_limits(state["metrics"], limits),
        "track_record": {**record, "history": history[-260:],
                         "label": (governance.results_label(settings.get("stage"))
                                   if settings.get("governance") else "Track record"),
                         "basis": "recorded daily NAV snapshots; NAV excludes interest on idle "
                                  "cash, so Sharpe/Sortino are already excess-of-cash"},
        "proforma": {**pf, "stats": pf_stats,
                     "basis": "HYPOTHETICAL — today's positions held constant over the past year; "
                              "not the fund's actual track record"},
        "as_of": datetime.now().isoformat(),
    }


async def take_nav_snapshot() -> Dict[str, Any]:
    """Record today's NAV (idempotent per day). Also called by the daily scheduler."""
    from api import fund_store, portfolio_store
    settings = await _thread(fund_store.get_settings)
    raw = await _thread(portfolio_store.list_positions, None)
    state = await _book_state(raw, settings, include_liquidity=False)
    regime = None
    try:
        from api.handlers.dashboard_handler import get_dashboard_data
        regime = (await get_dashboard_data(mode="live")).regime.current
    except Exception:
        pass
    if not settings.get("inception_date"):
        await _thread(fund_store.update_settings, {"inception_date": date.today().isoformat()})
    try:                                             # the day's book, for month-end attribution
        await _thread(fund_store.record_positions, date.today().isoformat(), state.get("positions") or [],
                      settings.get("base_currency") or "USD")
    except Exception as e:                                                     # noqa: BLE001 — never lose the NAV
        logger.warning(f"[fund] position snapshot failed: {e}")
    if settings.get("governance"):                   # each model's P&L, high-water mark and drawdown control
        try:
            from api import governance as gov
            await _thread(gov.record_model_pnl)
        except Exception as e:                                                 # noqa: BLE001 — never lose the NAV
            logger.warning(f"[fund] model P&L record failed: {e}")
    row = await _thread(fund_store.record_nav, {
        "date": date.today().isoformat(), "nav": state["nav"],
        "gross": state["exposures"]["gross"], "net": state["exposures"]["net"],
        "unrealized_pnl": state["summary"].get("total_unrealized_pnl"),
        "realized_pnl": state["realized_pnl"],
        "var95_1d": state["var95_1d_usd"], "regime": regime, "positions": len(raw),
    })
    try:                                             # the prices behind it: missing, stale, implausible jumps
        row["pricing_exceptions"] = len(await _pricing_check(state.get("positions") or [], date.today().isoformat()))
    except Exception as e:                                                     # noqa: BLE001 — never lose the NAV
        logger.warning(f"[fund] pricing checks failed: {e}")
    return row


async def _pricing_check(positions: List[Dict[str, Any]], day: str) -> List[Dict[str, Any]]:
    """Run the price checks (api/pricing_checks.py) on the day's positions and store what they find."""
    from api import pricing_checks as pc
    from api.handlers.market_handler import _fetch_closes_literal
    syms = sorted({str(p.get("symbol") or "").upper() for p in positions if p.get("symbol")})
    closes = dict(zip(syms, await asyncio.gather(*[_fetch_closes_literal(s) for s in syms]))) if syms else {}
    last = {s: await _thread(_last_bar_date, s) for s in syms}
    found = await _thread(lambda: pc.check(positions, lambda s: closes.get(s) or [], lambda s: last.get(s)))
    await _thread(pc.record, day, found)
    return [e for e in await _thread(pc.listing, day, True)]


class PriceProposalIn(BaseModel):
    price: float = Field(..., gt=0)
    source: str = Field(..., max_length=300)
    reason: str = Field(..., max_length=1000)


class PriceNoteIn(BaseModel):
    note: str = Field(..., max_length=1000)


@router.get("/api/v1/fund/pricing")
async def pricing_exceptions(request: Request, day: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), open_only: bool = False):
    """The NAV's pricing exceptions (all days, one day, or only the open ones) and the NAV corrections made."""
    from api import pricing_checks as pc
    from api.core.access import require_roles
    require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})
    return {"exceptions": await _thread(pc.listing, day, open_only), "adjustments": await _thread(pc.adjustments, day),
            "rules": {"jump_floor": pc.JUMP_FLOOR, "jump_sigmas": pc.JUMP_SIGMAS, "stale_business_days": pc.STALE_BDAYS}}


@router.post("/api/v1/fund/pricing/run")
async def pricing_run(request: Request):
    """Check today's prices now (the daily NAV snapshot does this too)."""
    from api import portfolio_store
    from api.core.access import require_roles
    require_roles(request, {"pm", "risk"})
    raw = await _thread(portfolio_store.list_positions, None)
    enriched = await book_router._enrich_positions(raw) if raw else {"positions": []}
    found = await _pricing_check(enriched.get("positions") or [], date.today().isoformat())
    return {"open": found}


async def _pricing_act(request: Request, roles, fn, *a):
    from api import audit_store, pricing_checks as pc
    from api.core.access import require_roles
    u = require_roles(request, roles)
    try:
        r = await _thread(fn, *a, u["username"])
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    await _thread(lambda: audit_store.add_decision(f"pricing_{r['status']}", f"{r['symbol']} {r['date']} ({r['kind']}): {r['status']}"
                                                   + (f" at {r['proposed_price']}" if r.get("proposed_price") else "")
                                                   + (f"; NAV corrected by {r['nav_adjustment']:+,.2f}" if r.get("nav_adjustment") else ""),
                                                   user=u["username"], target=f"pricing:{r['id']}", after_state=r))
    return r


@router.post("/api/v1/fund/pricing/{eid}/accept")
async def pricing_accept(request: Request, eid: int, body: PriceNoteIn):
    from api import pricing_checks as pc
    return await _pricing_act(request, {"risk"}, lambda i, n, by: pc.accept(i, by, n), eid, body.note)


@router.post("/api/v1/fund/pricing/{eid}/propose")
async def pricing_propose(request: Request, eid: int, body: PriceProposalIn):
    from api import pricing_checks as pc
    return await _pricing_act(request, {"pm", "risk"}, lambda i, p, s, r, by: pc.propose(i, p, s, r, by), eid, body.price, body.source, body.reason)


@router.post("/api/v1/fund/pricing/{eid}/approve")
async def pricing_approve(request: Request, eid: int):
    from api import pricing_checks as pc
    return await _pricing_act(request, {"risk"}, lambda i, by: pc.approve(i, by), eid)


@router.post("/api/v1/fund/snapshot")
async def fund_snapshot():
    """Record today's NAV snapshot now (normally taken after the US close)."""
    return {"recorded": await take_nav_snapshot()}


@router.get("/api/v1/fund/nav-series")
async def fund_nav_series():
    """The NAV record's runs by currency (a change of base currency starts a new series; the old one is kept)."""
    from api import fund_store
    return {"series": await _thread(fund_store.nav_series),
            "history_all": await _thread(lambda: fund_store.nav_history(currency=None))}


# ── Risk limits & pre-trade compliance ───────────────────────────────────────
class LimitIn(BaseModel):
    """A limit's soft (warn) and hard (block) thresholds."""
    soft: float
    hard: float


@router.get("/api/v1/risk/limits")
async def risk_limits():
    """The fund's risk limits with current values and status."""
    from api import fund_store, portfolio_store
    from api.calculations.limits import merge_limits, evaluate_limits
    settings = await _thread(fund_store.get_settings)
    raw = await _thread(portfolio_store.list_positions, None)
    state = await _book_state(raw, settings)
    limits = merge_limits(await _thread(fund_store.get_limit_overrides))
    from api.calculations.limits import book_limit_sets, book_metrics, flatten_book_limits
    by_book = book_metrics(state.get("positions") or [], state["nav"])
    bm, bl = flatten_book_limits(by_book, book_limit_sets(await _thread(fund_store.get_book_limits)))
    ev = evaluate_limits({**state["metrics"], **bm}, {**limits, **bl})
    for r in ev["limits"]:                                       # which rows are a book's, for the UI
        if r["metric"].startswith("book:"):
            r["book"] = r["metric"].split(":", 2)[1]
    ev["books"] = {b: {k: (round(v, 4) if v is not None else None) for k, v in m.items()} for b, m in by_book.items()}
    from api import limit_monitor
    try:
        await _thread(limit_monitor.observe, ev, state["nav"], "risk_limits_read")
    except Exception as e:                                         # noqa: BLE001 — the read still answers
        logger.warning(f"[fund] limit history not recorded: {e}")
    return {"nav": state["nav"], **ev, "as_of": datetime.now().isoformat(),
            "data_window": "positions as of now; VaR from the risk snapshot's history window; drawdown from the NAV "
                           "history (time-weighted)"}


@router.get("/api/v1/risk/limits/history")
async def risk_limit_history(limit: int = 200, metric: Optional[str] = None):
    """Append-only history of limit status transitions (OK / WARN / BREACH / N/A), newest first."""
    from api import limit_monitor
    return {"events": await _thread(limit_monitor.history, max(1, min(limit, 1000)), metric)}


class LimitAckIn(BaseModel):
    """An acknowledgement note for a limit event."""
    note: Optional[str] = None


@router.post("/api/v1/risk/limits/events/{event_id}/ack")
async def ack_limit_event(event_id: int, body: LimitAckIn, request: Request):
    """Acknowledge a limit event (risk role; once; audit-logged)."""
    from api import audit_store, limit_monitor
    from api.core.access import require_roles
    user = require_roles(request, {"risk"})["username"]
    try:
        row = await _thread(limit_monitor.acknowledge, event_id, user, body.note)
    except ValueError as e:
        raise HTTPException(409, str(e))
    if not row:
        raise HTTPException(404, "limit event not found")
    await _thread(lambda: audit_store.add_decision("risk_limit_ack", f"Acknowledged {row['label']} {row['to_status']}",
                                                   user=user, target=f"limit_event:{event_id}", after_state=row))
    return row


@router.put("/api/v1/risk/limits")
async def update_risk_limits(body: Dict[str, LimitIn], request: Request):
    """Change risk limits (soft ≤ hard; audit-logged)."""
    from api import fund_store, audit_store
    from api.core.access import require_roles
    require_roles(request, {"risk"})
    from api.calculations.limits import DEFAULT_LIMITS, merge_limits
    unknown = [k for k in body if k not in DEFAULT_LIMITS]
    if unknown:
        raise HTTPException(400, f"unknown limit(s): {unknown}")
    for k, v in body.items():
        if v.soft < 0 or v.hard < 0 or v.soft > v.hard:
            raise HTTPException(400, f"{k}: need 0 <= soft <= hard")
    before = merge_limits(await _thread(fund_store.get_limit_overrides))
    await _thread(fund_store.set_limit_overrides, {k: v.model_dump() for k, v in body.items()})
    after = merge_limits(await _thread(fund_store.get_limit_overrides))
    await _thread(lambda: audit_store.add_decision(
        "risk_limits_update", f"Risk limits changed: {sorted(body)}",
        user=web.username(request), target="risk_limits", before_state=before, after_state=after))
    return after


@router.get("/api/v1/risk/book-limits")
async def get_book_limits():
    """Per-book limits as set, the books that hold positions, and the metrics a book can be limited on."""
    from api import fund_store, portfolio_store
    from api.calculations.limits import BOOK_METRICS, DEFAULT_LIMITS
    return {"limits": await _thread(fund_store.get_book_limits), "books": await _thread(portfolio_store.list_books),
            "metrics": {m: {"label": DEFAULT_LIMITS[m]["label"], "unit": DEFAULT_LIMITS[m]["unit"]} for m in BOOK_METRICS},
            "basis": "Each book's exposure as a fraction of the fund's NAV."}


@router.put("/api/v1/risk/book-limits/{book:path}")
async def put_book_limits(book: str, body: Dict[str, LimitIn], request: Request):
    """Replace one book's limits (risk role; audit-logged). An empty body removes them."""
    from api import audit_store, fund_store
    from api.calculations.limits import BOOK_METRICS
    from api.core.access import require_roles
    require_roles(request, {"risk"})
    name = book.strip()
    if not name or len(name) > 60:
        raise HTTPException(400, "A book name is 1–60 characters.")
    unknown = [k for k in body if k not in BOOK_METRICS]
    if unknown:
        raise HTTPException(400, f"A book can be limited on {', '.join(BOOK_METRICS)}; not {unknown}")
    for k, v in body.items():
        if v.soft < 0 or v.hard < 0 or v.soft > v.hard:
            raise HTTPException(400, f"{k}: need 0 <= soft <= hard")
    before = (await _thread(fund_store.get_book_limits)).get(name, {})
    await _thread(fund_store.set_book_limits, name, {k: v.model_dump() for k, v in body.items()})
    after = (await _thread(fund_store.get_book_limits)).get(name, {})
    await _thread(lambda: audit_store.add_decision(
        "book_limits_update", f"Limits for book {name} {'changed' if after else 'removed'}",
        user=web.username(request), target=f"book_limits:{name}", before_state=before, after_state=after))
    return {"book": name, "limits": after}


@router.get("/api/v1/fund/pnl-explain")
async def fund_pnl_explain(request: Request):
    """Today's P&L explained: by position, book, asset class and sector, split into market, sector, specific and FX
    (signed-in members of the fund). Refresh through the day; prices are the platform's live quotes."""
    from api import fund_store, pnl_explain, portfolio_store
    from api.core.access import require_roles
    require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})
    raw = await _thread(portfolio_store.list_positions, None)
    enriched = await book._enrich_positions(raw) if raw else {"positions": []}
    settings = await _thread(fund_store.get_settings)
    base = (settings.get("base_currency") or "USD").upper()
    hist = await _thread(fund_store.nav_history)
    nav = hist[-1]["nav"] if hist else None
    if not nav:
        mv = [abs(p["market_value"]) for p in enriched.get("positions") or [] if isinstance(p.get("market_value"), (int, float))]
        nav = settings.get("capital") or (sum(mv) if mv else None)
    out = await asyncio.wait_for(asyncio.to_thread(pnl_explain.explain, enriched.get("positions") or [], base, nav), timeout=240)
    out["nav_basis"] = "last recorded NAV" if hist else "fund capital (no NAV recorded yet)"
    return out


@router.get("/api/v1/risk/factor-model")
async def risk_factor_model(request: Request, book: Optional[str] = Query(None, max_length=60)):
    """Factor risk model of this fund's book (or one book): forecast volatility and VaR split into factor and stock-
    specific risk, each factor's and each position's share of risk, factor stress tests, factor correlations and a
    check of the forecast against realised P&L (signed-in members of the fund)."""
    from api import factor_risk_model, fund_store, portfolio_store
    from api.core.access import require_roles
    require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})
    raw = await _thread(portfolio_store.list_positions, book)
    enriched = await book_router._enrich_positions(raw) if raw else {"positions": []}
    hist = await _thread(fund_store.nav_history)
    settings = await _thread(fund_store.get_settings)
    nav = (hist[-1]["nav"] if hist else None) or settings.get("capital")
    out = await asyncio.wait_for(asyncio.to_thread(factor_risk_model.run, enriched.get("positions") or [], nav), timeout=300)
    out["book"] = book or "Firm"
    out["base_currency"] = (settings.get("base_currency") or "USD").upper()
    return out


@router.get("/api/v1/fund/catalysts")
async def fund_catalysts(request: Request, days: int = Query(45, ge=7, le=120)):
    """Catalyst calendar for this fund's book: each holding's next earnings (with the options-implied move and the money
    at stake), ex-dividend dates, the dated catalysts in its pitches, and this week's US releases and FOMC decisions."""
    from api import fund_store, holdings_calendar, pitches, portfolio_store
    from api.core.access import require_roles
    require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})
    raw = await _thread(portfolio_store.list_positions, None)
    enriched = await book_router._enrich_positions(raw) if raw else {"positions": []}
    hist = await _thread(fund_store.nav_history)
    settings = await _thread(fund_store.get_settings)
    nav = (hist[-1]["nav"] if hist else None) or settings.get("capital")
    rows = [p for p in await _thread(pitches.list_pitches) if p["status"] in ("approved", "submitted")]
    out = await asyncio.wait_for(asyncio.to_thread(holdings_calendar.build, enriched.get("positions") or [], nav, days, None, rows), timeout=300)
    out["base_currency"] = (settings.get("base_currency") or "USD").upper()
    return out


@router.get("/api/v1/esg/portfolio")
async def esg_portfolio(request: Request):
    """ESG across this fund's positions: weighted ISS governance risk, value in flagged industries and financed EPA-
    reported direct emissions (signed-in members of the fund)."""
    from api import portfolio_store
    from api.core.access import require_roles
    from api.marketdata import esg
    require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})
    raw = await _thread(portfolio_store.list_positions, None)
    enriched = await book._enrich_positions(raw) if raw else {"positions": []}
    return await asyncio.wait_for(asyncio.to_thread(esg.portfolio, enriched.get("positions") or []), timeout=600)


class PretradeIn(BaseModel):
    """A proposed trade for compliance: symbol, signed quantity, book."""
    symbol: str
    quantity: float               # signed: + buy, - sell/short
    book: Optional[str] = "Macro"


async def _run_pretrade(symbol: str, quantity: float, book: str) -> Dict[str, Any]:
    """Limit metrics before vs after adding `quantity` of `symbol` to `book`."""
    from api import fund_store, portfolio_store
    from api.calculations.limits import merge_limits
    from api.handlers.market_handler import _fetch_closes_literal
    from api import restricted_list as rl
    sym = symbol.strip().upper()
    lc = await _thread(rl.check, sym)                # the fund's restricted list: no trading at all, whoever trades
    rl_block = (f"restricted list: {sym} is on the fund's restricted list — no trading "
                f"(list version {lc['version']}; ask compliance)") if lc["restricted"] else None
    rl_info = {"version": lc["version"], "restricted": bool(lc["restricted"])}
    sc = await _sanctions_check(sym, quantity)       # OFAC lists (api/sanctions.py): ticker certain, name possible
    sc_block = [m["reason"] for m in sc["matches"] if m["decision"] == "BLOCK"]
    if sc_block and not rl_block:
        rl_block = sc_block[0]
    closes = await _fetch_closes_literal(sym)
    if not closes:
        if rl_block:
            return {"trade": {"symbol": sym, "quantity": quantity, "price": None, "notional": None, "pct_nav": None},
                    "decision": "BLOCK", "reasons": [rl_block], "checks": [], "restricted_list": rl_info, "sanctions": sc, "nav": None,
                    "as_of": datetime.now().isoformat()}
        raise HTTPException(404, f"No price history for {sym}")
    settings = await _thread(fund_store.get_settings)
    raw = await _thread(portfolio_store.list_positions, None)
    proposed = {"symbol": sym, "quantity": quantity, "avg_cost": closes[-1],
                "book": book or "Macro", "asset_class": "Equity"}
    before, after = await asyncio.gather(_book_state(raw, settings, include_liquidity=False),
                                         _book_state(raw + [proposed], settings, include_liquidity=False))
    from api.calculations.limits import book_limit_sets, book_metrics, flatten_book_limits
    sets = book_limit_sets(await _thread(fund_store.get_book_limits))
    bb, bl = flatten_book_limits(book_metrics(before.get("positions") or [], before["nav"]), sets)
    ab, _ = flatten_book_limits(book_metrics(after.get("positions") or [], after["nav"]), sets)
    overrides = await _thread(fund_store.get_limit_overrides)
    limits = {**merge_limits(overrides), **bl}
    liq = None
    if liquidity.no_exchange_volume(sym):                # FX pairs, indices: no volume limit applies
        limits.pop("liquidity_days", None)
    else:                                                # this name's days to exit and the order's share of volume
        held = sum(float(p["quantity"]) for p in raw if str(p["symbol"]).upper() == sym)
        adv = await _thread(liquidity.average_daily_volume, sym)
        liq = liquidity.order_metrics(sym, held, quantity, adv)
        bb, ab = {**bb, **liq["before"]}, {**ab, **liq["after"]}
        limits["order_pct_adv"] = _order_pct_adv_limit(overrides)
    before = {**before, "metrics": {**before["metrics"], **bb}}
    after = {**after, "metrics": {**after["metrics"], **ab}}
    result = _pretrade_result(sym, quantity, closes[-1], before, after, limits)
    if liq:
        result["liquidity"] = liq["detail"]
    if settings.get("governance"):                   # the fund's written policy (api/governance.py)
        rules = await _governance_rules(sym, quantity, closes[-1], before, after)
        result["governance"] = rules
        blocks = [r for r in rules if r["level"] == "BLOCK"]
        warns = [r for r in rules if r["level"] == "WARN"]
        if blocks:
            result["decision"] = "BLOCK"
        elif warns and result["decision"] == "PASS":
            result["decision"] = "WARN"
        result["reasons"] = list(result.get("reasons") or []) + [f"{r['rule']}: {r['message']}" for r in blocks + warns]
    result["restricted_list"] = rl_info              # which list version this check used
    result["sanctions"] = sc
    import os as _os
    if _os.getenv("REQUIRE_SHORT_LOCATE") == "1":
        from api.oms.multi_asset_ems import verify_short_locate
        held_now = sum(float(p["quantity"]) for p in raw if str(p["symbol"]).upper() == sym)
        loc = verify_short_locate(sym, "SELL" if quantity < 0 else "BUY", abs(quantity), held_now, asset_class="equity")
        result["short_locate"] = loc
        if loc["required"] and not loc["approved"]:
            result["decision"] = "BLOCK"
            result["reasons"] = list(result.get("reasons") or []) + [f"short_locate: {loc.get('reason')}"]
    extra = [r for r in sc["reasons"] if r != rl_block]
    if rl_block or sc["decision"] == "BLOCK":
        result["decision"] = "BLOCK"
    elif sc["decision"] == "WARN" and result["decision"] == "PASS":
        result["decision"] = "WARN"
    result["reasons"] = ([rl_block] if rl_block else []) + extra + list(result.get("reasons") or [])
    return result


async def _sanctions_check(sym: str, quantity: float) -> Dict[str, Any]:
    """Screen `sym` against OFAC's lists: its ticker (certain) and its company name from Yahoo (possible match). The
    name is looked up with a short timeout; without it, only the ticker is checked and the result says so. Lists not
    loaded yet: recorded on the result, not a decision (every order would otherwise warn until the first download)."""
    from api import sanctions
    from api.marketdata import core

    def name():
        try:
            i = core._info(sym)
            return i.get("longName") or i.get("shortName")
        except Exception:                                                     # noqa: BLE001
            return None
    try:
        nm = await asyncio.wait_for(asyncio.to_thread(name), timeout=10)
    except asyncio.TimeoutError:
        nm = None
    import os as _os
    fc = _os.getenv("SANCTIONS_FAIL_CLOSED") == "1"
    out = await _thread(sanctions.screen, sym, "BUY" if quantity > 0 else "SELL", nm, None, fc)
    if not sanctions.lists():
        out = {**out, "decision": "PASS", "reasons": [], "loaded": False}
    else:
        out["loaded"] = True
    out["name_checked"] = nm
    return out


async def _governance_rules(sym: str, quantity: float, price: float, before: Dict[str, Any],
                            after: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The fund's governance rules for an order: halt, approved instruments, no short / no leverage, order size,
    price-feed freshness, daily-loss pause, and model / theme risk shares after the order."""
    from api import governance as gov
    from api.market_bars import bars

    def last_date():
        try:
            b = bars(sym, "1d", "1mo")["bars"]
            return b[-1]["t"] if b else None
        except Exception:                                                     # noqa: BLE001 — stale = unknown date
            return None
    px_date = await _thread(last_date)
    pos_after = [{"symbol": str(p["symbol"]).upper(), "book": p.get("book"), "market_value": p.get("market_value")}
                 for p in after.get("positions") or [] if p.get("market_value") is not None]
    base = (await _thread(fund_store.get_settings)).get("base_currency") or "USD"
    try:
        shares = await asyncio.wait_for(asyncio.to_thread(gov.risk_shares, pos_after, base), timeout=30)
    except Exception:                                                         # noqa: BLE001 — reported as unavailable
        shares = {"available": False}
    def to_base() -> Optional[float]:
        from api.calculations import fx_accounting as fa
        from api.handlers.portfolio_analytics import _usd_per_unit
        from api.markets import minor_unit_factor
        ccy, usd = _usd_per_unit(sym)
        major, div = minor_unit_factor(ccy)
        if major == base.upper():
            return 1.0 / div
        b = fa.base_per_usd(base)
        return usd * b if usd and b else None
    k = await _thread(to_base)
    rules = await _thread(lambda: gov.order_controls(sym, quantity, price * k if k else None, before.get("nav"),
                                                     (after.get("exposures") or {}).get("gross"), px_date, shares))
    if px_date is None:
        rules.append({"level": "BLOCK", "rule": "price_feed", "message": f"No recent daily bar for {sym}: price feed unavailable"})
    return rules


@router.post("/api/v1/risk/pretrade")
async def pretrade(body: PretradeIn):
    """Pre-trade compliance: limit metrics before vs after the trade → PASS / WARN / BLOCK."""
    return await _run_pretrade(body.symbol, body.quantity, body.book or "Macro")


# Limits that don't decide whether an order may go: drawdown describes the fund's NAV record, which a trade doesn't
# change. Days to liquidate is checked for the traded name since 2026-11-29 (api/liquidity.py): it was skipped before.
NOT_TRADE_DEPENDENT = ("drawdown",)


def _order_pct_adv_limit(overrides: Optional[Dict[str, Dict]]) -> Dict[str, Any]:
    """The pre-trade-only order-size-versus-volume limit, with the fund's soft/hard override if it set one."""
    lim = dict(liquidity.ORDER_PCT_ADV)
    o = (overrides or {}).get("order_pct_adv") or {}
    for f in ("soft", "hard"):
        if isinstance(o.get(f), (int, float)) and o[f] >= 0:
            lim[f] = float(o[f])
    lim["soft"] = min(lim["soft"], lim["hard"])
    return lim


def unknown_limits(after: Dict[str, Any], limits: Dict[str, Dict]) -> List[str]:
    """Limits whose value after the order couldn't be computed (no price history, the risk model failed …). Fund
    policy (2026-11-27): an order is blocked until every limit it affects can be checked — never passed unchecked."""
    return [k for k in limits if k.split(":")[-1] not in NOT_TRADE_DEPENDENT and after.get(k) is None]


def _pretrade_result(sym, quantity, price, before, after, limits):
    from api.calculations.limits import pretrade_check
    result = pretrade_check(before["metrics"], after["metrics"], limits)
    unknown = unknown_limits(after["metrics"], limits)
    if unknown:
        result = {**result, "decision": "BLOCK", "unknown_limits": unknown,
                  "reasons": [f"{limits[k]['label']}: can't be calculated after this order — blocked until it can be checked "
                              "(fund policy: no order passes an unchecked limit)" for k in unknown] + list(result.get("reasons") or [])}
    return {"trade": {"symbol": sym, "quantity": quantity, "price": round(price, 2),
                      "notional": round(quantity * price, 2),
                      "pct_nav": round(quantity * price / before["nav"], 4) if before["nav"] else None},
            **result, "nav": before["nav"], "as_of": datetime.now().isoformat()}


# ── Rebalance engine ─────────────────────────────────────────────────────────
@router.get("/api/v1/portfolio/rebalance")
async def rebalance(book: str = "Macro", regime: Optional[str] = None,
                    vol_target: Optional[float] = None, sleeve_pct: float = 1.0):
    """Regime-tilted, risk-budgeted, vol-targeted target portfolio for `book` and the
    orders to get there. sleeve_pct = fraction of fund NAV allocated to this book."""
    from api import fund_store, portfolio_store
    from api.calculations.rebalance import UNIVERSE, target_portfolio, rebalance_orders
    from api.calculations.factor_model import returns_from_closes
    from api.calculations.limits import merge_limits
    from api.handlers.market_handler import _fetch_dated_closes_literal

    settings = await _thread(fund_store.get_settings)
    from api.handlers.dashboard_handler import get_dashboard_data
    _reg = (await get_dashboard_data(mode="live")).regime
    infl_dir = getattr(_reg, "inflationDirection", None)          # the commodity budget follows inflation direction
    growth = getattr(_reg, "growthScore", None)                   # the duration budget follows growth momentum
    carry_z = getattr(_reg, "carryZ", None)                       # … minus carry
    if regime is None:
        regime = _reg.current
    limits = merge_limits(await _thread(fund_store.get_limit_overrides))

    dated = {a: await _fetch_dated_closes_literal(a) for a in UNIVERSE}
    common = None
    for d in dated.values():
        if d:
            common = set(d) if common is None else common & set(d)
    dates = sorted(common or [])
    rets = {a: returns_from_closes([dated[a][x] for x in dates]) for a in UNIVERSE if dated[a]}
    tp = target_portfolio(regime, rets, inflation_direction=infl_dir, growth=growth, carry_z=carry_z, vol_target=vol_target or settings["vol_target"],
                          max_gross=limits["gross_exposure"]["soft"])
    if not tp.get("available"):
        return tp

    raw_all = await _thread(portfolio_store.list_positions, None)
    state = await _book_state(raw_all, settings, include_liquidity=False)
    sleeve_nav = state["nav"] * max(0.0, min(sleeve_pct, 1.0))
    raw_book = [p for p in raw_all if (p.get("book") or "Macro") == book]
    current: Dict[str, float] = {}
    for p in raw_book:
        s = str(p["symbol"]).upper()
        current[s] = current.get(s, 0.0) + float(p["quantity"])
    prices = {a: dated[a][dates[-1]] for a in rets}
    from api.handlers.market_handler import _fetch_closes_literal
    for s in current:
        if s not in prices:
            c = await _fetch_closes_literal(s)
            if c:
                prices[s] = c[-1]
    orders = rebalance_orders({w["symbol"]: w["weight"] for w in tp["weights"]}, sleeve_nav,
                              prices, current, settings["min_trade_pct"], settings["cost_bps"])
    return {**tp, "book": book, "sleeve_nav": round(sleeve_nav, 2), **orders,
            "as_of": datetime.now().isoformat(),
            "method": "Regime-tilted risk budgeting (ERC with playbook budgets), scaled to the "
                      "vol target and capped at the soft gross-exposure limit."}


class StageIn(BaseModel):
    """Rebalance orders to stage for approval."""
    book: str = "Macro"
    orders: List[Dict[str, Any]]
    regime: Optional[str] = None


@router.post("/api/v1/portfolio/rebalance/stage")
async def stage_rebalance(body: StageIn, request: Request):
    """Send rebalance orders into the trade-idea workflow (state 'Proposed') for PM/risk
    approval, and record the decision in the audit trail."""
    from api import portfolio_store, audit_store
    from api.core.access import require_roles
    require_roles(request, {"pm", "quant"})
    user = web.username(request)
    from api import blotter_store
    await _thread(blotter_store.init_db)
    created = []
    for o in body.orders:
        idea = await _thread(lambda o=o: portfolio_store.add_trade_idea({
            "symbol": o["symbol"], "direction": "LONG" if o.get("side") == "BUY" else "SHORT",
            "thesis": f"Rebalance ({body.regime or 'current regime'}): {o.get('action', 'ADJUST')} "
                      f"{o.get('side')} {o.get('quantity')} @ ~{o.get('price')}",
            "conviction": "MEDIUM", "rationale": "Regime rebalance engine",
            "suggested_size": o.get("quantity"), "book": body.book, "allow_duplicate": True}, user))
        await _thread(lambda i=idea, o=o: blotter_store.set_order_fields(
            i["id"], side=str(o.get("side", "BUY")).upper(), quantity=float(o.get("quantity") or 0)))
        created.append(idea)
    await _thread(lambda: audit_store.add_decision(
        "rebalance_staged", f"{len(created)} rebalance orders staged for approval ({body.book})",
        user=user, target=body.book, after_state={"orders": body.orders}))
    return {"staged": len(created), "ideas": created}


# ── Orders: four-eyes approval & execution ───────────────────────────────────
class OrderIn(BaseModel):
    """An order ticket: symbol, side, quantity, order terms, book, thesis and the assessment / pitch / model it is
    based on. Unsupported terms are refused with a reason (api/oms/ticket.py), never downgraded."""
    symbol: str
    side: str                      # BUY / SELL
    quantity: float
    book: str = "Macro"
    thesis: Optional[str] = None
    conviction: str = "MEDIUM"
    order_type: str = "market"     # market | limit | stop | stop_limit
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    tif: str = "day"               # day | gtc
    session: str = "regular"
    take_profit: Optional[float] = None    # bracket legs (application-managed in the local simulator only)
    stop_loss: Optional[float] = None
    assessment_id: Optional[int] = None    # the pre-trade assessment the order is based on (else the latest, ≤3 days)
    pitch_id: Optional[int] = None         # the PMC-approved pitch it implements
    model_id: Optional[int] = None         # the approved model (governance G3+) the order comes from


class OrderTermsIn(BaseModel):
    """Amended order terms (only the fields given change). A material change to an Approved order sends it back for
    approval."""
    quantity: Optional[float] = None
    order_type: Optional[str] = None
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    tif: Optional[str] = None
    take_profit: Optional[float] = None
    stop_loss: Optional[float] = None
    clear: List[str] = []          # fields to set to null (e.g. limit_price when switching to market)
    note: Optional[str] = None


class ExecuteIn(BaseModel):
    """Execution request: the mode to use (default: the configured one). Never falls back to another mode."""
    mode: Optional[str] = None     # local_simulation | broker_paper


class DecisionNoteIn(BaseModel):
    """An approval or rejection note."""
    note: Optional[str] = None


_TERM_KEYS = ("order_type", "limit_price", "stop_price", "tif", "session", "take_profit", "stop_loss")


def _order_view(idea: Dict[str, Any]) -> Dict[str, Any]:
    v = {k: idea.get(k) for k in ("id", "symbol", "side", "quantity", "book", "thesis",
                                  "conviction", "state", "created_by", "approved_by",
                                  "approval_note", "executed_trade_id", "created_at",
                                  "updated_at", "state_history", "assessment_id", "pitch_id",
                                  "assessment_link", "model_id", *_TERM_KEYS)}
    v["order_type"] = v.get("order_type") or "market"
    v["tif"] = v.get("tif") or "day"
    v["session"] = v.get("session") or "regular"
    return v


def _terms_of(o: Dict[str, Any]) -> Dict[str, Any]:
    from api.oms import ticket
    return ticket.normalise({"side": o.get("side"), "quantity": o.get("quantity"),
                             **{k: o.get(k) for k in _TERM_KEYS}})


@router.get("/api/v1/orders")
async def list_orders(state: Optional[str] = None):
    """Orders (trade ideas with a side and quantity), optionally by state, with the execution mode."""
    from api import blotter_store, portfolio_store
    await _thread(blotter_store.init_db)
    from api.oms import modes, service as oms
    ideas = await _thread(portfolio_store.list_trade_ideas, state)
    await _thread(oms.init_db)
    rows = []
    for i in ideas:
        if i.get("side") and i.get("quantity"):
            full = await _thread(blotter_store.get_idea, i["id"])
            v = _order_view(full or i)
            v["oms"] = await _thread(oms.summary_for_idea, i["id"])
            rows.append(v)
    return {"orders": rows, "execution_mode": execution.execution_mode(), "configured_mode": modes.configured_mode(),
            "live_execution": "disabled"}


@router.post("/api/v1/orders")
async def create_order(body: OrderIn, request: Request):
    """Order ticket: runs pre-trade compliance immediately and queues the order as
    'Proposed' (a BLOCK is reported but the ticket is still recorded for the audit trail)."""
    from api import blotter_store, portfolio_store, audit_store
    from api.calculations.blotter import side_to_signed
    from api.core.access import require_roles
    from api.oms import ticket
    user = require_roles(request, {"pm", "quant", "analyst"})["username"]
    errs = ticket.errors(body.model_dump())
    if errs:
        raise HTTPException(400, {"message": "invalid order ticket", "reasons": errs})
    signed = side_to_signed(body.side, body.quantity)
    web.require(request, "propose_orders")
    from api import governance as gov
    model, refusal = await _thread(gov.model_for_order, body.model_id)
    if refusal:
        raise HTTPException(409, {"message": "governance", "reasons": [refusal]})
    if model and model.get("book"):
        body.book = model["book"]                      # a model trades in its own book (its sleeve)
    check = await _run_pretrade(body.symbol, signed, body.book)
    await _thread(blotter_store.init_db)
    idea = await _thread(lambda: portfolio_store.add_trade_idea({
        "symbol": body.symbol, "direction": "LONG" if signed > 0 else "SHORT",
        "thesis": body.thesis or f"{body.side.upper()} {abs(body.quantity):g} {body.symbol.upper()}",
        "conviction": body.conviction, "rationale": "Order ticket",
        "suggested_size": abs(body.quantity), "book": body.book, "allow_duplicate": True}, user))
    from api import trade_lifecycle
    side_u = "BUY" if signed > 0 else "SELL"
    if body.assessment_id is not None:
        a = await _thread(trade_lifecycle.get_assessment, body.assessment_id)
        if not a or str(a["symbol"]).upper() != body.symbol.upper() or a["side"] != side_u:
            raise HTTPException(400, "assessment_id does not match this order's symbol and side")
        link = "given"
    else:
        a = await _thread(trade_lifecycle.latest_assessment, body.symbol, side_u)
        link = "automatic (latest assessment of this name and side, ≤3 days)" if a else None
    pitch_id = body.pitch_id or (a or {}).get("pitch_id")
    await _thread(lambda: blotter_store.set_order_fields(idea["id"], side=body.side.upper(),
                                                         quantity=abs(body.quantity),
                                                         assessment_id=(a or {}).get("id"), pitch_id=pitch_id,
                                                         assessment_link=link, model_id=body.model_id,
                                                         order_type=body.order_type.lower(), limit_price=body.limit_price,
                                                         stop_price=body.stop_price, tif=body.tif.lower(),
                                                         session=body.session.lower(), take_profit=body.take_profit,
                                                         stop_loss=body.stop_loss))
    await _thread(lambda: audit_store.add_decision(
        "order_created", f"{body.side.upper()} {abs(body.quantity):g} {body.symbol.upper()} "
                         f"({body.book}) — pre-trade {check['decision']}",
        user=user, target=f"order:{idea['id']}", after_state={"pretrade": check["decision"],
                                                              "restricted_list_version": (check.get("restricted_list") or {}).get("version")}))
    from api import restricted_list as rl
    await _thread(rl.flag_watch, body.symbol, idea["id"], "created", user, signed)   # silent: compliance reviews it
    return {"order": _order_view(await _thread(blotter_store.get_idea, idea["id"])), "pretrade": check}


@router.post("/api/v1/orders/{order_id}/approve")
async def approve_order(order_id: int, body: DecisionNoteIn, request: Request):
    """Four-eyes approval: the approver must differ from the order's creator. Compliance is
    re-run against the CURRENT book: BLOCK refuses; WARN requires a written note."""
    from api import blotter_store, portfolio_store, audit_store
    from api.calculations.blotter import side_to_signed
    from api.core.access import require_roles
    user = require_roles(request, {"risk"})["username"]       # approval is a risk function
    web.require(request, "approve_orders")
    o = await _thread(blotter_store.get_idea, order_id)
    if not o or not o.get("side"):
        raise HTTPException(404, "order not found")
    if o["state"] not in ("Proposed", "Under Review"):
        raise HTTPException(409, f"order is {o['state']}")
    if user == (o.get("created_by") or ""):
        raise HTTPException(403, "four-eyes: the approver must be a different, identified user "
                                 f"than the creator ({o.get('created_by')})")
    from api import governance as gov
    _, refusal = await _thread(gov.model_for_order, o.get("model_id"))
    if refusal:
        raise HTTPException(409, {"message": "governance", "reasons": [refusal]})
    check = await _run_pretrade(o["symbol"], side_to_signed(o["side"], o["quantity"]), o["book"])
    if check["decision"] == "BLOCK":
        raise HTTPException(409, {"message": "pre-trade compliance BLOCK", "reasons": check["reasons"]})
    if check["decision"] == "WARN" and not (body.note or "").strip():
        raise HTTPException(409, {"message": "soft-limit WARN — approval needs a written note",
                                  "reasons": check["reasons"]})
    from api import restricted_list as rl
    watched = await _thread(rl.is_watched, o["symbol"])
    if watched and not (body.note or "").strip():
        # fund policy (2026-11-27): a watch-list order needs the approver's written reason. The message never says
        # why — the watch list stays confidential to compliance
        raise HTTPException(409, {"message": "this order needs an approval note (compliance review) — give the reason for approving it",
                                  "reasons": []})
    await _thread(lambda: portfolio_store.transition_trade_idea(order_id, "Approved", user, body.note))
    if watched:
        await _thread(rl.flag_watch, o["symbol"], order_id, "approved", user, side_to_signed(o["side"], o["quantity"]), body.note)
    await _thread(lambda: blotter_store.set_order_fields(order_id, approved_by=user, approval_note=body.note))
    await _thread(lambda: audit_store.add_decision(
        "order_approved", f"Approved order {order_id} ({o['side']} {o['quantity']:g} {o['symbol']}); "
                          f"pre-trade {check['decision']}" + (f"; note: {body.note}" if body.note else ""),
        user=user, target=f"order:{order_id}", after_state={"pretrade": check}))
    return {"order": _order_view(await _thread(blotter_store.get_idea, order_id)), "pretrade": check}


@router.post("/api/v1/orders/{order_id}/reject")
async def reject_order(order_id: int, body: DecisionNoteIn, request: Request):
    """Reject an order with a reason (risk or PM)."""
    from api import blotter_store, portfolio_store, audit_store
    from api.core.access import require_roles
    user = require_roles(request, {"risk", "pm"})["username"]
    o = await _thread(blotter_store.get_idea, order_id)
    if not o:
        raise HTTPException(404, "order not found")
    if o["state"] in portfolio_store.FINAL_ORDER_STATES:
        raise HTTPException(409, f"order is {o['state']}")
    if not (body.note or "").strip():
        raise HTTPException(400, "a rejection reason is required")
    await _thread(lambda: portfolio_store.transition_trade_idea(order_id, "Rejected", user, f"Rejected: {body.note}"))
    await _thread(lambda: audit_store.add_decision(
        "order_rejected", f"Rejected order {order_id}: {body.note}", user=user, target=f"order:{order_id}"))
    return {"order": _order_view(await _thread(blotter_store.get_idea, order_id))}


@router.patch("/api/v1/orders/{order_id}")
async def amend_order(order_id: int, body: OrderTermsIn, request: Request):
    """Amend an order's terms before submission. A material change to an Approved order invalidates the approval
    (four-eyes again) and is audited with the exact before → after."""
    from api import blotter_store, portfolio_store, audit_store
    from api.core.access import require_roles
    from api.oms import service as oms, ticket
    user = require_roles(request, {"pm", "quant", "analyst"})["username"]
    web.require(request, "propose_orders")
    o = await _thread(blotter_store.get_idea, order_id)
    if not o or not o.get("side"):
        raise HTTPException(404, "order not found")
    if o["state"] not in ("Proposed", "Under Review", "Approved"):
        raise HTTPException(409, f"order is {o['state']}: its terms can no longer change")
    latest = await _thread(oms.summary_for_idea, order_id)
    if latest and not latest["terminal"]:
        raise HTTPException(409, f"attempt {latest['attempt']} is {latest['state']} at the broker: cancel it first")
    new = {k: v for k, v in body.model_dump(exclude={"clear", "note"}).items() if v is not None}
    for k in body.clear:
        if k in _TERM_KEYS:
            new[k] = None
    merged = {**_terms_of(o), **new}
    errs = ticket.errors(merged)
    if errs:
        raise HTTPException(400, {"message": "invalid order ticket", "reasons": errs})
    changes = ticket.diff(_terms_of(o), merged)
    if not changes:
        return {"order": _order_view(o), "changes": {}, "approval_invalidated": False}
    await _thread(lambda: blotter_store.set_order_fields(order_id, **{k: merged[k] for k in changes}))
    invalidated = o["state"] == "Approved"
    if invalidated:
        await _thread(lambda: portfolio_store.transition_trade_idea(
            order_id, "Proposed", user, "approval invalidated: terms changed " +
            ", ".join(f"{k} {a} → {b}" for k, (a, b) in changes.items())))
        await _thread(lambda: blotter_store.set_order_fields(order_id, approved_by=None, approval_note=None))
    await _thread(lambda: audit_store.add_decision(
        "order_amended", f"Order {order_id} terms changed: " + ", ".join(f"{k} {a} → {b}" for k, (a, b) in changes.items())
        + (" — approval invalidated" if invalidated else ""), user=user, target=f"order:{order_id}",
        before_state={k: a for k, (a, _) in changes.items()}, after_state={k: b for k, (_, b) in changes.items()}))
    return {"order": _order_view(await _thread(blotter_store.get_idea, order_id)), "changes": changes,
            "approval_invalidated": invalidated}


def _last_bar_date(sym: str) -> Optional[str]:
    try:
        from api.market_bars import bars
        b = bars(sym, "1d", "1mo")["bars"]
        return str(b[-1]["t"])[:10] if b else None
    except Exception:                                                         # noqa: BLE001 — unknown date
        return None


@router.post("/api/v1/orders/{order_id}/execute")
async def execute_order(order_id: int, request: Request, body: Optional[ExecuteIn] = None):
    """Submit an APPROVED order through the order management system (api/oms).

    Submission-time re-checks: permissions, execution mode and adapter verification (no fallback between modes),
    instrument support, ticket terms vs the adapter's capabilities, quote status, price collars, governance
    (halt / model) and pre-trade limits on the CURRENT book including working-order reservations. Then one atomic
    claim → one submission with a stable client order id. The answer carries the order's state: acknowledged,
    partially filled, filled, rejected or submission_unknown (uncertain — reconciled by client order id, never
    re-sent)."""
    from api import blotter_store, fund_store, audit_store
    from api import execution
    from api.handlers.market_handler import _fetch_closes_literal
    from api.core.access import require_roles
    from api.oms import adapters as oad, instruments, modes, quotes, service as oms, ticket
    user = require_roles(request, {"pm"})["username"]        # execution desk
    web.require(request, "execute_orders")
    o = await _thread(blotter_store.get_idea, order_id)
    if not o or not o.get("side"):
        raise HTTPException(404, "order not found")
    if o["state"] != "Approved":
        raise HTTPException(409, f"only Approved orders can be executed (order is {o['state']})")
    mode = (body.mode if body and body.mode else modes.configured_mode())
    if mode not in modes.available_modes():
        raise HTTPException(409, {"message": "execution mode refused", "reasons": [
            "live execution is disabled in this build" if "live" in mode else f"unknown mode {mode!r}"]})
    try:
        adapter = modes.adapter_for(mode)
        verification = await _thread(adapter.verify)
    except oad.Unavailable as e:
        raise HTTPException(503, {"message": f"{mode.replace('_', ' ')} unavailable — not submitted, not simulated",
                                  "reasons": [str(e)]})
    caps = adapter.capabilities()
    terms = _terms_of(o)
    instrument = await _thread(instruments.identify, o["symbol"])
    reasons = []
    unsupported = instruments.execution_support(instrument, mode)
    if unsupported:
        reasons.append(unsupported)
    reasons += ticket.errors(terms, caps)
    price_terms = {k: terms.get(k) for k in ("limit_price", "stop_price", "take_profit", "stop_loss")}
    bad_terms = instruments.validate_terms(instrument, terms["quantity"], price_terms)
    if bad_terms:
        reasons.append(bad_terms)
    if not unsupported:                                # provider-backed increments (simulation: its declared rule)
        rules = await _thread(adapter.asset_rules, instrument)
        instrument["rules"] = rules
        reasons += instruments.check_rules(rules, terms["quantity"], price_terms)
    if reasons:
        raise HTTPException(409, {"message": "order not executable", "reasons": reasons})
    signed = (1 if terms["side"] == "BUY" else -1) * terms["quantity"]
    from api import governance as gov
    gst = await _thread(gov.settings)
    halt = await _thread(gov.active_halt)
    if halt:
        raise HTTPException(409, {"message": "execution halted", "reasons": [f"{halt['kind']}: {halt['reason']}"]})
    if gst["enabled"]:                                 # the fund's controls at the point of execution
        _, refusal = await _thread(gov.model_for_order, o.get("model_id"))
        if refusal:
            raise HTTPException(409, {"message": "governance", "reasons": [refusal]})
    closes = await _fetch_closes_literal(o["symbol"])
    close = closes[-1] if closes else None
    bar_date = await _thread(_last_bar_date, o["symbol"])
    if mode == "local_simulation":
        arrival = quotes.snapshot_from_close(close, bar_date)
    else:
        arrival = await _thread(quotes.live_quote, o["symbol"])
    if arrival["status"] == "unavailable" or (mode == "broker_paper" and arrival["status"] == "stale") \
            or (mode == "local_simulation" and arrival["status"] == "stale"):
        raise HTTPException(409, {"message": "quote check failed", "reasons": [
            f"reference price is {arrival['status']} ({arrival.get('source')}, {arrival.get('quote_time')})"]})
    reference = arrival["last"]
    collar = (gst.get("risk_policy") or {}).get("price_band") if gst["enabled"] else None
    col = ticket.collar_errors(terms, reference, collar or ticket.DEFAULT_COLLAR)
    if col:
        raise HTTPException(409, {"message": "price collar", "reasons": col})
    reserved = await _thread(oms.reservations, o["symbol"], o["book"])
    check = await _run_pretrade(o["symbol"], signed + reserved, o["book"])
    if check["decision"] == "BLOCK":
        raise HTTPException(409, {"message": "pre-trade compliance BLOCK at submission (risk state changed)",
                                  "reasons": check["reasons"], "working_reservations": reserved})
    if mode == "local_simulation":
        m = await _thread(execution.modelled_cost_bps, o["symbol"], signed)
        settings = await _thread(fund_store.get_settings)
        adapter = oad.LocalSimulator(price_fn=lambda s: (close, bar_date), cost_fn=lambda s, q: m,
                                     commission_bps=float(settings.get("cost_bps") or 0))
    decision_price = None
    if o.get("assessment_id"):
        from api import trade_lifecycle
        a = await _thread(trade_lifecycle.get_assessment, o["assessment_id"])
        decision_price = (a or {}).get("decision_price")
    try:
        claimed = await _thread(lambda: oms.claim(order_id, terms, mode, adapter.name, user,
                                                  verification.get("account"), instrument, arrival, decision_price,
                                                  {"pretrade": check["decision"], "reserved": reserved,
                                                   "quote_status": arrival["status"], "verification": verification}))
    except oms.ClaimRefused as e:
        raise HTTPException(409, {"message": str(e), "oms": e.existing})
    ctx = await _thread(oms.fill_context, o["symbol"])
    try:
        result = await _thread(lambda: oms.submit(claimed["id"], adapter, user, ctx))
    except Exception as e:                                                    # noqa: BLE001 — recording failed
        logger.exception("order %s: recording the submission outcome failed", order_id)
        err_name = type(e).__name__
        await _thread(lambda: audit_store.add_decision(
            "order_submission_unrecorded", f"Order {order_id}: outcome not recorded ({err_name}); "
                                           "reconciliation will settle it by client order id",
            user=user, target=f"order:{order_id}"))
        return {"order": _order_view(await _thread(blotter_store.get_idea, order_id)),
                "oms": await _thread(oms.get, claimed["id"]), "execution_mode": mode,
                "warning": "the adapter answered but recording failed; the order is being reconciled"}
    trade = None
    ex = await _thread(oms.executions, result["id"])
    if ex:
        tid = ex[-1].get("trade_id")
        trades = await _thread(lambda: blotter_store.list_trades(500, o["book"]))
        trade = next((t for t in trades if t["id"] == tid), None)
    if gst["enabled"] and result["filled_qty"] and result.get("avg_fill_price") and close:
        band = await _thread(gov.price_band_check, result["avg_fill_price"], close)
        if band:                                       # booked: a fill the broker made is never hidden from the ledger
            await _thread(lambda: gov.open_incident("price_band", f"Order {order_id}: {band['message']} — booked, "
                                                    "review the execution", user, "medium"))
    await _thread(lambda: audit_store.add_decision(
        "order_submitted", f"Order {order_id} ({o['side']} {terms['quantity']:g} {o['symbol']}, {terms['order_type']}) "
                           f"via {mode}/{adapter.name}: {result['state']}"
                           + (f", filled {result['filled_qty']:g} @ {result['avg_fill_price']:.4f}" if result["filled_qty"] else "")
                           + (f" — {result['reason']}" if result.get("reason") else ""),
        user=user, target=f"order:{order_id}", after_state={"oms_id": result["id"], "state": result["state"],
                                                            "client_order_id": result["client_order_id"],
                                                            "restricted_list_version": (check.get("restricted_list") or {}).get("version")}))
    from api import restricted_list as rl
    await _thread(rl.flag_watch, o["symbol"], order_id, "submitted", user, signed)   # silent: compliance reviews it
    payload = {"trade": trade, "order": _order_view(await _thread(blotter_store.get_idea, order_id)),
               "oms": result, "execution_mode": mode, "verification": verification, "arrival_quote": arrival}
    if result["state"] == "rejected":
        raise HTTPException(409, {"message": "rejected", "detail": result.get("reason"), "oms": result})
    return payload


@router.get("/api/v1/blotter")
async def blotter(book: Optional[str] = None, limit: int = 200):
    """The trade blotter: fills with costs, in each fill's currency and converted totals."""
    from api import blotter_store, fund_store, portfolio_store
    from api.calculations.blotter import blotter_totals
    trades = await _thread(lambda: blotter_store.list_trades(limit, book))
    settings = await _thread(fund_store.get_settings)
    raw = await _thread(portfolio_store.list_positions, None)
    state = await _book_state(raw, settings, include_liquidity=False, include_factors=False)
    return {"trades": trades, "totals": blotter_totals(await _thread(blotter_store.list_trades)),
            "cash": state["cash"], "nav": state["nav"], "realized_pnl": state["realized_pnl"],
            "commissions": state["commissions"]}


# ── Model scorecard ──────────────────────────────────────────────────────────
@router.get("/api/v1/models/scorecard")
async def model_scorecard():
    """How the models actually performed: walk-forward regime-transition test on FRED history,
    recession forecasts scored once their 12-month horizon resolves (FRED USREC), and the
    signal backtests' independent-window hit rates."""
    from api.calculations.scorecard import transition_backtest, resolve_recession_forecasts
    out: Dict[str, Any] = {"as_of": datetime.now().isoformat()}

    try:
        regimes = list((await _thread(regime_data._monthly_regime_frame))["regime"])
        out["regime_transition"] = transition_backtest(regimes, min_train=60) or {"available": False}
        out["regime_transition"]["method"] = ("walk-forward: each month's next-regime forecast uses "
                                              "only the history up to that month")
    except Exception as e:
        out["regime_transition"] = {"available": False, "reason": str(e)[:120]}

    try:
        import sqlite3
        from database.db import DB_PATH

        def _genuine_forecasts():
            # Score only GENUINE forecasts: logged on the day they were made, by the current
            # model (its log carries a "model" field). Older rows include back-filled "history"
            # from a retired heuristic — dated 2018-2027 but all written on one day — which would
            # be scoring hindsight, not forecasts.
            with connect_db(str(DB_PATH)) as conn:
                rows = conn.execute(
                    "SELECT date, blended_prob FROM recession_forecast_history "
                    "WHERE horizon = '12M' AND substr(recorded_at, 1, 10) = substr(date, 1, 10) "
                    "AND metadata LIKE '%\"model\"%' ORDER BY date").fetchall()
                excluded = conn.execute(
                    "SELECT COUNT(*) FROM recession_forecast_history "
                    "WHERE horizon = '12M'").fetchone()[0] - len(rows)
            return rows, excluded

        # Two blocking queries, off the loop like every other blocking call in this handler.
        rows, excluded = await _thread(_genuine_forecasts)
        from api.handlers.macro_inputs import _fred
        res = await _thread(lambda: _fred().fetch_series("USREC", start_date="2018-01-01"))
        usrec = {o.date: o.value for o in (res.data or [])}
        out["recession"] = {**resolve_recession_forecasts(rows, usrec, 12), "logged_forecasts": len(rows),
                            "excluded_non_genuine": excluded,
                            "note": "scored only after the 12-month horizon passes and NBER data is published"}
    except Exception as e:
        out["recession"] = {"available": False, "reason": str(e)[:120]}

    try:
        bt = await _m().signals_backtest_v1()
        out["signals"] = [{"label": s.get("label"), "hit_rate_independent": s.get("hit_rate_independent"),
                           "p_value": s.get("hit_rate_p_value"), "independent": s.get("independent_directional"),
                           "sharpe": s.get("strategy_sharpe")} for s in bt.get("signals", [])]
    except Exception as e:
        out["signals"] = {"available": False, "reason": str(e)[:120]}
    return out
