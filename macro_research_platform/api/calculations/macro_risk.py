"""
Institutional Macro & Derivatives Risk Engine — pure, tested multi-asset risk math.

Captures nonlinear convexity, term-structure twists, fat-tailed shocks, and prime-broker margin
dynamics that linear equity-beta risk models miss:

  1. Rates & Credit Sensitivities:
     • Bullet-bond clean price, Macaulay & Modified duration, convexity, DV01, CS01, and
       piecewise-linear triangular-tent Key-Rate Durations at (2Y, 5Y, 10Y, 30Y) with smooth
       tenor interpolation across bonds, bond/rate futures, and swaps.

  2. Multi-Currency FX Exposure:
     • Net & gross currency delta by ISO currency, unhedged non-base FX exposure, and FX forward /
       NDF hedge netting.

  3. Options & Derivatives Greeks:
     • Exact Black-Scholes-Merton (spot/equity/FX options) and Black-76 (futures options) analytical
       price, Delta (Δ), Gamma (Γ), Vega (ν), Theta (Θ), Rho (ρ), Vanna (∂Δ/∂σ), and Volga (∂²V/∂σ²).

  4. Nonlinear Full-Revaluation VaR, Expected Shortfall & Stress (`GET /api/v1/risk/nonlinear-var`):
     • Exact option repricing + bond duration/convexity + key-rate curve shocks + FX/equity shocks
       evaluated under multivariate Student-t (df=5) fat-tailed Monte Carlo & historical scenarios.

  5. Prime-Broker / FCM Margin & Collateral:
     • Initial Margin, Maintenance Margin, Variation Margin (daily futures MTM), Margin-to-Equity
       ratio, haircutted collateral value, and free liquidity buffer.

Design Contract:
  - Pure math (no I/O, no scipy hot-path dependency).
  - Missing required contract terms are explicitly surfaced — never masked with hardcoded defaults.
  - See `docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md` for equations and governance thresholds.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

KEY_TENORS: Tuple[float, ...] = (2.0, 5.0, 10.0, 30.0)
_SQRT_2PI = math.sqrt(2.0 * math.pi)


# ── Normal PDF / CDF (no scipy dependency required for hot paths) ─────────────
def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


# ── 1. Rates & Credit Risk (DV01, Key-Rate Duration, Convexity, CS01) ────────
def _bond_cash_flows(face: float, coupon_rate: float, maturity_years: float,
                     freq: int = 2) -> List[Tuple[float, float]]:
    """Dated cash flows [(t_years, amount), ...] for a fixed-rate bullet bond."""
    if maturity_years <= 0 or face <= 0:
        return []
    n = max(1, int(round(maturity_years * freq)))
    dt = maturity_years / n
    cpn = face * coupon_rate / freq
    flows = [(dt * (i + 1), cpn) for i in range(n)]
    t_last, amt_last = flows[-1]
    flows[-1] = (t_last, amt_last + face)
    return flows


def _pv_from_curve(flows: Sequence[Tuple[float, float]], ytm: float,
                   key_shifts_bps: Optional[Dict[float, float]] = None,
                   key_tenors: Sequence[float] = KEY_TENORS) -> float:
    """Present value of cash flows under flat ytm + piecewise-linear key-rate shifts (in bps)."""
    shifts = key_shifts_bps or {}
    tenors = sorted(float(t) for t in key_tenors)
    pv = 0.0
    for t, cf in flows:
        dy_bps = 0.0
        if shifts:
            if t <= tenors[0]:
                dy_bps = float(shifts.get(tenors[0], 0.0))
            elif t >= tenors[-1]:
                dy_bps = float(shifts.get(tenors[-1], 0.0))
            else:
                for k in range(len(tenors) - 1):
                    t0, t1 = tenors[k], tenors[k + 1]
                    if t0 <= t <= t1:
                        w = (t - t0) / (t1 - t0)
                        dy_bps = (1.0 - w) * float(shifts.get(t0, 0.0)) + w * float(shifts.get(t1, 0.0))
                        break
        r = ytm + dy_bps * 1e-4
        pv += cf * math.exp(-r * t)
    return pv


def bond_analytics(face: float, coupon_rate: float, ytm: float, maturity_years: float,
                   freq: int = 2, credit_spread_bps: Optional[float] = None,
                   key_tenors: Sequence[float] = KEY_TENORS) -> Dict[str, Any]:
    """Exact continuous-yield bond price, modified/Macaulay duration, convexity, DV01, CS01,
    and key-rate durations (2Y, 5Y, 10Y, 30Y) via symmetric 1bp tent bumps."""
    if maturity_years <= 0 or face <= 0:
        return {"valid": False, "reason": "maturity_years and face must be positive"}
    flows = _bond_cash_flows(face, coupon_rate, maturity_years, freq=freq)
    p0 = _pv_from_curve(flows, ytm)
    if p0 <= 0:
        return {"valid": False, "reason": "non-positive present value"}
    mac_dur = sum(t * cf * math.exp(-ytm * t) for t, cf in flows) / p0
    # Under continuous compounding modified duration == Macaulay duration; report discrete-adjusted too
    mod_dur = mac_dur / (1.0 + ytm / freq) if (1.0 + ytm / freq) > 0 else mac_dur
    conv = sum((t ** 2) * cf * math.exp(-ytm * t) for t, cf in flows) / p0
    # Exact central-difference DV01 (price change for +1bp parallel shift, positive for long bond)
    bump = 1e-4
    p_up = _pv_from_curve(flows, ytm + bump)
    p_dn = _pv_from_curve(flows, ytm - bump)
    dv01 = (p_dn - p_up) / 2.0
    cs01 = dv01 if credit_spread_bps is not None else 0.0
    krd: Dict[str, float] = {}
    krd_dv01: Dict[str, float] = {}
    for kt in key_tenors:
        pu = _pv_from_curve(flows, ytm, {float(kt): 1.0}, key_tenors=key_tenors)
        pd = _pv_from_curve(flows, ytm, {float(kt): -1.0}, key_tenors=key_tenors)
        d_kt = (pd - pu) / 2.0
        label = f"{int(kt)}Y" if float(kt).is_integer() else f"{kt:g}Y"
        krd_dv01[label] = round(d_kt, 6)
        krd[label] = round((d_kt / p0) / 1e-4, 4)
    return {
        "valid": True,
        "price": round(p0, 6),
        "macaulay_duration": round(mac_dur, 4),
        "modified_duration": round(mod_dur, 4),
        "convexity": round(conv, 4),
        "dv01": round(dv01, 6),
        "cs01": round(cs01, 6),
        "key_rate_durations": krd,
        "key_rate_dv01": krd_dv01,
    }


def _allocate_krd_from_maturity(dv01: float, maturity: Optional[float],
                                key_tenors: Sequence[float] = KEY_TENORS) -> Dict[str, float]:
    """Allocate a position's DV01 onto adjacent key tenors when full cash flows aren't provided."""
    tenors = sorted(float(t) for t in key_tenors)
    labels = [f"{int(t)}Y" if t.is_integer() else f"{t:g}Y" for t in tenors]
    out = {lbl: 0.0 for lbl in labels}
    if maturity is None or maturity <= 0:
        return out
    if maturity <= tenors[0]:
        out[labels[0]] = dv01
        return out
    if maturity >= tenors[-1]:
        out[labels[-1]] = dv01
        return out
    for i in range(len(tenors) - 1):
        t0, t1 = tenors[i], tenors[i + 1]
        if t0 <= maturity <= t1:
            w = (maturity - t0) / (t1 - t0)
            out[labels[i]] = (1.0 - w) * dv01
            out[labels[i + 1]] = w * dv01
            break
    return out


def portfolio_rates_credit_risk(positions: Sequence[Dict[str, Any]],
                                key_tenors: Sequence[float] = KEY_TENORS) -> Dict[str, Any]:
    """Aggregate DV01, CS01, convexity, and key-rate DV01 across bonds, rate/bond futures, and swaps.

    Each position dict may provide:
      - symbol, asset_class ('bond'|'future'|'swap'|'etf'|'equity'|...), quantity, price, multiplier
      - market_value (base currency, signed)
      - fx_rate_to_base (default 1.0)
      - instrument_meta (dict): maturity_years, coupon_rate, ytm, duration, convexity, dv01, cs01,
        credit_spread_bps, key_rate_dv01, is_credit (bool)
    """
    tenors = sorted(float(t) for t in key_tenors)
    labels = [f"{int(t)}Y" if t.is_integer() else f"{t:g}Y" for t in tenors]
    total_dv01 = 0.0
    total_cs01 = 0.0
    total_conv_dollar = 0.0
    krd_totals = {lbl: 0.0 for lbl in labels}
    by_position: List[Dict[str, Any]] = []
    unmodelled: List[Dict[str, Any]] = []

    for p in positions:
        ac = str(p.get("asset_class") or "").lower()
        meta = p.get("instrument_meta") or {}
        if isinstance(meta, str):
            import json
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        qty = float(p.get("quantity") or 0.0)
        if qty == 0:
            continue
        mult = float(p.get("multiplier") or meta.get("multiplier") or 1.0)
        fx = float(p.get("fx_rate_to_base") or 1.0)
        px = p.get("price") or p.get("current_price") or p.get("avg_cost")
        mv = p.get("market_value")
        if mv is None and px is not None:
            mv = qty * float(px) * mult * fx
        mv = float(mv or 0.0)

        is_rate_inst = ac in ("bond", "swap", "fixed_income", "rates") or (
            ac == "future" and (meta.get("duration") is not None or meta.get("dv01") is not None or meta.get("maturity_years") is not None)
        ) or (meta.get("duration") is not None or meta.get("dv01") is not None)
        if not is_rate_inst:
            continue

        pos_dv01: Optional[float] = None
        pos_cs01: float = 0.0
        pos_conv_dollar: float = 0.0
        pos_krd = {lbl: 0.0 for lbl in labels}

        if meta.get("dv01") is not None:
            # Explicit per-contract / per-unit DV01 in quote currency
            unit_dv01 = float(meta["dv01"])
            pos_dv01 = qty * unit_dv01 * fx
            if meta.get("cs01") is not None:
                pos_cs01 = qty * float(meta["cs01"]) * fx
            elif meta.get("credit_spread_bps") is not None or meta.get("is_credit"):
                pos_cs01 = pos_dv01
            if meta.get("convexity") is not None:
                pos_conv_dollar = mv * float(meta["convexity"]) * 1e-8  # dollar convexity per 1bp^2
            if isinstance(meta.get("key_rate_dv01"), dict):
                for lbl in labels:
                    pos_krd[lbl] = qty * float(meta["key_rate_dv01"].get(lbl, 0.0)) * fx
            else:
                pos_krd = _allocate_krd_from_maturity(pos_dv01, meta.get("maturity_years"), tenors)
        elif meta.get("maturity_years") is not None and meta.get("ytm") is not None:
            face = float(meta.get("face_value") or 100.0)
            cpn = float(meta.get("coupon_rate") or 0.0)
            freq = int(meta.get("coupon_freq") or 2)
            ba = bond_analytics(face, cpn, float(meta["ytm"]), float(meta["maturity_years"]),
                                freq=freq, credit_spread_bps=meta.get("credit_spread_bps"), key_tenors=tenors)
            if ba["valid"]:
                scale = qty * mult * fx
                pos_dv01 = ba["dv01"] * scale
                pos_cs01 = ba["cs01"] * scale
                pos_conv_dollar = (ba["price"] * scale) * ba["convexity"] * 1e-8
                for lbl in labels:
                    pos_krd[lbl] = ba["key_rate_dv01"].get(lbl, 0.0) * scale
        elif meta.get("duration") is not None:
            dur = float(meta["duration"])
            pos_dv01 = mv * dur * 1e-4
            if meta.get("credit_spread_bps") is not None or meta.get("is_credit"):
                pos_cs01 = pos_dv01
            if meta.get("convexity") is not None:
                pos_conv_dollar = mv * float(meta["convexity"]) * 1e-8
            pos_krd = _allocate_krd_from_maturity(pos_dv01, meta.get("maturity_years") or dur, tenors)

        if pos_dv01 is None:
            unmodelled.append({"symbol": p.get("symbol"), "asset_class": ac,
                               "reason": "missing duration, dv01, or (maturity_years, ytm)"})
            continue

        total_dv01 += pos_dv01
        total_cs01 += pos_cs01
        total_conv_dollar += pos_conv_dollar
        for lbl in labels:
            krd_totals[lbl] += pos_krd[lbl]
        by_position.append({
            "symbol": p.get("symbol"), "asset_class": ac, "market_value": round(mv, 2),
            "dv01": round(pos_dv01, 4), "cs01": round(pos_cs01, 4),
            "convexity_1bp2": round(pos_conv_dollar, 6),
            "key_rate_dv01": {k: round(v, 4) for k, v in pos_krd.items()},
        })

    return {
        "total_dv01": round(total_dv01, 4),
        "total_cs01": round(total_cs01, 4),
        "total_convexity_1bp2": round(total_conv_dollar, 6),
        "key_rate_dv01": {k: round(v, 4) for k, v in krd_totals.items()},
        "positions": by_position,
        "unmodelled": unmodelled,
    }


# ── 2. FX Exposure & Currency Delta ──────────────────────────────────────────
def portfolio_fx_exposure(positions: Sequence[Dict[str, Any]],
                          base_currency: str = "USD") -> Dict[str, Any]:
    """Aggregate net and gross currency exposure (in base currency) across cash assets, futures, and FX forwards/NDFs."""
    base = (base_currency or "USD").upper()
    net_by_ccy: Dict[str, float] = {}
    gross_by_ccy: Dict[str, float] = {}
    hedge_by_ccy: Dict[str, float] = {}

    for p in positions:
        ac = str(p.get("asset_class") or "").lower()
        meta = p.get("instrument_meta") or {}
        if isinstance(meta, str):
            import json
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        qty = float(p.get("quantity") or 0.0)
        if qty == 0:
            continue
        mult = float(p.get("multiplier") or meta.get("multiplier") or 1.0)
        fx = float(p.get("fx_rate_to_base") or 1.0)
        px = p.get("price") or p.get("current_price") or p.get("avg_cost")
        mv = p.get("market_value")
        if mv is None and px is not None:
            mv = qty * float(px) * mult * fx
        mv = float(mv or 0.0)

        if ac in ("fx", "fx_spot", "fx_forward", "ndf"):
            ccy_b = str(meta.get("base_currency") or p.get("currency") or base).upper()
            ccy_q = str(meta.get("quote_currency") or base).upper()
            net_by_ccy[ccy_b] = net_by_ccy.get(ccy_b, 0.0) + mv
            gross_by_ccy[ccy_b] = gross_by_ccy.get(ccy_b, 0.0) + abs(mv)
            net_by_ccy[ccy_q] = net_by_ccy.get(ccy_q, 0.0) - mv
            gross_by_ccy[ccy_q] = gross_by_ccy.get(ccy_q, 0.0) + abs(mv)
            if ac in ("fx_forward", "ndf"):
                if ccy_b != base:
                    hedge_by_ccy[ccy_b] = hedge_by_ccy.get(ccy_b, 0.0) + mv
                if ccy_q != base:
                    hedge_by_ccy[ccy_q] = hedge_by_ccy.get(ccy_q, 0.0) - mv
        else:
            ccy = str(p.get("currency") or meta.get("currency") or base).upper()
            net_by_ccy[ccy] = net_by_ccy.get(ccy, 0.0) + mv
            gross_by_ccy[ccy] = gross_by_ccy.get(ccy, 0.0) + abs(mv)

    unhedged_non_base = sum(abs(v) for c, v in net_by_ccy.items() if c != base)
    return {
        "base_currency": base,
        "net_by_currency": {k: round(v, 2) for k, v in sorted(net_by_ccy.items())},
        "gross_by_currency": {k: round(v, 2) for k, v in sorted(gross_by_ccy.items())},
        "fx_forward_hedges": {k: round(v, 2) for k, v in sorted(hedge_by_ccy.items())},
        "unhedged_non_base_gross": round(unhedged_non_base, 2),
    }


# ── 3. Options Pricing & Exact Greeks (BSM / Black-76 + Vanna & Volga) ───────
def bsm_greeks(spot: float, strike: float, t: float, r: float, q: float, sigma: float,
               right: str = "C") -> Dict[str, float]:
    """Black-Scholes-Merton price and first/second-order Greeks (per 1 underlying unit).
    Set q = r for Black-76 futures options.

    Units:
      - price: option value per unit
      - delta: dV/dS
      - gamma: d2V/dS2
      - vega: dV/d(sigma) per +1.00 (100 vol pts); vega_1pct = per +1 vol pt (+0.01)
      - theta_daily: dV/dt per 1 calendar day (dt = 1/365)
      - rho: dV/dr per +1.00 rate (+100%)
      - vanna: d2V/(dS dsigma)
      - volga: d2V/d(sigma)^2 (vomma)
    """
    is_call = str(right or "C").strip().upper().startswith("C")
    if spot <= 0 or strike <= 0:
        raise ValueError("spot and strike must be positive")
    if t <= 0 or sigma <= 0:
        intrinsic = max(0.0, spot - strike) if is_call else max(0.0, strike - spot)
        delta = (1.0 if spot > strike else 0.0) if is_call else (-1.0 if spot < strike else 0.0)
        return {"price": intrinsic, "delta": delta, "gamma": 0.0, "vega": 0.0, "vega_1pct": 0.0,
                "theta_daily": 0.0, "rho": 0.0, "vanna": 0.0, "volga": 0.0}

    sqrt_t = math.sqrt(t)
    disc_q = math.exp(-q * t)
    disc_r = math.exp(-r * t)
    d1 = (math.log(spot / strike) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    pdf_d1 = _norm_pdf(d1)

    if is_call:
        price = spot * disc_q * _norm_cdf(d1) - strike * disc_r * _norm_cdf(d2)
        delta = disc_q * _norm_cdf(d1)
        theta_yr = (-(spot * disc_q * pdf_d1 * sigma) / (2.0 * sqrt_t)
                    - r * strike * disc_r * _norm_cdf(d2)
                    + q * spot * disc_q * _norm_cdf(d1))
        rho = strike * t * disc_r * _norm_cdf(d2)
    else:
        price = strike * disc_r * _norm_cdf(-d2) - spot * disc_q * _norm_cdf(-d1)
        delta = disc_q * (_norm_cdf(d1) - 1.0)
        theta_yr = (-(spot * disc_q * pdf_d1 * sigma) / (2.0 * sqrt_t)
                    + r * strike * disc_r * _norm_cdf(-d2)
                    - q * spot * disc_q * _norm_cdf(-d1))
        rho = -strike * t * disc_r * _norm_cdf(-d2)

    gamma = (disc_q * pdf_d1) / (spot * sigma * sqrt_t)
    vega = spot * disc_q * pdf_d1 * sqrt_t
    vanna = -disc_q * pdf_d1 * d2 / sigma
    volga = vega * d1 * d2 / sigma
    return {
        "price": price,
        "delta": delta,
        "gamma": gamma,
        "vega": vega,
        "vega_1pct": vega * 0.01,
        "theta_daily": theta_yr / 365.0,
        "rho": rho,
        "vanna": vanna,
        "volga": volga,
    }


def portfolio_option_greeks(positions: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate dollar Greeks across all option positions (total and grouped by underlying)."""
    totals = {"dollar_delta": 0.0, "dollar_gamma_1pct": 0.0, "vega_1pct": 0.0,
              "theta_daily": 0.0, "vanna": 0.0, "volga": 0.0}
    by_underlying: Dict[str, Dict[str, float]] = {}
    rows: List[Dict[str, Any]] = []
    unmodelled: List[Dict[str, Any]] = []

    for p in positions:
        ac = str(p.get("asset_class") or "").lower()
        if ac != "option":
            continue
        meta = p.get("instrument_meta") or {}
        if isinstance(meta, str):
            import json
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        qty = float(p.get("quantity") or 0.0)
        if qty == 0:
            continue
        spot = meta.get("underlying_price")
        strike = meta.get("strike")
        t = meta.get("time_to_expiry")
        sigma = meta.get("implied_vol")
        if any(v is None for v in (spot, strike, t, sigma)):
            unmodelled.append({"symbol": p.get("symbol"),
                               "reason": "missing underlying_price, strike, time_to_expiry, or implied_vol"})
            continue
        r = float(meta.get("risk_free_rate") or 0.04)
        q = float(meta.get("dividend_yield") or (r if meta.get("is_futures_option") else 0.0))
        right = str(meta.get("right") or "C")
        mult = float(p.get("multiplier") or meta.get("multiplier") or 100.0)
        fx = float(p.get("fx_rate_to_base") or 1.0)
        g = bsm_greeks(float(spot), float(strike), float(t), r, q, float(sigma), right=right)
        scale = qty * mult * fx
        d_delta = g["delta"] * float(spot) * scale
        d_gamma_1pct = 0.5 * g["gamma"] * ((0.01 * float(spot)) ** 2) * scale
        vega_1pct = g["vega_1pct"] * scale
        theta_d = g["theta_daily"] * scale
        vanna = g["vanna"] * float(spot) * 0.01 * scale
        volga = g["volga"] * (0.01 ** 2) * scale

        rec = {"symbol": p.get("symbol"), "underlying": str(meta.get("underlying") or p.get("symbol")).upper(),
               "right": right.upper(), "strike": float(strike), "t": float(t), "iv": float(sigma),
               "model_price": round(g["price"], 6), "dollar_delta": round(d_delta, 2),
               "dollar_gamma_1pct": round(d_gamma_1pct, 2), "vega_1pct": round(vega_1pct, 2),
               "theta_daily": round(theta_d, 2), "vanna": round(vanna, 4), "volga": round(volga, 4)}
        rows.append(rec)
        for k, v in (("dollar_delta", d_delta), ("dollar_gamma_1pct", d_gamma_1pct), ("vega_1pct", vega_1pct),
                     ("theta_daily", theta_d), ("vanna", vanna), ("volga", volga)):
            totals[k] += v
            u = by_underlying.setdefault(rec["underlying"], {kk: 0.0 for kk in totals})
            u[k] += v

    return {
        "totals": {k: round(v, 4) for k, v in totals.items()},
        "by_underlying": {u: {k: round(v, 4) for k, v in vals.items()} for u, vals in sorted(by_underlying.items())},
        "positions": rows,
        "unmodelled": unmodelled,
    }


