"""
Bloomberg Macro / Rates / Credit Desk Engines — pure, tested institutional math.

Implements five core institutional fixed-income, rates, credit, FX, and multi-asset attribution
engines modelled on Bloomberg Terminal conventions (zero I/O; explicit inputs; fail-closed validation):

  1. DLV   — US Treasury Futures Cheapest-to-Deliver (CTD):
             • CME 6% semi-annual conversion factor (quarterly-rounded months to maturity)
             • Gross Basis = Dirty/Clean Cash - (Futures × CF)
             • Net Basis (BNOC) = Gross Basis - Carry, where Carry = Accrued/Coupon - Repo Financing
             • Implied Repo Rate: IRR = ((Invoice_Price - Purchase_Dirty) / Purchase_Dirty) × (360 / days)
             • CTD selected by max IRR / min Net Basis; DV01 hedge ratio = (DV01_bond / DV01_CTD) × CF_CTD.

  2. SWPM  — Vanilla IRS / OIS Swap Manager:
             • Exact iterative discount-factor bootstrapping from par swap curve:
               P(T_n) = (1 - S_n · Σ_{i<n} α_i P(T_i)) / (1 + α_n S_n)
             • Full fixed & floating leg cash-flow schedule, NPV, par swap rate, PV01/DV01, convexity,
               key-rate DV01s at (2Y, 5Y, 10Y, 30Y), and parallel/steepener shock matrix.

  3. CDSW  — ISDA Reduced-Form Credit Default Swap Pricer:
             • Constant hazard-rate λ calibrated to market par spread s:
               S(t) = exp(-λ t), RPV01 = Σ α_i D(t_i) S(t_i) + accrual-on-default
             • Protection leg = (1 - R) ∫ D(t) λ S(t) dt; Clean/Dirty upfront points, CS01, JTD, CDS-cash basis.

  4. GWIRP — Global G10 Central Bank OIS-Implied Meeting Path (Fed, ECB, BoE, BoJ, BoC, RBA):
             • Piecewise-constant overnight rate between scheduled MPC dates; extracts implied move (bps),
               25bp hike/cut probabilities, cumulative tightening/easing, and terminal rate.
     FXWB  — FX-Hedged World Sovereign Bond Yields (Covered Interest Parity):
             • Hedged Yield ≈ Foreign 10Y Yield + Annualized FX Forward Pickup (from forward points or
               official short-rate differential r_base - r_foreign).

  5. PORT  — Unified Multi-Asset Performance Attribution (Campisi 2000 + Brinson/FX):
             • Fixed Income = Income Carry + Curve Roll-Down + Parallel Shift (-Dur·Δy + ½Conv·Δy²)
               + Key-Rate Twist + Credit Spread (-SpreadDur·Δs)
             • FX = Spot Return + Interest Carry + Forward Hedge P&L; reconciles exactly to total return.

References:
  - CME Group Treasury Futures Conversion Factor Specifications
  - ISDA Standard CDS Model Specification (Markit / OpenGamma)
  - Campisi, S. (2000), "Primer on Fixed Income Performance Attribution", J. Performance Measurement.
  - Full architectural write-up: `docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md`.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

KEY_TENORS: Tuple[float, ...] = (2.0, 5.0, 10.0, 30.0)


# ═════════════════════════════════════════════════════════════════════════════
# 1. DLV — US Treasury Futures Conversion Factor, CTD, Net Basis & Implied Repo
# ═════════════════════════════════════════════════════════════════════════════
def cme_conversion_factor(coupon_rate: float, maturity_years_from_delivery: float,
                          notional_rate: float = 0.06) -> float:
    """CME Group standard conversion factor at 6% semi-annual notional yield.

    Follows CME's quarterly rounding convention (months to maturity from the first day of the
    delivery month rounded down to the nearest quarter for 10Y/30Y, or exact semi-annual quarters):
      a = 1 / 1.03^(v/6), c = coupon_rate, z = remaining whole quarters (3m increments)
    """
    if maturity_years_from_delivery <= 0:
        raise ValueError("maturity_years_from_delivery must be positive")
    total_months = int(math.floor(maturity_years_from_delivery * 12.0 + 1e-9))
    # Round down to nearest 3 months (standard CME 10Y/30Y rule)
    q_months = (total_months // 3) * 3
    n = q_months // 6                   # whole semi-annual periods
    z = q_months % 6                    # 0 or 3 remaining months
    r = notional_rate / 2.0             # 0.03
    c = float(coupon_rate)
    v = 6 if z == 0 else 3
    # Present value at next coupon date
    if n == 0:
        pv_at_next = (1.0 + c / 2.0) / ((1.0 + r) ** (v / 6.0))
        accrued_stub = c / 2.0 * (1.0 - v / 6.0)
        return round(pv_at_next - accrued_stub, 4)

    annuity = (1.0 - (1.0 + r) ** (-n)) / r
    pv_clean_at_cpn = (c / 2.0) * annuity + (1.0 + r) ** (-n)
    if z == 0:
        cf = pv_clean_at_cpn
    else:
        # Half-period (3 months) discount back + subtract 3 months accrued
        cf = (pv_clean_at_cpn + c / 2.0) / ((1.0 + r) ** 0.5) - (c / 4.0)
    return round(float(cf), 4)


def treasury_futures_dlv(
    futures_price: float,
    delivery_date: str,
    as_of_date: str,
    repo_rate: float,
    basket: Sequence[Dict[str, Any]],
    futures_contract: str = "ZN",
) -> Dict[str, Any]:
    """Rank a deliverable US Treasury basket for Cheapest-to-Deliver (CTD), computing CME
    conversion factor, gross basis (decimal & 32nds), carry, net basis (BNOC), Implied Repo
    Rate (IRR), and DV01 hedge ratios.

    Each bond in `basket`:
      - cusip / symbol, coupon_rate (decimal e.g. 0.0425), maturity_date (YYYY-MM-DD),
        clean_price (per 100 face), accrued_today (optional), accrued_at_delivery (optional),
        interim_coupon (optional, default 0.0), dv01 (optional, per 100 face)
    """
    d0 = date.fromisoformat(as_of_date[:10])
    d_deliv = date.fromisoformat(delivery_date[:10])
    days = (d_deliv - d0).days
    if days <= 0:
        raise ValueError("delivery_date must be after as_of_date")
    if futures_price <= 0:
        raise ValueError("futures_price must be positive")
    if not basket:
        return {"available": False, "reason": "deliverable basket is empty"}

    rows: List[Dict[str, Any]] = []
    for b in basket:
        mat = date.fromisoformat(str(b["maturity_date"])[:10])
        rem_yrs = (mat - d_deliv).days / 365.25
        if rem_yrs <= 0:
            continue
        cpn = float(b["coupon_rate"])
        clean = float(b["clean_price"])
        cf = float(b["conversion_factor"]) if b.get("conversion_factor") is not None else cme_conversion_factor(cpn, rem_yrs)
        acc0 = float(b.get("accrued_today") or 0.0)
        interim_cpn = float(b.get("interim_coupon") or 0.0)
        # Accrued at delivery = acc0 + daily coupon accrual - interim coupon paid
        acc_deliv = float(b["accrued_at_delivery"]) if b.get("accrued_at_delivery") is not None else max(
            0.0, acc0 + 100.0 * cpn * (days / 365.0) - interim_cpn
        )
        dirty0 = clean + acc0
        invoice = futures_price * cf + acc_deliv
        gross_basis = clean - futures_price * cf
        financing_cost = dirty0 * float(repo_rate) * (days / 360.0)
        coupon_income = (acc_deliv - acc0) + interim_cpn
        carry = coupon_income - financing_cost
        net_basis = gross_basis - carry
        irr = ((invoice + interim_cpn) / dirty0 - 1.0) * (360.0 / days) if dirty0 > 0 else float("nan")
        dv01 = float(b["dv01"]) if b.get("dv01") is not None else round(dirty0 * rem_yrs * 0.85 * 1e-4, 5)
        rows.append({
            "cusip": b.get("cusip") or b.get("symbol"),
            "coupon_pct": round(cpn * 100.0, 3),
            "maturity_date": mat.isoformat(),
            "clean_price": round(clean, 4),
            "conversion_factor": round(cf, 4),
            "invoice_price": round(invoice, 4),
            "gross_basis": round(gross_basis, 4),
            "gross_basis_32nds": round(gross_basis * 32.0, 2),
            "carry": round(carry, 4),
            "net_basis": round(net_basis, 4),
            "net_basis_32nds": round(net_basis * 32.0, 2),
            "implied_repo_pct": round(irr * 100.0, 3),
            "repo_spread_bps": round((irr - float(repo_rate)) * 1e4, 1),
            "dv01_per_100": round(dv01, 5),
        })

    if not rows:
        return {"available": False, "reason": "no deliverable bonds maturing after delivery_date"}

    # Highest Implied Repo Rate (lowest net basis) = Cheapest-to-Deliver
    rows.sort(key=lambda r: (-r["implied_repo_pct"], r["net_basis"]))
    ctd = rows[0]
    fut_dv01_per_100 = ctd["dv01_per_100"] / ctd["conversion_factor"] if ctd["conversion_factor"] else None
    for i, r in enumerate(rows):
        r["rank"] = i + 1
        r["is_ctd"] = (i == 0)
        r["hedge_ratio_contracts_per_100k"] = (
            round(r["dv01_per_100"] / fut_dv01_per_100, 4) if fut_dv01_per_100 else None
        )

    return {
        "available": True,
        "contract": futures_contract.upper(),
        "as_of": d0.isoformat(),
        "delivery_date": d_deliv.isoformat(),
        "days_to_delivery": days,
        "futures_price": round(futures_price, 4),
        "repo_rate_pct": round(float(repo_rate) * 100.0, 3),
        "ctd": ctd,
        "futures_dv01_per_100": round(fut_dv01_per_100, 5) if fut_dv01_per_100 else None,
        "basket": rows,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 2. SWPM — Vanilla IRS / OIS Swap Pricer, Bootstrap & Curve Shock Grid
# ═════════════════════════════════════════════════════════════════════════════
def bootstrap_zero_curve(par_curve: Mapping[float, float], freq: int = 2) -> Dict[float, float]:
    """Bootstrap continuously compounded zero rates from par swap rates `{tenor_yrs: par_rate}`.
    Interpolates missing coupon dates linearly in par rate so arbitrary sparse curves (e.g. 1Y, 2Y,
    5Y, 10Y, 30Y from DTCC) produce smooth, exact discount factors."""
    pts = sorted((float(t), float(r)) for t, r in par_curve.items() if float(t) > 0)
    if not pts:
        raise ValueError("par_curve must contain at least one positive tenor")
    tenors_in = np.array([p[0] for p in pts], dtype=float)
    rates_in = np.array([p[1] for p in pts], dtype=float)
    max_t = float(tenors_in[-1])
    dt = 1.0 / max(int(freq), 1)
    n_steps = max(1, int(round(max_t * freq)))
    dfs: Dict[float, float] = {}
    zeros: Dict[float, float] = {}
    cum_df = 0.0
    for k in range(1, n_steps + 1):
        t = round(k * dt, 6)
        s = float(np.interp(t, tenors_in, rates_in))
        df = (1.0 - s * dt * cum_df) / (1.0 + s * dt)
        df = max(df, 1e-8)
        dfs[t] = df
        zeros[t] = -math.log(df) / t
        cum_df += df
    return zeros


def _df_from_zeros(t: float, zeros: Mapping[float, float], shift_bps: float = 0.0,
                   key_shifts_bps: Optional[Mapping[float, float]] = None) -> float:
    if t <= 0:
        return 1.0
    ts = sorted(zeros.keys())
    zs = [zeros[k] for k in ts]
    z = float(np.interp(t, ts, zs))
    dy = float(shift_bps) * 1e-4
    if key_shifts_bps:
        kts = sorted(float(k) for k in key_shifts_bps)
        kvals = [float(key_shifts_bps[k]) for k in kts]
        dy += float(np.interp(t, kts, kvals)) * 1e-4
    return math.exp(-(z + dy) * t)


def price_vanilla_swap(
    notional: float,
    fixed_rate: float,
    maturity_years: float,
    par_curve: Mapping[float, float],
    pay_receive: str = "receive_fixed",
    fixed_freq: int = 2,
    float_freq: int = 4,
    currency: str = "USD",
    spread_bps: float = 0.0,
) -> Dict[str, Any]:
    """Full Bloomberg SWPM-style vanilla IRS / OIS swap valuation: cash-flow schedule, par swap rate,
    fixed & floating leg PVs, NPV, DV01/PV01, convexity, key-rate DV01s (2Y/5Y/10Y/30Y), and shock grid."""
    if notional <= 0 or maturity_years <= 0:
        raise ValueError("notional and maturity_years must be positive")
    zeros = bootstrap_zero_curve(par_curve, freq=fixed_freq)
    sgn = 1.0 if str(pay_receive).lower().startswith("rec") else -1.0  # +1 = receive fixed, pay float

    def _legs_npv(shift_bps: float = 0.0, key_shifts: Optional[Dict[float, float]] = None) -> Tuple[float, float, float, float, List[Dict[str, Any]]]:
        n_fix = max(1, int(round(maturity_years * fixed_freq)))
        dt_fix = maturity_years / n_fix
        annuity = 0.0
        schedule: List[Dict[str, Any]] = []
        for i in range(1, n_fix + 1):
            t = i * dt_fix
            df = _df_from_zeros(t, zeros, shift_bps=shift_bps, key_shifts_bps=key_shifts)
            cf = notional * fixed_rate * dt_fix
            pv = cf * df
            annuity += dt_fix * df
            schedule.append({"period": i, "time_years": round(t, 4), "df": round(df, 6),
                             "fixed_cf": round(cf, 2), "fixed_pv": round(pv, 2)})
        fixed_pv = notional * fixed_rate * annuity

        # Floating leg with optional spread: PV = N * (1 - DF(T)) + N * spread * float_annuity
        df_T = _df_from_zeros(maturity_years, zeros, shift_bps=shift_bps, key_shifts_bps=key_shifts)
        n_flt = max(1, int(round(maturity_years * float_freq)))
        dt_flt = maturity_years / n_flt
        flt_ann = sum(dt_flt * _df_from_zeros(i * dt_flt, zeros, shift_bps=shift_bps, key_shifts_bps=key_shifts)
                      for i in range(1, n_flt + 1))
        float_pv = notional * (1.0 - df_T) + notional * (float(spread_bps) * 1e-4) * flt_ann
        par = (1.0 - df_T) / annuity if annuity > 0 else 0.0
        npv = sgn * (fixed_pv - float_pv)
        return npv, fixed_pv, float_pv, par, schedule

    npv0, fix_pv, flt_pv, par_rate, sched = _legs_npv(0.0)
    npv_up, *_ = _legs_npv(+1.0)
    npv_dn, *_ = _legs_npv(-1.0)
    dv01 = (npv_up - npv_dn) / 2.0  # signed P&L for +1bp parallel shift (negative for receive-fixed)
    convexity_1bp2 = (npv_up + npv_dn - 2.0 * npv0)

    krd: Dict[str, float] = {}
    for kt in KEY_TENORS:
        up = _legs_npv(key_shifts={t: (1.0 if t == kt else 0.0) for t in KEY_TENORS})[0]
        dn = _legs_npv(key_shifts={t: (-1.0 if t == kt else 0.0) for t in KEY_TENORS})[0]
        krd[f"{int(kt)}Y"] = round((up - dn) / 2.0, 2)

    shocks = {}
    for bps in (-100, -50, -25, 25, 50, 100):
        shocks[f"{bps:+d}bp"] = round(_legs_npv(float(bps))[0] - npv0, 2)
    # 2s10s +25bp bull/bear steepener (-12.5bp on 2Y, +12.5bp on 10Y/30Y)
    steep_npv = _legs_npv(key_shifts={2.0: -12.5, 5.0: 0.0, 10.0: 12.5, 30.0: 12.5})[0]
    shocks["steepener_2s10s_+25bp"] = round(steep_npv - npv0, 2)

    return {
        "currency": currency.upper(),
        "notional": round(float(notional), 2),
        "pay_receive": pay_receive,
        "fixed_rate_pct": round(fixed_rate * 100.0, 4),
        "par_swap_rate_pct": round(par_rate * 100.0, 4),
        "spread_to_par_bps": round((fixed_rate - par_rate) * 1e4, 2),
        "fixed_leg_pv": round(fix_pv, 2),
        "floating_leg_pv": round(flt_pv, 2),
        "npv": round(npv0, 2),
        "dv01": round(dv01, 2),
        "pv01_abs": round(abs(dv01), 2),
        "convexity_1bp2": round(convexity_1bp2, 4),
        "key_rate_dv01": krd,
        "shock_grid_pnl": shocks,
        "schedule": sched,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 3. CDSW — ISDA Standard CDS Pricer, Hazard Rate & Default Probability Curve
# ═════════════════════════════════════════════════════════════════════════════
def price_cds(
    notional: float,
    quoted_spread_bps: float,
    maturity_years: float = 5.0,
    coupon_bps: float = 100.0,
    recovery_rate: float = 0.40,
    risk_free_rate: float = 0.04,
    direction: str = "buy_protection",
    par_curve: Optional[Mapping[float, float]] = None,
    cash_bond_asw_bps: Optional[float] = None,
) -> Dict[str, Any]:
    """ISDA reduced-form CDS pricer (Bloomberg CDSW equivalent).

    Calibrates exact constant hazard rate `lambda` matching protection leg PV to premium leg PV
    (quarterly payments + half-period accrued on default), then computes survival/default curves,
    Risky PV01, upfront points & cash, CS01, Jump-to-Default (JTD), and optional CDS-cash basis.
    """
    if notional <= 0 or maturity_years <= 0 or not (0.0 <= recovery_rate < 1.0):
        raise ValueError("notional, maturity_years must be positive and recovery_rate in [0, 1)")
    zeros = bootstrap_zero_curve(par_curve) if par_curve else {1.0: risk_free_rate, 30.0: risk_free_rate}
    lgd = 1.0 - float(recovery_rate)
    n_q = max(1, int(round(maturity_years * 4)))
    dt = maturity_years / n_q

    def _legs(lam: float, cpn_dec: float) -> Tuple[float, float, float]:
        # Quarterly discretization for premium + accrued-on-default and monthly sub-steps for protection
        prem_ann = 0.0
        prot_pv = 0.0
        for i in range(1, n_q + 1):
            t0, t1 = (i - 1) * dt, i * dt
            tm = 0.5 * (t0 + t1)
            df1 = _df_from_zeros(t1, zeros)
            dfm = _df_from_zeros(tm, zeros)
            s0 = math.exp(-lam * t0)
            s1 = math.exp(-lam * t1)
            d_prob = s0 - s1
            prem_ann += dt * df1 * s1 + 0.5 * dt * dfm * d_prob
            prot_pv += lgd * dfm * d_prob
        return prot_pv, cpn_dec * prem_ann, prem_ann

    s_dec = float(quoted_spread_bps) * 1e-4
    c_dec = float(coupon_bps) * 1e-4

    # Calibrate hazard rate so prot_pv(lam) == s_dec * prem_ann(lam) via bisection
    def _calibrate_lambda(spread_dec: float) -> float:
        if spread_dec <= 0:
            return 0.0
        lo, hi = 0.0, max(2.0, spread_dec / lgd * 4.0)
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            prot, prem, _ = _legs(mid, spread_dec)
            if prot > prem:
                hi = mid
            else:
                lo = mid
        return 0.5 * (lo + hi)

    lam = _calibrate_lambda(s_dec)
    prot0, prem0, rpv01_unit = _legs(lam, c_dec)
    sgn = 1.0 if str(direction).lower().startswith("buy") else -1.0  # buy protection gains when spreads widen
    upfront_pts = sgn * (prot0 - prem0)  # fraction of notional
    upfront_cash = upfront_pts * notional

    # CS01: P&L for +1bp parallel spread widening
    lam_up = _calibrate_lambda(s_dec + 1e-4)
    prot_u, prem_u, _ = _legs(lam_up, c_dec)
    cs01 = sgn * ((prot_u - prem_u) - (prot0 - prem0)) * notional

    # Jump-to-Default immediate P&L = sgn * (LGD * notional - MTM_before_default)
    jtd = sgn * lgd * notional - upfront_cash

    term_probs = []
    for t_yr in (1, 2, 3, 5, 7, 10):
        surv = math.exp(-lam * t_yr)
        term_probs.append({"tenor": f"{t_yr}Y", "survival_prob": round(surv, 4),
                           "cum_default_prob": round(1.0 - surv, 4)})

    basis = (round(float(quoted_spread_bps) - float(cash_bond_asw_bps), 2)
             if cash_bond_asw_bps is not None else None)
    return {
        "direction": direction,
        "notional": round(float(notional), 2),
        "quoted_spread_bps": round(float(quoted_spread_bps), 2),
        "coupon_bps": round(float(coupon_bps), 1),
        "maturity_years": float(maturity_years),
        "recovery_rate": float(recovery_rate),
        "hazard_rate_pct": round(lam * 100.0, 4),
        "risky_pv01": round(rpv01_unit, 4),
        "upfront_pct": round(upfront_pts * 100.0, 4),
        "upfront_cash": round(upfront_cash, 2),
        "cs01": round(cs01, 2),
        "jump_to_default_pnl": round(jtd, 2),
        "cds_cash_basis_bps": basis,
        "default_curve": term_probs,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 4A. Global WIRP — G10 Central Bank Meeting-by-Meeting OIS Implied Path
# ═════════════════════════════════════════════════════════════════════════════
def global_cb_ois_path(
    central_bank: str,
    current_rate_pct: float,
    meeting_dates: Sequence[str],
    ois_curve_pct: Mapping[float, float],
    as_of: str,
    step_bps: float = 25.0,
) -> Dict[str, Any]:
    """Bootstrap meeting-by-meeting implied policy rates & 25bp hike/cut probabilities for any
    G10 central bank (FED, ECB, BOE, BOJ, BOC, RBA) from an OIS curve (`{tenor_years: rate_pct}`).

    Assumes the overnight rate is piecewise-constant between scheduled policy meetings and matches
    instantaneous forward rates derived from the OIS curve at each inter-meeting midpoint.
    """
    d0 = date.fromisoformat(as_of[:10])
    future_meetings = sorted(date.fromisoformat(str(m)[:10]) for m in meeting_dates if date.fromisoformat(str(m)[:10]) > d0)
    if not future_meetings:
        return {"available": False, "central_bank": central_bank.upper(), "reason": "no upcoming meeting dates after as_of"}
    pts = sorted((float(t), float(r) / 100.0) for t, r in ois_curve_pct.items() if float(t) > 0)
    if not pts:
        return {"available": False, "central_bank": central_bank.upper(), "reason": "ois_curve_pct is empty"}

    # Build continuous discount factors from OIS zero/par curve (for short OIS <= 2Y, simple/annualized approx -> zero)
    ts = np.array([p[0] for p in pts], dtype=float)
    rs = np.array([p[1] for p in pts], dtype=float)

    def _fwd_rate(t_start: float, t_end: float) -> float:
        t1 = max(t_start, 1e-4)
        t2 = max(t_end, t1 + 1.0 / 365.0)
        z1 = float(np.interp(t1, ts, rs))
        z2 = float(np.interp(t2, ts, rs))
        # Forward rate over [t1, t2] from zero curve: (z2*t2 - z1*t1) / (t2 - t1)
        return (z2 * t2 - z1 * t1) / (t2 - t1)

    rows: List[Dict[str, Any]] = []
    prev_rate = float(current_rate_pct)
    for i, mdate in enumerate(future_meetings):
        t_start = (mdate - d0).days / 365.0
        next_date = future_meetings[i + 1] if i + 1 < len(future_meetings) else date.fromordinal(mdate.toordinal() + 45)
        t_end = (next_date - d0).days / 365.0
        implied_pct = _fwd_rate(t_start, t_end) * 100.0
        move_bps = (implied_pct - prev_rate) * 100.0
        cum_bps = (implied_pct - float(current_rate_pct)) * 100.0
        prob_step = max(-1.0, min(1.0, move_bps / float(step_bps)))
        rows.append({
            "meeting_date": mdate.isoformat(),
            "implied_rate_pct": round(implied_pct, 3),
            "move_bps": round(move_bps, 1),
            "cumulative_bps": round(cum_bps, 1),
            "implied_25bp_steps": round(move_bps / float(step_bps), 2),
            "prob_hike_pct": round(max(0.0, prob_step) * 100.0, 1),
            "prob_cut_pct": round(max(0.0, -prob_step) * 100.0, 1),
            "prob_hold_pct": round((1.0 - abs(prob_step)) * 100.0, 1),
        })
        prev_rate = implied_pct

    rates_seq = [r["implied_rate_pct"] for r in rows]
    return {
        "available": True,
        "central_bank": central_bank.upper(),
        "as_of": d0.isoformat(),
        "current_rate_pct": round(float(current_rate_pct), 3),
        "terminal_rate_pct": round(max(rates_seq) if rows[-1]["cumulative_bps"] >= 0 else min(rates_seq), 3),
        "total_priced_bps": rows[-1]["cumulative_bps"],
        "meetings": rows,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 4B. FXWB — FX-Hedged World Sovereign Bond Yields
# ═════════════════════════════════════════════════════════════════════════════
def fx_hedged_world_bonds(
    base_currency: str,
    sovereigns: Sequence[Dict[str, Any]],
    base_short_rate_pct: float,
    base_10y_yield_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute FX-hedged global sovereign 10Y yields in `base_currency` (Bloomberg WB / FXFA view).

    Each item in `sovereigns`:
      - country, currency, yield_10y_pct, short_rate_pct (for CIP fallback),
        optional forward_hedge_pickup_bps (from traded DTCC/FX forward points; overrides CIP when supplied)
    """
    base = base_currency.upper()
    rows: List[Dict[str, Any]] = []
    for s in sovereigns:
        ccy = str(s["currency"]).upper()
        y10 = float(s["yield_10y_pct"])
        if ccy == base:
            pickup_bps = 0.0
            basis = "domestic_unhedged"
        elif s.get("forward_hedge_pickup_bps") is not None:
            pickup_bps = float(s["forward_hedge_pickup_bps"])
            basis = "traded_fx_forward_points"
        else:
            # Annualized 3M FX hedge pickup = r_base - r_foreign (in bps)
            pickup_bps = (float(base_short_rate_pct) - float(s["short_rate_pct"])) * 100.0
            basis = "cip_short_rate_diff"
        hedged_y = y10 + pickup_bps / 100.0
        spread_vs_dom = (hedged_y - float(base_10y_yield_pct)) * 100.0 if base_10y_yield_pct is not None else None
        rows.append({
            "country": s["country"],
            "currency": ccy,
            "unhedged_10y_pct": round(y10, 3),
            "fx_hedge_pickup_bps": round(pickup_bps, 1),
            "hedged_10y_pct": round(hedged_y, 3),
            "spread_vs_domestic_bps": round(spread_vs_dom, 1) if spread_vs_dom is not None else None,
            "hedge_basis": basis,
        })
    rows.sort(key=lambda r: -r["hedged_10y_pct"])
    return {
        "base_currency": base,
        "base_short_rate_pct": round(float(base_short_rate_pct), 3),
        "base_10y_yield_pct": round(float(base_10y_yield_pct), 3) if base_10y_yield_pct is not None else None,
        "sovereigns": rows,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 5. PORT — Unified Multi-Asset Performance Attribution (FI + FX + Equity/Comm)
# ═════════════════════════════════════════════════════════════════════════════
def multi_asset_attribution(positions: Sequence[Dict[str, Any]], nav: float) -> Dict[str, Any]:
    """Unified Bloomberg PORT MAC3-style multi-asset performance attribution reconciling exactly
    to total portfolio P&L across Fixed Income, FX, Equity, and Commodities.

    Each position dict provides:
      - symbol, asset_class ('bond'|'rates'|'swap'|'fx'|'equity'|'etf'|'commodity'|'future'),
        weight_or_mv (market_value in base currency), total_pnl (actual realized+unrealized P&L in base ccy)
      - For FI/rates: yield_pct, period_days, duration, convexity, roll_down_bps, parallel_shift_bps,
        key_rate_twist_pnl (or key_rate_dv01 + key_rate_twist_bps), spread_duration, credit_spread_change_bps
      - For FX / foreign holdings: fx_spot_return, fx_carry_return, fx_hedge_pnl
      - For Equity/Commodity: market_beta, benchmark_return, sector_beta, sector_excess_return, roll_yield_return
    """
    totals = {
        "fi_carry": 0.0, "fi_rolldown": 0.0, "fi_parallel_shift": 0.0, "fi_curve_twist": 0.0,
        "fi_credit_spread": 0.0, "fx_spot": 0.0, "fx_carry": 0.0, "fx_hedge": 0.0,
        "equity_market": 0.0, "equity_sector": 0.0, "commodity_roll": 0.0, "residual_specific": 0.0,
    }
    by_position: List[Dict[str, Any]] = []
    grand_total = 0.0

    for p in positions:
        ac = str(p.get("asset_class") or "equity").lower()
        mv = float(p.get("market_value") or 0.0)
        pnl = float(p.get("total_pnl") or 0.0)
        grand_total += pnl
        c = {k: 0.0 for k in totals}

        # FX legs (apply to FX instruments and unhedged foreign holdings)
        if p.get("fx_spot_return") is not None:
            c["fx_spot"] = mv * float(p["fx_spot_return"])
        if p.get("fx_carry_return") is not None:
            c["fx_carry"] = mv * float(p["fx_carry_return"])
        if p.get("fx_hedge_pnl") is not None:
            c["fx_hedge"] = float(p["fx_hedge_pnl"])

        if ac in ("bond", "rates", "swap", "fixed_income") or p.get("duration") is not None:
            days = float(p.get("period_days") or 21.0)
            y0 = float(p.get("yield_pct") or 0.0) / 100.0
            dur = float(p.get("duration") or 0.0)
            conv = float(p.get("convexity") or 0.0)
            c["fi_carry"] = mv * y0 * (days / 365.0)
            if p.get("roll_down_bps") is not None:
                c["fi_rolldown"] = mv * (-dur * float(p["roll_down_bps"]) * 1e-4)
            if p.get("parallel_shift_bps") is not None:
                dy = float(p["parallel_shift_bps"]) * 1e-4
                c["fi_parallel_shift"] = mv * (-dur * dy + 0.5 * conv * (dy ** 2))
            if p.get("key_rate_twist_pnl") is not None:
                c["fi_curve_twist"] = float(p["key_rate_twist_pnl"])
            elif isinstance(p.get("key_rate_dv01"), dict) and isinstance(p.get("key_rate_twist_bps"), dict):
                c["fi_curve_twist"] = sum(
                    -float(p["key_rate_dv01"].get(k, 0.0)) * float(v)
                    for k, v in p["key_rate_twist_bps"].items()
                )
            if p.get("credit_spread_change_bps") is not None:
                sdur = float(p.get("spread_duration") if p.get("spread_duration") is not None else dur)
                c["fi_credit_spread"] = mv * (-sdur * float(p["credit_spread_change_bps"]) * 1e-4)
        elif ac in ("commodity", "future") and p.get("roll_yield_return") is not None:
            c["commodity_roll"] = mv * float(p["roll_yield_return"])
        elif ac in ("equity", "etf"):
            if p.get("market_beta") is not None and p.get("benchmark_return") is not None:
                c["equity_market"] = mv * float(p["market_beta"]) * float(p["benchmark_return"])
            if p.get("sector_beta") is not None and p.get("sector_excess_return") is not None:
                c["equity_sector"] = mv * float(p["sector_beta"]) * float(p["sector_excess_return"])

        explained = sum(v for k, v in c.items() if k != "residual_specific")
        c["residual_specific"] = pnl - explained
        for k in totals:
            totals[k] += c[k]
        by_position.append({
            "symbol": p.get("symbol"), "asset_class": ac, "total_pnl": round(pnl, 2),
            "components": {k: round(v, 2) for k, v in c.items() if abs(v) >= 1e-6},
        })

    bps = (lambda x: round(x / nav * 1e4, 2)) if nav > 0 else (lambda x: None)
    return {
        "nav": round(float(nav), 2),
        "total_pnl": round(grand_total, 2),
        "total_return_bps": bps(grand_total),
        "components_pnl": {k: round(v, 2) for k, v in totals.items()},
        "components_bps": {k: bps(v) for k, v in totals.items()},
        "reconciles_exactly": abs(sum(totals.values()) - grand_total) < 1e-4,
        "positions": by_position,
    }
