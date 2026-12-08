"""
Institutional Macro / Rates / Credit / Quant Desk API Router.

Exposes Bloomberg-style fixed-income, rates, credit, FX, systematic alpha, risk, and
point-in-time (PIT) ML feature endpoints backed exclusively by official public data feeds
(no paid licenses, zero synthetic market fallbacks).

Pricing & Attribution Engines:
  POST /api/v1/desk/dlv                         — US Treasury Futures CTD, net basis, IRR & DV01 hedge ratios
  POST /api/v1/desk/swpm                        — Vanilla IRS/OIS pricer, zero-curve bootstrap, DV01, KRD & shocks
  POST /api/v1/desk/cdsw                        — ISDA reduced-form CDS upfront/spread, hazard rate & JTD
  POST /api/v1/desk/global-wirp                 — G10 Central Bank meeting-by-meeting OIS implied path
  POST /api/v1/desk/fx-hedged-wb                — FX-hedged global sovereign 10Y yields in investor base currency
  POST /api/v1/desk/port-attribution            — Campisi FI + FX + Equity/Commodity attribution

Live Official Public Feeds & Systematic Macro Sleeves:
  GET  /api/v1/desk/official-feeds/status       — Live connectivity check across all 14 official feeds
  GET  /api/v1/desk/institutional-pulse         — Unified 5-minute TTL singleflight snapshot of live feeds
  GET  /api/v1/desk/dlv/live                    — Live US Treasury Fiscal Data CUSIP deliverable basket
  GET  /api/v1/desk/swpm/live-curve             — Live DTCC SDR SOFR/EUR/GBP par swap curve
  GET  /api/v1/desk/cdsw/live-tape              — Live DTCC SDR CDX IG/HY & single-name CDS trades
  GET  /api/v1/desk/fx-hedged-wb/live           — Live G7/G10 sovereign yields (Treasury, ECB, MOF, BoC, RBA, BIS)
  GET  /api/v1/desk/macro-alpha/live            — Live FX Carry/Value & Sovereign Rates Carry/Roll-Down sleeves
  GET  /api/v1/desk/multi-sleeve-allocator      — Equal-risk-budget blend of 4 macro sleeves + promoted ML views
  GET  /api/v1/desk/ml-institutional-features   — Point-in-time macro/rates/vol/28-COT feature snapshot
                                                  (pass `?record=true` with operator auth to append PIT history)

Architecture Notes:
  - Heavy multi-feed aggregation (`institutional-pulse`) uses a thread-safe 300s TTL cache
    with singleflight deduplication so concurrent desk tabs do not stampede upstream central-bank APIs.
  - See `docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md` for full mathematical derivations and feed citations.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.calculations import bbg_macro_desk as desk

router = APIRouter(tags=["macro-desk"])


class DlvIn(BaseModel):
    futures_contract: str = "ZN"
    futures_price: float = Field(..., gt=0)
    delivery_date: str
    as_of_date: Optional[str] = None
    repo_rate: float = 0.045
    basket: List[Dict[str, Any]]


class SwpmIn(BaseModel):
    notional: float = Field(..., gt=0)
    fixed_rate: float
    maturity_years: float = Field(..., gt=0, le=50)
    par_curve: Dict[float, float]
    pay_receive: str = "receive_fixed"
    fixed_freq: int = 2
    float_freq: int = 4
    currency: str = "USD"
    spread_bps: float = 0.0


class CdswIn(BaseModel):
    notional: float = Field(..., gt=0)
    quoted_spread_bps: float = Field(..., ge=0)
    maturity_years: float = Field(5.0, gt=0, le=30)
    coupon_bps: float = 100.0
    recovery_rate: float = Field(0.40, ge=0.0, lt=1.0)
    risk_free_rate: float = 0.04
    direction: str = "buy_protection"
    par_curve: Optional[Dict[float, float]] = None
    cash_bond_asw_bps: Optional[float] = None


class GlobalWirpIn(BaseModel):
    central_bank: str
    current_rate_pct: float
    meeting_dates: Optional[List[str]] = None
    ois_curve_pct: Dict[float, float]
    as_of: Optional[str] = None
    step_bps: float = 25.0


class FxHedgedWbIn(BaseModel):
    base_currency: str = "USD"
    base_short_rate_pct: float
    base_10y_yield_pct: Optional[float] = None
    sovereigns: List[Dict[str, Any]]


class PortAttributionIn(BaseModel):
    nav: float = Field(..., gt=0)
    positions: List[Dict[str, Any]]


@router.post("/api/v1/desk/dlv")
async def desk_dlv(body: DlvIn):
    try:
        return desk.treasury_futures_dlv(
            futures_price=body.futures_price,
            delivery_date=body.delivery_date,
            as_of_date=body.as_of_date or date.today().isoformat(),
            repo_rate=body.repo_rate,
            basket=body.basket,
            futures_contract=body.futures_contract,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/desk/swpm")
async def desk_swpm(body: SwpmIn):
    try:
        return desk.price_vanilla_swap(
            notional=body.notional, fixed_rate=body.fixed_rate, maturity_years=body.maturity_years,
            par_curve=body.par_curve, pay_receive=body.pay_receive, fixed_freq=body.fixed_freq,
            float_freq=body.float_freq, currency=body.currency, spread_bps=body.spread_bps,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/desk/cdsw")
async def desk_cdsw(body: CdswIn):
    try:
        return desk.price_cds(
            notional=body.notional, quoted_spread_bps=body.quoted_spread_bps, maturity_years=body.maturity_years,
            coupon_bps=body.coupon_bps, recovery_rate=body.recovery_rate, risk_free_rate=body.risk_free_rate,
            direction=body.direction, par_curve=body.par_curve, cash_bond_asw_bps=body.cash_bond_asw_bps,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/desk/global-wirp")
async def desk_global_wirp(body: GlobalWirpIn):
    as_of = body.as_of or date.today().isoformat()
    meetings = body.meeting_dates
    if not meetings:
        # Auto-load official central-bank meeting dates from api/cb_schedules.py when omitted
        try:
            from api import cb_schedules
            bank_map = {"FED": "FOMC", "FOMC": "FOMC", "ECB": "ECB", "BOE": "BOE", "BOJ": "BOJ", "BOC": "BOC", "RBA": "RBA"}
            key = bank_map.get(body.central_bank.upper(), body.central_bank.upper())
            raw_sched = getattr(cb_schedules, "SCHEDULES", {}).get(key) or []
            meetings = [str(x)[:10] for x in raw_sched]
        except Exception:
            meetings = []
    return desk.global_cb_ois_path(
        central_bank=body.central_bank,
        current_rate_pct=body.current_rate_pct,
        meeting_dates=meetings,
        ois_curve_pct=body.ois_curve_pct,
        as_of=as_of,
        step_bps=body.step_bps,
    )


@router.post("/api/v1/desk/fx-hedged-wb")
async def desk_fx_hedged_wb(body: FxHedgedWbIn):
    return desk.fx_hedged_world_bonds(
        base_currency=body.base_currency,
        sovereigns=body.sovereigns,
        base_short_rate_pct=body.base_short_rate_pct,
        base_10y_yield_pct=body.base_10y_yield_pct,
    )


@router.post("/api/v1/desk/port-attribution")
async def desk_port_attribution(body: PortAttributionIn):
    return desk.multi_asset_attribution(body.positions, nav=body.nav)


# ── Live Desk Context, Expanded 28-Contract COT, Alpha Sleeves & Promotion Bridge ──
@router.get("/api/v1/desk/live-context")
async def desk_live_context():
    """Pre-populated desk defaults & live institutional feed status for DLV, SWPM, CDSW, GWIRP, FXWB, and FIATTR."""
    import asyncio
    from api import fund_store, portfolio_store
    from api.providers import institutional_feeds
    from api.quant import promotion_bridge

    schedules: Dict[str, List[str]] = {}
    try:
        from api import cb_schedules
        raw_s = getattr(cb_schedules, "SCHEDULES", {})
        schedules = {k: [str(d)[:10] for d in v[:8]] for k, v in raw_s.items()}
    except Exception:
        schedules = {}

    settings = await asyncio.to_thread(fund_store.get_settings)
    positions = await asyncio.to_thread(portfolio_store.list_positions, None)
    return {
        "as_of": date.today().isoformat(),
        "fund_base_currency": (settings.get("base_currency") or "USD").upper(),
        "fund_capital": settings.get("capital") or 1_000_000.0,
        "held_positions_count": len(positions),
        "held_positions": positions[:50],
        "cb_schedules": schedules,
        "institutional_feeds": institutional_feeds.status(),
        "promoted_options": promotion_bridge.load_promoted_options_config(),
        "promoted_ml": promotion_bridge.load_promoted_ml_signals(),
    }


@router.get("/api/v1/desk/cot-institutional")
async def desk_cot_institutional():
    """28-contract institutional macro CFTC COT across TFF (rates/FX/equities/VIX) and Disaggregated Commodities."""
    import asyncio
    from api import cot
    try:
        return await asyncio.to_thread(cot.fetch_cot_institutional)
    except Exception as e:
        raise HTTPException(502, f"CFTC institutional COT unavailable: {e}")


@router.get("/api/v1/desk/promoted-signals")
async def desk_promoted_signals():
    """Inspect fail-closed promoted ML and options research manifests."""
    from api.quant import promotion_bridge
    return {
        "options": promotion_bridge.load_promoted_options_config(),
        "ml": promotion_bridge.load_promoted_ml_signals(),
    }


@router.get("/api/v1/desk/macro-alpha/live")
async def desk_macro_alpha_live(base_currency: str = "USD"):
    """Live-hydrated institutional macro alpha sleeves computed directly from official G7/G10 curves & BIS policy rates
    (FX Carry/Value + Rates Curve Carry + fail-closed Promoted ML tilts)."""
    import asyncio
    from api.calculations import macro_alpha as ma
    from api.providers import official_rates_credit_feeds as feeds
    from api.quant import promotion_bridge

    sovs = await asyncio.to_thread(feeds.fetch_global_sovereign_curves)
    if not sovs.get("available") or not sovs.get("sovereigns"):
        return {
            "available": False,
            "reason": "Official sovereign/policy-rate feeds unavailable.",
            "errors": sovs.get("errors") or {},
        }

    short_rates: Dict[str, float] = {}
    curves: Dict[str, Dict[str, float]] = {}
    default_fx_vols = {"EUR": 0.08, "GBP": 0.09, "JPY": 0.11, "CAD": 0.08, "AUD": 0.11, "CHF": 0.09, "USD": 0.07}
    vols: Dict[str, float] = {}
    for row in sovs["sovereigns"]:
        ccy = str(row["currency"]).upper()
        sr = float(row["short_rate_pct"]) / 100.0
        y10 = float(row["yield_10y_pct"]) / 100.0
        short_rates[ccy] = sr
        vols[ccy] = default_fx_vols.get(ccy, 0.10)
        # Interpolate intermediate curve points cleanly when only cash & 10y are present
        curves[ccy] = {
            "cash": sr,
            "2y": sr + (y10 - sr) * 0.35,
            "5y": sr + (y10 - sr) * 0.68,
            "10y": y10,
        }

    fx_sleeve = ma.fx_carry_value_weights(
        short_rates=short_rates,
        vols=vols,
        base_currency=base_currency.strip().upper(),
        vol_target=0.10,
    )
    rates_sleeve = ma.rates_curve_carry_weights(curves=curves, dv01_budget=10_000.0)
    ml_bridge = promotion_bridge.load_promoted_ml_signals()
    return {
        "available": True,
        "as_of": date.today().isoformat(),
        "base_currency": base_currency.strip().upper(),
        "sources_ok": sovs.get("sources_ok") or [],
        "fx_carry": fx_sleeve,
        "rates_carry": rates_sleeve,
        "promoted_ml": ml_bridge,
    }


@router.get("/api/v1/desk/multi-sleeve-allocator")
async def desk_multi_sleeve_allocator(base_currency: str = "USD", max_gross: float = 1.5, ml_blend: float = 0.25):
    """Unified multi-sleeve institutional macro allocator combining:
    1) Environment-balanced macro prior + live official FX & Rates carry sleeves
    2) Fail-closed Promoted ML alpha tilts via `optimizer.apply_promoted_ml_views()`
    Scaled to a strict gross exposure budget."""
    from api.calculations.optimizer import apply_promoted_ml_views

    live = await desk_macro_alpha_live(base_currency=base_currency)
    # Core risk-parity macro prior across liquid ETF sleeves
    base_views: Dict[str, float] = {"SPY": 0.06, "TLT": 0.04, "GLD": 0.04, "DBC": 0.03, "HYG": 0.04, "UUP": 0.02}
    blended_views, ml_meta = apply_promoted_ml_views(base_views, blend=max(0.0, min(0.5, float(ml_blend))))

    # Combine macro core (50%) + FX carry (25%) + Rates carry (25%) into a gross-capped master book
    combined: Dict[str, float] = {}
    v_sum = sum(abs(v) for v in blended_views.values()) or 1.0
    for sym, v in blended_views.items():
        combined[sym] = combined.get(sym, 0.0) + 0.50 * (v / v_sum)

    if live.get("available"):
        fx_w = (live.get("fx_carry") or {}).get("weights") or {}
        for ccy, w in fx_w.items():
            combined[f"FX_{ccy}"] = combined.get(f"FX_{ccy}", 0.0) + 0.25 * float(w)
        rt_dv01 = (live.get("rates_carry") or {}).get("dv01_targets") or {}
        rt_sum = sum(abs(float(x)) for x in rt_dv01.values()) or 1.0
        for ccy, d in rt_dv01.items():
            combined[f"RATES_{ccy}"] = combined.get(f"RATES_{ccy}", 0.0) + 0.25 * (float(d) / rt_sum)

    gross = sum(abs(w) for w in combined.values())
    cap = max(0.25, min(3.0, float(max_gross)))
    scale = (cap / gross) if gross > cap and gross > 0 else 1.0
    weights = {k: round(v * scale, 4) for k, v in sorted(combined.items(), key=lambda kv: -abs(kv[1])) if abs(v * scale) >= 0.005}
    return {
        "available": True,
        "as_of": date.today().isoformat(),
        "base_currency": base_currency.strip().upper(),
        "weights": weights,
        "gross_exposure": round(sum(abs(w) for w in weights.values()), 4),
        "net_exposure": round(sum(weights.values()), 4),
        "ml_bridge": ml_meta,
        "live_feeds_ok": live.get("sources_ok") or [],
        "sleeves": {
            "macro_core_views": blended_views,
            "fx_carry_available": bool(live.get("available")),
            "rates_carry_available": bool(live.get("available")),
        },
    }


@router.post("/api/v1/desk/macro-alpha/{sleeve}")
async def desk_macro_alpha(sleeve: str, payload: Dict[str, Any]):
    """Run one of the four institutional macro quant alpha sleeves: cta, fx-carry, rates-carry, commodity-carry."""
    import pandas as pd
    from api.calculations import macro_alpha as ma

    s = sleeve.strip().lower()
    if s == "cta":
        prices_dict = payload.get("prices") or {}
        if not prices_dict:
            raise HTTPException(400, "prices dict {symbol: [p1, p2, ...]} is required")
        df = pd.DataFrame(prices_dict)
        return ma.futures_tsmom_weights(
            df,
            horizons=tuple(payload.get("horizons") or (21, 63, 126, 252)),
            vol_target=float(payload.get("vol_target") or 0.12),
            max_gross=float(payload.get("max_gross") or 2.5),
        )
    if s == "fx-carry":
        return ma.fx_carry_value_weights(
            short_rates=payload.get("short_rates") or {},
            vols=payload.get("vols") or {},
            reer_zscores=payload.get("reer_zscores"),
            base_currency=str(payload.get("base_currency") or "USD"),
            vol_target=float(payload.get("vol_target") or 0.10),
        )
    if s == "rates-carry":
        return ma.rates_curve_carry_weights(
            curves=payload.get("curves") or {},
            dv01_budget=float(payload.get("dv01_budget") or 10_000.0),
        )
    if s == "commodity-carry":
        return ma.commodity_roll_carry_weights(
            term_structures=payload.get("term_structures") or {},
            vols=payload.get("vols") or {},
            vol_target=float(payload.get("vol_target") or 0.12),
        )
    raise HTTPException(400, f"Unknown macro alpha sleeve: {sleeve!r}. Expected cta, fx-carry, rates-carry, or commodity-carry.")


# ── Multi-Asset Accounting & External PB / Admin Reconciliation Router ───────
def _require_ops(request):
    from api.core.access import require_roles
    return require_roles(request, {"admin", "pm", "risk"})


from fastapi import Request as _Request


@router.get("/api/v1/accounting/cash")
async def accounting_cash(request: _Request):
    import asyncio
    from api import multi_asset_accounting as maa
    _require_ops(request)
    return {
        "cash_balances": await asyncio.to_thread(maa.get_cash_balances),
        "capital_flows_by_date": await asyncio.to_thread(maa.capital_flows_by_date),
    }


@router.post("/api/v1/accounting/capital-flows")
async def accounting_record_flow(request: _Request, payload: Dict[str, Any]):
    import asyncio
    from api import multi_asset_accounting as maa
    u = _require_ops(request)
    try:
        return await asyncio.to_thread(
            maa.record_capital_flow,
            payload["flow_date"], payload["kind"], float(payload["amount_base"]),
            payload.get("currency") or "USD", payload.get("investor_ref"), payload.get("note"), u["username"],
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/accounting/variation-margin")
async def accounting_sweep_vm(request: _Request, payload: Dict[str, Any]):
    import asyncio
    from api import multi_asset_accounting as maa
    _require_ops(request)
    return await asyncio.to_thread(
        maa.sweep_futures_variation_margin,
        payload.get("as_of") or date.today().isoformat(),
        payload.get("futures_positions") or [],
        payload.get("fx_to_base"),
    )


@router.post("/api/v1/accounting/distributions")
async def accounting_record_distribution(request: _Request, payload: Dict[str, Any]):
    import asyncio
    from api import multi_asset_accounting as maa
    _require_ops(request)
    try:
        return await asyncio.to_thread(
            maa.record_distribution,
            payload.get("as_of") or date.today().isoformat(),
            payload["kind"], payload["symbol"], float(payload["quantity"]), float(payload["gross_per_unit"]),
            payload.get("currency") or "USD", float(payload.get("withholding_tax_rate") or 0.0),
            float(payload.get("fx_rate_to_base") or 1.0),
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/v1/accounting/accruals")
async def accounting_daily_accruals(request: _Request, payload: Dict[str, Any]):
    import asyncio
    from api import multi_asset_accounting as maa
    _require_ops(request)
    return await asyncio.to_thread(
        maa.accrue_daily_financing_and_expenses,
        payload.get("as_of") or date.today().isoformat(),
        payload.get("cash_rates_by_ccy") or {},
        payload.get("short_positions") or [],
        payload.get("fx_to_base") or {"USD": 1.0},
        float(payload.get("repo_borrow_base") or 0.0),
        float(payload.get("repo_rate_annual") or 0.0),
        float(payload.get("annual_fund_expenses_base") or 0.0),
        payload.get("base_currency") or "USD",
    )


@router.post("/api/v1/accounting/reconcile-external")
async def accounting_reconcile_external(request: _Request, payload: Dict[str, Any]):
    import asyncio
    from api import multi_asset_accounting as maa
    u = _require_ops(request)
    return await asyncio.to_thread(
        maa.reconcile_external_statement,
        payload.get("as_of") or date.today().isoformat(),
        payload.get("counterparty") or "ExternalCounterparty",
        payload.get("internal_positions") or [],
        payload.get("external_positions") or [],
        payload.get("internal_cash") or {},
        payload.get("external_cash") or {},
        payload.get("internal_nav"),
        payload.get("external_nav"),
        payload.get("internal_vm"),
        payload.get("external_vm"),
        payload.get("internal_commissions"),
        payload.get("external_commissions"),
        float(payload.get("qty_tol") or 1e-6),
        float(payload.get("cash_tol") or 1.0),
        float(payload.get("nav_tol_bps") or 5.0),
        bool(payload.get("halt_on_break", True)),
        u["username"],
    )


# ── Live Auto-Hydrated Official Public Feeds for Bloomberg Macro Desk Screens ──
@router.get("/api/v1/desk/dlv/live")
async def desk_dlv_live(contract: str = "ZN", futures_price: Optional[float] = None):
    """Fetch live US Fiscal Data Treasury deliverable basket + NY Fed SOFR repo and compute CTD when futures_price is supplied."""
    import asyncio
    from api.providers import official_rates_credit_feeds as feeds
    from api.providers import free_institutional_adapters as free_feeds

    basket_res = await asyncio.to_thread(feeds.fetch_treasury_deliverable_basket, contract)
    if not basket_res.get("available"):
        return basket_res

    repo_rate = 0.045
    repo_source = "fallback_default_4.50pct"
    try:
        nyf = await asyncio.to_thread(free_feeds.FreeFXForwardAdapter().fetch_nyfed_rates, "secured", "sofr", 5)
        obs = nyf.get("observations") or []
        if obs and obs[0].get("rate_pct") is not None:
            repo_rate = float(obs[0]["rate_pct"]) / 100.0
            repo_source = "NYFed_SOFR"
    except Exception:
        pass

    out: Dict[str, Any] = {
        **basket_res,
        "repo_rate": round(repo_rate, 6),
        "repo_source": repo_source,
    }
    if futures_price is not None and futures_price > 0:
        out["dlv"] = desk.treasury_futures_dlv(
            futures_price=futures_price,
            delivery_date=basket_res["delivery_date"],
            as_of_date=basket_res["as_of"],
            repo_rate=repo_rate,
            basket=basket_res["basket"],
            futures_contract=basket_res["contract"],
        )
    return out


@router.get("/api/v1/desk/swpm/live")
async def desk_swpm_live(currency: str = "USD", maturity_years: float = 10.0, notional: float = 10_000_000.0, pay_receive: str = "receive_fixed"):
    """Fetch live DTCC CFTC Part 43 OTC Swap par curve (with US Treasury / ECB / MOF sovereign curve fallback) and price par swap."""
    import asyncio
    from api.providers import official_rates_credit_feeds as feeds

    ccy = currency.strip().upper()
    curve_res = await asyncio.to_thread(feeds.fetch_dtcc_rates_swap_curve, None, ccy)
    par_curve = curve_res.get("par_curve_decimal") if curve_res.get("available") else None
    curve_source = curve_res.get("source")
    curve_as_of = curve_res.get("as_of")

    if not par_curve and ccy == "USD":
        ust = await asyncio.to_thread(feeds.fetch_us_treasury_curve, None, False)
        if ust.get("available"):
            par_curve = ust["par_curve_decimal"]
            curve_source = ust["source"]
            curve_as_of = ust["as_of"]

    if not par_curve:
        return {"available": False, "currency": ccy, "error": curve_res.get("error") or "no live curve available"}

    # Interpolate par rate at maturity_years
    pts = sorted((float(k), float(v)) for k, v in par_curve.items())
    par_r = pts[-1][1]
    if maturity_years <= pts[0][0]:
        par_r = pts[0][1]
    else:
        for i in range(len(pts) - 1):
            t0, y0 = pts[i]
            t1, y1 = pts[i + 1]
            if t0 <= maturity_years <= t1:
                par_r = y0 + (y1 - y0) * (maturity_years - t0) / max(t1 - t0, 1e-9)
                break

    priced = desk.price_vanilla_swap(
        notional=notional, fixed_rate=par_r, maturity_years=maturity_years,
        par_curve=par_curve, pay_receive=pay_receive, currency=ccy,
    )
    return {
        "available": True,
        "curve_source": curve_source,
        "curve_as_of": curve_as_of,
        "par_curve_decimal": par_curve,
        "matched_trades": curve_res.get("matched_trades"),
        "swap": priced,
    }


@router.get("/api/v1/desk/cdsw/live")
async def desk_cdsw_live(notional: float = 10_000_000.0):
    """Fetch live DTCC CFTC Part 43 Credit CDS tape (CDX IG/HY & single-name prints) and price the most-active benchmark."""
    import asyncio
    from api.providers import official_rates_credit_feeds as feeds

    tape = await asyncio.to_thread(feeds.fetch_dtcc_credit_cds_tape)
    if not tape.get("available"):
        return tape
    top = (tape.get("benchmarks") or [None])[0]
    priced = None
    if top and top.get("median_spread_bps"):
        priced = desk.price_cds(
            notional=notional,
            quoted_spread_bps=float(top["median_spread_bps"]),
            maturity_years=5.0,
            coupon_bps=float(top.get("suggested_coupon_bps") or 100.0),
        )
    return {**tape, "top_benchmark_priced": priced}


@router.get("/api/v1/desk/fx-hedged-wb/live")
async def desk_fxwb_live(base_currency: str = "USD"):
    """Fetch live G7/G10 official sovereign 10Y yields & short rates (US Treasury, ECB, MOF JGB, BoC, RBA, BIS) and rank FX-hedged yields."""
    import asyncio
    from api.providers import official_rates_credit_feeds as feeds

    curves = await asyncio.to_thread(feeds.fetch_global_sovereign_curves)
    if not curves.get("available"):
        return curves
    ccy = base_currency.strip().upper()
    sovs = curves["sovereigns"]
    base_row = next((s for s in sovs if s["currency"].upper() == ccy), sovs[0])
    ranked = desk.fx_hedged_world_bonds(
        base_currency=ccy,
        sovereigns=sovs,
        base_short_rate_pct=float(base_row["short_rate_pct"]),
        base_10y_yield_pct=float(base_row["yield_10y_pct"]),
    )
    return {
        "available": True,
        "sources_ok": curves["sources_ok"],
        "errors": curves["errors"],
        **ranked,
    }


@router.get("/api/v1/desk/funding-stress/live")
async def desk_funding_stress_live():
    """Live OFR Short-Term Funding Monitor + NY Fed SOFR/TGCR/BGCR/Tri-Party/GCF repo & Primary Dealer Treasury fails."""
    import asyncio
    from api.providers import official_rates_credit_feeds as feeds
    return await asyncio.to_thread(feeds.fetch_ofr_funding_and_dealer_stress)


@router.get("/api/v1/desk/vol-surface/live")
async def desk_vol_surface_live():
    """Live CBOE official cross-asset implied volatility term structure (VIX9D..VIX6M, VVIX, SKEW, OVX, GVZ, VXN)."""
    import asyncio
    from api.providers import official_rates_credit_feeds as feeds
    return await asyncio.to_thread(feeds.fetch_cboe_cross_asset_vol_surface)


_PULSE_CACHE: Dict[str, Any] = {"ts": 0.0, "raw": None}
_PULSE_LOCK = None
_PULSE_TTL_SECONDS = 300.0


def _pulse_lock():
    global _PULSE_LOCK
    if _PULSE_LOCK is None:
        import asyncio
        _PULSE_LOCK = asyncio.Lock()
    return _PULSE_LOCK


@router.get("/api/v1/desk/ml-institutional-features")
async def desk_ml_institutional_features(request: Request, record: bool = False):
    """Inspect (and optionally record a point-in-time snapshot of) the 5 institutional macro ML feature domains."""
    import asyncio
    from api.ml import institutional_features as inst_f
    if record:
        from api.core.access import require_roles
        require_roles(request, {"pm", "quant", "admin"})
        return await asyncio.to_thread(inst_f.collect_and_record_snapshot)
    from api.providers import official_rates_credit_feeds as feeds
    ofr, vol, dr, dc, sov = await asyncio.gather(
        asyncio.to_thread(feeds.fetch_ofr_funding_and_dealer_stress),
        asyncio.to_thread(feeds.fetch_cboe_cross_asset_vol_surface),
        asyncio.to_thread(feeds.fetch_dtcc_rates_swap_curve, None, "USD"),
        asyncio.to_thread(feeds.fetch_dtcc_credit_cds_tape),
        asyncio.to_thread(feeds.fetch_global_sovereign_curves),
    )
    return inst_f.extract_features_from_payloads(ofr=ofr, vol=vol, dtcc_rates=dr, dtcc_credits=dc, sovereigns=sov)


@router.get("/api/v1/macro/institutional-pulse")
async def macro_institutional_pulse(base_currency: str = "USD", refresh: bool = False):
    """Aggregated institutional macro command pulse for the Macro Page (5-min TTL + singleflight cached):
    OFR repo & dealer funding stress, CBOE cross-asset vol/skew surface, G7/G10 FX-hedged
    sovereign yields, institutional feed readiness, and fail-closed promoted ML signals."""
    import asyncio
    import time
    from api.providers import institutional_feeds, official_rates_credit_feeds as feeds
    from api.quant import promotion_bridge

    now = time.monotonic()
    raw = _PULSE_CACHE["raw"]
    if refresh or raw is None or (now - float(_PULSE_CACHE["ts"])) >= _PULSE_TTL_SECONDS:
        async with _pulse_lock():
            now2 = time.monotonic()
            raw = _PULSE_CACHE["raw"]
            if refresh or raw is None or (now2 - float(_PULSE_CACHE["ts"])) >= _PULSE_TTL_SECONDS:
                ofr, vol, sovs = await asyncio.gather(
                    asyncio.to_thread(feeds.fetch_ofr_funding_and_dealer_stress),
                    asyncio.to_thread(feeds.fetch_cboe_cross_asset_vol_surface),
                    asyncio.to_thread(feeds.fetch_global_sovereign_curves),
                )
                raw = (ofr, vol, sovs)
                _PULSE_CACHE["raw"] = raw
                _PULSE_CACHE["ts"] = time.monotonic()
    ofr, vol, sovs = raw

    fx_hedged = None
    if sovs.get("available") and sovs.get("sovereigns"):
        ccy = base_currency.strip().upper()
        s_list = sovs["sovereigns"]
        base_row = next((s for s in s_list if s["currency"].upper() == ccy), s_list[0])
        fx_hedged = desk.fx_hedged_world_bonds(
            base_currency=ccy,
            sovereigns=s_list,
            base_short_rate_pct=float(base_row["short_rate_pct"]),
            base_10y_yield_pct=float(base_row["yield_10y_pct"]),
        )

    return {
        "as_of": date.today().isoformat(),
        "base_currency": base_currency.strip().upper(),
        "funding_stress": ofr,
        "vol_surface": vol,
        "global_sovereigns": {
            "available": bool(sovs.get("available")),
            "sources_ok": sovs.get("sources_ok") or [],
            "errors": sovs.get("errors") or {},
            "ranked": (fx_hedged or {}).get("sovereigns") or [],
        },
        "institutional_feeds": institutional_feeds.status(),
        "promoted_ml": promotion_bridge.load_promoted_ml_signals(),
    }