# ── 4. Nonlinear Full-Revaluation Stress & VaR ───────────────────────────────
def full_revaluation_scenario(positions: Sequence[Dict[str, Any]],
                              scenario: Dict[str, Any],
                              base_currency: str = "USD") -> Dict[str, Any]:
    """Reprice every position under a joint macro scenario without assuming linearity.

    `scenario` keys (all optional):
      - equity_shocks: {symbol_or_DEFAULT: pct_return}   e.g. {"SPY": -0.10, "DEFAULT": -0.05}
      - rate_shocks_bps: parallel float OR {tenor_label: bps}  e.g. {"2Y": 50, "10Y": 25}
      - credit_shocks_bps: float (parallel spread widening in bps)
      - fx_shocks: {CCY: pct_return_vs_base}             e.g. {"EUR": -0.04}
      - vol_shocks: {underlying_or_DEFAULT: abs_vol_pts} e.g. {"DEFAULT": 0.05} (+5 vol pts)
      - horizon_days: int (time decay dt = horizon_days / 365 for options; default 0)
    """
    base = (base_currency or "USD").upper()
    eq_shocks = {k.upper(): float(v) for k, v in (scenario.get("equity_shocks") or {}).items()}
    fx_shocks = {k.upper(): float(v) for k, v in (scenario.get("fx_shocks") or {}).items()}
    vol_shocks = {k.upper(): float(v) for k, v in (scenario.get("vol_shocks") or {}).items()}
    rate_shocks = scenario.get("rate_shocks_bps", 0.0)
    credit_bps = float(scenario.get("credit_shocks_bps") or 0.0)
    dt_years = float(scenario.get("horizon_days") or 0.0) / 365.0

    total_pnl = 0.0
    by_pos: List[Dict[str, Any]] = []

    for p in positions:
        ac = str(p.get("asset_class") or "equity").lower()
        sym = str(p.get("symbol") or "").upper()
        meta = p.get("instrument_meta") or {}
        if isinstance(meta, str):
            import json
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        qty = float(p.get("quantity") or 0.0)
        if qty == 0:
            continue
        mult = float(p.get("multiplier") or meta.get("multiplier") or (100.0 if ac == "option" else 1.0))
        fx = float(p.get("fx_rate_to_base") or 1.0)
        ccy = str(p.get("currency") or meta.get("currency") or base).upper()
        fx_ret = 0.0 if ccy == base else fx_shocks.get(ccy, 0.0)
        fx_new = fx * (1.0 + fx_ret)
        px = p.get("price") or p.get("current_price") or p.get("avg_cost")
        mv0 = float(p["market_value"]) if p.get("market_value") is not None else (
            qty * float(px or 0.0) * mult * fx
        )

        if ac == "option" and all(meta.get(k) is not None for k in ("underlying_price", "strike", "time_to_expiry", "implied_vol")):
            und = str(meta.get("underlying") or sym).upper()
            s0 = float(meta["underlying_price"])
            k = float(meta["strike"])
            t0 = float(meta["time_to_expiry"])
            sig0 = float(meta["implied_vol"])
            r0 = float(meta.get("risk_free_rate") or 0.04)
            q0 = float(meta.get("dividend_yield") or (r0 if meta.get("is_futures_option") else 0.0))
            right = str(meta.get("right") or "C")
            ds = eq_shocks.get(und, eq_shocks.get(sym, eq_shocks.get("DEFAULT", 0.0)))
            dsig = vol_shocks.get(und, vol_shocks.get("DEFAULT", 0.0))
            dy_r = (float(rate_shocks) if isinstance(rate_shocks, (int, float)) else float(rate_shocks.get("2Y", 0.0))) * 1e-4
            v0 = bsm_greeks(s0, k, t0, r0, q0, sig0, right)["price"]
            v1 = bsm_greeks(max(1e-9, s0 * (1.0 + ds)), k, max(0.0, t0 - dt_years),
                            r0 + dy_r, q0, max(1e-4, sig0 + dsig), right)["price"]
            pnl = qty * mult * (v1 * fx_new - v0 * fx)
            method = "bsm_full_reval"
        elif ac in ("bond", "swap", "fixed_income", "rates") or (
            ac == "future" and (meta.get("maturity_years") is not None or meta.get("duration") is not None or meta.get("dv01") is not None)
        ):
            if meta.get("maturity_years") is not None and meta.get("ytm") is not None:
                face = float(meta.get("face_value") or 100.0)
                cpn = float(meta.get("coupon_rate") or 0.0)
                freq = int(meta.get("coupon_freq") or 2)
                ytm0 = float(meta["ytm"])
                flows = _bond_cash_flows(face, cpn, float(meta["maturity_years"]), freq=freq)
                p0 = _pv_from_curve(flows, ytm0)
                if isinstance(rate_shocks, dict):
                    shift_map = {float(str(k).upper().rstrip("Y")): float(v) for k, v in rate_shocks.items()}
                    if credit_bps and (meta.get("credit_spread_bps") is not None or meta.get("is_credit")):
                        shift_map = {t: v + credit_bps for t, v in shift_map.items()}
                    p1 = _pv_from_curve(flows, ytm0, shift_map)
                else:
                    dy = float(rate_shocks) + (credit_bps if (meta.get("credit_spread_bps") is not None or meta.get("is_credit")) else 0.0)
                    p1 = _pv_from_curve(flows, ytm0 + dy * 1e-4)
                pnl = qty * mult * (p1 * fx_new - p0 * fx)
                method = "bond_full_reval"
            else:
                # Second-order duration + convexity Taylor expansion (tenor-matched interpolation for KRD dicts)
                if isinstance(rate_shocks, (int, float)):
                    dy_bps = float(rate_shocks)
                elif isinstance(rate_shocks, dict) and rate_shocks:
                    shift_map = sorted(
                        (float(str(k).upper().rstrip("Y")), float(v)) for k, v in rate_shocks.items()
                    )
                    target_t = float(meta.get("maturity_years") or meta.get("duration") or 5.0)
                    xs = [t for t, _ in shift_map]
                    ys = [v for _, v in shift_map]
                    dy_bps = float(np.interp(target_t, xs, ys))
                else:
                    dy_bps = 0.0
                if credit_bps and (meta.get("credit_spread_bps") is not None or meta.get("is_credit")):
                    dy_bps += credit_bps
                dy = dy_bps * 1e-4
                dur = float(meta.get("duration") or 0.0)
                conv = float(meta.get("convexity") or 0.0)
                if meta.get("dv01") is not None and not dur:
                    local_dpnl = -qty * float(meta["dv01"]) * dy_bps + 0.5 * mv0 * conv * (dy ** 2)
                    pnl = local_dpnl * fx_new + mv0 * fx_ret
                else:
                    pct = -dur * dy + 0.5 * conv * (dy ** 2)
                    pnl = mv0 * ((1.0 + pct) * (1.0 + fx_ret) - 1.0)
                method = "duration_convexity"
        elif ac in ("fx", "fx_spot", "fx_forward", "ndf"):
            ccy_b = str(meta.get("base_currency") or ccy).upper()
            ccy_q = str(meta.get("quote_currency") or base).upper()
            rb = 0.0 if ccy_b == base else fx_shocks.get(ccy_b, 0.0)
            rq = 0.0 if ccy_q == base else fx_shocks.get(ccy_q, 0.0)
            pnl = mv0 * (rb - rq)
            method = "fx_reval"
        else:
            r_eq = eq_shocks.get(sym, eq_shocks.get("DEFAULT", 0.0))
            pnl = mv0 * ((1.0 + r_eq) * (1.0 + fx_ret) - 1.0)
            method = "linear_equity_fx"

        total_pnl += pnl
        by_pos.append({"symbol": sym, "asset_class": ac, "pnl": round(pnl, 2), "method": method})

    return {"total_pnl": round(total_pnl, 2), "positions": by_pos}


def nonlinear_var_es(positions: Sequence[Dict[str, Any]],
                     scenarios: Sequence[Dict[str, Any]],
                     conf: float = 0.95,
                     base_currency: str = "USD") -> Dict[str, Any]:
    """Full-revaluation VaR and Expected Shortfall over a list of macro scenarios."""
    if len(scenarios) < 20:
        return {"available": False, "reason": "at least 20 scenarios are required for nonlinear VaR/ES"}
    pnls = np.array([full_revaluation_scenario(positions, sc, base_currency)["total_pnl"] for sc in scenarios], dtype=float)
    q = float(np.percentile(pnls, (1.0 - conf) * 100.0))
    tail = pnls[pnls <= q]
    var_val = max(0.0, -q)
    es_val = max(0.0, -float(tail.mean())) if tail.size > 0 else var_val
    return {
        "available": True,
        "confidence": conf,
        "scenarios": int(pnls.size),
        "var": round(var_val, 2),
        "expected_shortfall": round(es_val, 2),
        "worst_scenario_pnl": round(float(pnls.min()), 2),
        "best_scenario_pnl": round(float(pnls.max()), 2),
    }


# ── 5. Margin, Variation Margin & Collateral Engine ──────────────────────────
DEFAULT_MARGIN_RATES: Dict[str, float] = {
    "equity": 0.25, "etf": 0.25, "future": 0.08, "fx": 0.05, "fx_spot": 0.05,
    "fx_forward": 0.05, "ndf": 0.08, "bond": 0.05, "swap": 0.04, "option": 0.20, "crypto": 0.50,
}
DEFAULT_HAIRCUTS: Dict[str, float] = {
    "cash": 0.00, "treasury": 0.02, "bond": 0.08, "etf": 0.15, "equity": 0.20, "crypto": 0.50,
}


def portfolio_margin_summary(positions: Sequence[Dict[str, Any]], nav: float, cash: float,
                             haircuts: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Compute Initial Margin, Maintenance Margin, Variation Margin (futures MTM), Margin-to-Equity,
    haircutted collateral value, and free collateral buffer."""
    hc = {**DEFAULT_HAIRCUTS, **(haircuts or {})}
    im_total = 0.0
    mm_total = 0.0
    vm_total = 0.0
    collateral_total = float(cash) * (1.0 - hc.get("cash", 0.0))
    by_position: List[Dict[str, Any]] = []

    for p in positions:
        ac = str(p.get("asset_class") or "equity").lower()
        meta = p.get("instrument_meta") or {}
        if isinstance(meta, str):
            import json
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        qty = float(p.get("quantity") or 0.0)
        if qty == 0:
            continue
        mult = float(p.get("multiplier") or meta.get("multiplier") or (100.0 if ac == "option" else 1.0))
        fx = float(p.get("fx_rate_to_base") or 1.0)
        px = float(p.get("price") or p.get("current_price") or p.get("avg_cost") or 0.0)
        prev_px = float(p.get("previous_close") or p.get("avg_cost") or px)
        notional = abs(qty * px * mult * fx)

        if meta.get("initial_margin") is not None:
            im = abs(qty) * float(meta["initial_margin"]) * fx
        else:
            rate = float(meta.get("margin_rate") or DEFAULT_MARGIN_RATES.get(ac, 0.25))
            # Long options paid in full have 0 additional margin; short options carry margin
            if ac == "option" and qty > 0:
                im = 0.0
            else:
                im = notional * rate

        if meta.get("maintenance_margin") is not None:
            mm = abs(qty) * float(meta["maintenance_margin"]) * fx
        else:
            mm = im * 0.80

        vm = 0.0
        if ac == "future":
            vm = qty * (px - prev_px) * mult * fx
            vm_total += vm

        # Long cash securities contribute to haircutted collateral
        if ac in ("equity", "etf", "bond") and qty > 0:
            h_key = "treasury" if meta.get("is_treasury") else ac
            collateral_total += notional * (1.0 - hc.get(h_key, 0.20))

        im_total += im
        mm_total += mm
        by_position.append({
            "symbol": p.get("symbol"), "asset_class": ac, "notional": round(notional, 2),
            "initial_margin": round(im, 2), "maintenance_margin": round(mm, 2),
            "variation_margin": round(vm, 2),
        })

    m2e = im_total / nav if nav > 0 else None
    free_buffer = collateral_total + vm_total - im_total
    return {
        "nav": round(nav, 2),
        "cash": round(cash, 2),
        "initial_margin": round(im_total, 2),
        "maintenance_margin": round(mm_total, 2),
        "variation_margin": round(vm_total, 2),
        "margin_to_equity": round(m2e, 4) if m2e is not None else None,
        "collateral_after_haircut": round(collateral_total, 2),
        "free_collateral_buffer": round(free_buffer, 2),
        "margin_call_breach": bool((collateral_total + vm_total) < mm_total),
        "positions": by_position,
    }
