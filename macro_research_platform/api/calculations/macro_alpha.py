"""
Core Systematic Macro Quant Alpha Sleeves — pure, tested signal & portfolio construction engines.

Implements the four institutional systematic macro risk-premia pillars designed to pair with the
platform's regime allocator and promoted ML views (`GET /api/v1/desk/multi-sleeve-allocator`):

  1. Multi-Asset Futures CTA / Time-Series Momentum (Moskowitz, Ooi & Pedersen 2012):
     • Blends fast/medium/slow lookbacks (21d, 63d, 126d, 252d) scaled by EWMA realized volatility
       (halflife=21d, explicit vol floor=2%): w_i ∝ tanh(z_i) · (σ_target / σ_i), capped by
       per-contract and gross leverage limits.

  2. G10 / EM FX Carry & PPP/REER Value (Lustig, Roussanov & Verdelhan 2011; Asness et al. 2013):
     • Blends annualized interest-rate differential / forward-implied carry with BIS Real Effective
       Exchange Rate (REER) mean-reversion z-scores, volatility-scaled and cross-sectionally USD-neutral.

  3. Sovereign Rates Duration / Curve Carry & Roll-Down:
     • Scores sovereign markets by Carry (y_10Y - r_policy) + 12M Curve Roll-Down normalized by DV01,
       constructing DV01-neutral relative-value sovereign and 2s10s steepener/flattener weights.

  4. Commodity Term-Structure / Roll-Yield Carry (Gorton, Hayashi & Rouwenhorst 2013):
     • Annualized front-vs-deferred futures roll yield capturing backwardation (+) vs. contango (-),
       volatility-scaled and cross-sectionally neutral.

Design Contract:
  - 100% pure math (zero I/O, zero fabricated histories).
  - Explicit minimum-observation checks and volatility floors prevent blow-ups in low-vol regimes.
  - See `docs/PLATFORM_RESEARCH_AND_ARCHITECTURE.md` for full mathematical specification.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def _ewma_vol(returns: pd.Series, halflife: int = 21, floor: float = 0.02) -> float:
    r = returns.dropna()
    if len(r) < 20:
        return float("nan")
    s = float(r.ewm(halflife=halflife, min_periods=20).std().iloc[-1]) * math.sqrt(TRADING_DAYS)
    return max(s, floor) if math.isfinite(s) else float("nan")


# ── 1. Multi-Asset Futures CTA / Time-Series Momentum ────────────────────────
def futures_tsmom_weights(
    prices: pd.DataFrame,
    horizons: Sequence[int] = (21, 63, 126, 252),
    vol_target: float = 0.12,
    max_gross: float = 2.5,
    max_single: float = 0.35,
    vol_halflife: int = 21,
) -> Dict[str, Any]:
    """Volatility-scaled multi-horizon Time-Series Momentum across roll-adjusted futures.

    For each contract i:
      signal_i = mean_h tanh( (P_t / P_{t-h} - 1) / (sigma_i * sqrt(h / 252)) )
      raw_w_i  = signal_i / sigma_i
    Scaled to target portfolio volatility `vol_target` subject to `max_gross` and `max_single`.
    """
    if prices.empty or len(prices) < max(horizons) + 2:
        return {"available": False, "reason": f"need at least {max(horizons) + 2} daily observations"}
    rets = prices.pct_change(fill_method=None)
    signals: Dict[str, float] = {}
    vols: Dict[str, float] = {}
    raw: Dict[str, float] = {}

    for col in prices.columns:
        px = prices[col].dropna()
        if len(px) < max(horizons) + 1:
            continue
        sig = _ewma_vol(rets[col], halflife=vol_halflife)
        if not math.isfinite(sig) or sig <= 0:
            continue
        scores = []
        for h in horizons:
            r_h = float(px.iloc[-1] / px.iloc[-1 - h] - 1.0)
            z = r_h / (sig * math.sqrt(h / TRADING_DAYS))
            scores.append(math.tanh(z))
        s_i = float(np.mean(scores))
        signals[col] = round(s_i, 4)
        vols[col] = round(sig, 4)
        raw[col] = s_i / sig

    if not raw:
        return {"available": False, "reason": "no contracts with sufficient history"}

    cols = list(raw.keys())
    w_raw = np.array([raw[c] for c in cols], dtype=float)
    w_raw /= max(len(cols), 1)
    # Scale to portfolio vol target using recent empirical covariance
    r_win = rets[cols].tail(126).fillna(0.0).to_numpy()
    cov = np.atleast_2d(np.cov(r_win, rowvar=False) * TRADING_DAYS)
    port_vol = math.sqrt(max(float(w_raw @ cov @ w_raw), 1e-12))
    scale = vol_target / port_vol
    w = np.clip(w_raw * scale, -max_single, max_single)
    gross = float(np.abs(w).sum())
    if gross > max_gross and gross > 0:
        w = w * (max_gross / gross)
        gross = max_gross

    est_vol = math.sqrt(max(float(w @ cov @ w), 0.0))
    return {
        "available": True,
        "sleeve": "futures_cta_tsmom",
        "weights": {c: round(float(w[i]), 4) for i, c in enumerate(cols)},
        "signals": signals,
        "annual_vols": vols,
        "gross_exposure": round(gross, 4),
        "net_exposure": round(float(w.sum()), 4),
        "expected_vol": round(est_vol, 4),
    }


# ── 2. G10 / EM FX Carry & PPP/REER Value ────────────────────────────────────
def fx_carry_value_weights(
    short_rates: Mapping[str, float],
    vols: Mapping[str, float],
    reer_zscores: Optional[Mapping[str, float]] = None,
    base_currency: str = "USD",
    carry_weight: float = 0.60,
    value_weight: float = 0.40,
    vol_target: float = 0.10,
    max_gross: float = 2.0,
    max_single: float = 0.30,
) -> Dict[str, Any]:
    """Dollar-neutral, volatility-scaled FX Carry + PPP/REER Value sleeve.

    `short_rates`: {ISO_CCY: annualized deposit/implied-forward rate (e.g. 0.045 for 4.5%)}.
    `reer_zscores`: {ISO_CCY: real effective exchange rate z-score (positive = overvalued -> short)}.
    Carry score = cross-sectional z-score of (r_ccy - r_base); Value score = -reer_zscore.
    """
    base = base_currency.upper()
    ccys = [c.upper() for c in short_rates if c.upper() != base and c.upper() in vols and float(vols[c.upper()]) > 0]
    if len(ccys) < 2:
        return {"available": False, "reason": "need at least 2 non-base currencies with rates and vols"}

    r_base = float(short_rates.get(base, 0.0))
    carry_diff = np.array([float(short_rates[c]) - r_base for c in ccys], dtype=float)
    c_std = float(carry_diff.std(ddof=0)) or 1.0
    z_carry = (carry_diff - carry_diff.mean()) / c_std

    if reer_zscores:
        val_raw = np.array([-float(reer_zscores.get(c, 0.0)) for c in ccys], dtype=float)
        v_std = float(val_raw.std(ddof=0)) or 1.0
        z_val = (val_raw - val_raw.mean()) / v_std
        cw = float(carry_weight)
        vw = float(value_weight)
        tot = cw + vw or 1.0
        score = (cw * z_carry + vw * z_val) / tot
    else:
        z_val = np.zeros_like(z_carry)
        score = z_carry

    # Demean to enforce dollar-neutrality, then inverse-vol weight
    score = score - score.mean()
    inv_vol = np.array([1.0 / max(float(vols[c]), 0.02) for c in ccys], dtype=float)
    raw = score * inv_vol
    raw -= raw.mean()  # exact USD-neutral

    # Scale assuming conservative 0.25 avg cross-currency correlation for standalone sizing
    v_arr = np.array([max(float(vols[c]), 0.02) for c in ccys], dtype=float)
    n = len(ccys)
    corr = np.full((n, n), 0.25)
    np.fill_diagonal(corr, 1.0)
    cov = np.outer(v_arr, v_arr) * corr
    pvol = math.sqrt(max(float(raw @ cov @ raw), 1e-12))
    w = np.clip(raw * (vol_target / pvol), -max_single, max_single)
    gross = float(np.abs(w).sum())
    if gross > max_gross and gross > 0:
        w = w * (max_gross / gross)
        gross = max_gross

    return {
        "available": True,
        "sleeve": "fx_carry_value",
        "base_currency": base,
        "weights": {c: round(float(w[i]), 4) for i, c in enumerate(ccys)},
        "carry_spreads_bps": {c: round(float(carry_diff[i]) * 1e4, 1) for i, c in enumerate(ccys)},
        "scores": {c: {"carry_z": round(float(z_carry[i]), 3), "value_z": round(float(z_val[i]), 3),
                       "composite": round(float(score[i]), 3)} for i, c in enumerate(ccys)},
        "gross_exposure": round(gross, 4),
        "net_usd_exposure": round(float(w.sum()), 4),
        "expected_vol": round(math.sqrt(max(float(w @ cov @ w), 0.0)), 4),
    }


# ── 3. Sovereign Rates Duration / Curve Carry & Roll-Down ────────────────────
def rates_curve_carry_weights(
    curves: Mapping[str, Mapping[str, float]],
    dv01_budget: float = 10_000.0,
    max_country_dv01_share: float = 0.40,
) -> Dict[str, Any]:
    """Sovereign rates duration carry + roll-down and DV01-neutral 2s10s steepener/flattener sleeve.

    `curves`: {country_code: {"cash": 0.045, "2y": 0.042, "5y": 0.041, "10y": 0.044, "dur_2y": 1.9, "dur_10y": 8.2}}
    Computes:
      - Cross-country 10Y excess carry + approximate annual roll-down = (y10 - y_cash) + dur_10y * (y10 - y5) / 5
      - Per-country DV01-neutral 2s10s slope carry signal = (y10 - y2)
    Returns target DV01 allocations (base currency per bp) for directional/cross-country duration and curve legs.
    """
    countries = [c for c, d in curves.items() if all(k in d for k in ("cash", "2y", "10y"))]
    if not countries:
        return {"available": False, "reason": "need at least one sovereign curve with cash, 2y, and 10y yields"}

    carry_roll: Dict[str, float] = {}
    slopes_bps: Dict[str, float] = {}
    curve_legs: Dict[str, Dict[str, float]] = {}

    for c in countries:
        d = curves[c]
        y_cash, y2, y10 = float(d["cash"]), float(d["2y"]), float(d["10y"])
        y5 = float(d.get("5y", 0.5 * (y2 + y10)))
        dur10 = float(d.get("dur_10y", 8.0))
        dur2 = float(d.get("dur_2y", 1.9))
        # Annual carry + roll-down on 10Y bond funded at cash rate
        roll_down = dur10 * (y10 - y5) / 5.0
        total_cr = (y10 - y_cash) + roll_down
        carry_roll[c] = total_cr
        slopes_bps[c] = round((y10 - y2) * 1e4, 1)

        # DV01-neutral 2s10s curve leg: positive slope -> receive 10Y / pay 2Y (flattener carry);
        # deeply inverted -> steepener (long 2Y / short 10Y)
        slope_sig = math.tanh((y10 - y2) / 0.0075)  # 75bp scaling
        leg_dv01 = (dv01_budget * 0.25 / len(countries)) * slope_sig
        curve_legs[c] = {
            "dv01_10y": round(leg_dv01, 2),
            "dv01_2y": round(-leg_dv01, 2),  # exact DV01-neutral: sum == 0
            "notional_ratio_2y_per_10y": round(dur10 / max(dur2, 0.25), 3),
            "stance": "flattener_carry" if leg_dv01 >= 0 else "steepener",
        }

    # Cross-country duration allocation proportional to carry+roll-down per unit risk
    vals = np.array([carry_roll[c] for c in countries], dtype=float)
    denom = float(np.abs(vals).sum()) or 1.0
    raw_share = vals / denom
    cap = max(float(max_country_dv01_share), 1.0 / len(countries))
    clipped = np.clip(raw_share, -cap, cap)
    scale = float(np.abs(clipped).sum()) or 1.0
    dur_dv01 = {c: round(float(clipped[i] / scale) * dv01_budget, 2) for i, c in enumerate(countries)}

    return {
        "available": True,
        "sleeve": "rates_curve_carry",
        "dv01_budget": round(float(dv01_budget), 2),
        "duration_dv01_by_country": dur_dv01,
        "curve_2s10s_dv01_neutral": curve_legs,
        "carry_plus_rolldown_bps": {c: round(v * 1e4, 1) for c, v in carry_roll.items()},
        "slope_2s10s_bps": slopes_bps,
        "net_curve_dv01": round(sum(v["dv01_10y"] + v["dv01_2y"] for v in curve_legs.values()), 6),
    }


# ── 4. Commodity Term-Structure / Roll-Yield Carry ───────────────────────────
def commodity_roll_carry_weights(
    term_structures: Mapping[str, Mapping[str, float]],
    vols: Mapping[str, float],
    vol_target: float = 0.12,
    max_gross: float = 2.0,
    max_single: float = 0.30,
) -> Dict[str, Any]:
    """Cross-sectional commodity roll-yield carry (backwardation long / contango short).

    `term_structures`: {commodity: {"front_price": float, "deferred_price": float, "dte_diff_days": float}}
    Annualized roll yield = (front / deferred - 1) * (365 / dte_diff_days).
    """
    items = [
        k for k, v in term_structures.items()
        if k in vols and float(vols[k]) > 0
        and float(v.get("front_price") or 0) > 0
        and float(v.get("deferred_price") or 0) > 0
        and float(v.get("dte_diff_days") or 0) > 0
    ]
    if len(items) < 2:
        return {"available": False, "reason": "need at least 2 commodities with front/deferred curve quotes and vols"}

    roll_y = np.array([
        (float(term_structures[k]["front_price"]) / float(term_structures[k]["deferred_price"]) - 1.0)
        * (365.0 / float(term_structures[k]["dte_diff_days"]))
        for k in items
    ], dtype=float)
    std = float(roll_y.std(ddof=0)) or 1.0
    z = (roll_y - roll_y.mean()) / std
    inv_vol = np.array([1.0 / max(float(vols[k]), 0.05) for k in items], dtype=float)
    raw = z * inv_vol
    raw -= raw.mean()  # market-neutral commodity carry

    v_arr = np.array([max(float(vols[k]), 0.05) for k in items], dtype=float)
    n = len(items)
    corr = np.full((n, n), 0.20)
    np.fill_diagonal(corr, 1.0)
    cov = np.outer(v_arr, v_arr) * corr
    pvol = math.sqrt(max(float(raw @ cov @ raw), 1e-12))
    w = np.clip(raw * (vol_target / pvol), -max_single, max_single)
    gross = float(np.abs(w).sum())
    if gross > max_gross and gross > 0:
        w = w * (max_gross / gross)
        gross = max_gross

    return {
        "available": True,
        "sleeve": "commodity_roll_carry",
        "weights": {k: round(float(w[i]), 4) for i, k in enumerate(items)},
        "annualized_roll_yield_pct": {k: round(float(roll_y[i]) * 100.0, 2) for i, k in enumerate(items)},
        "gross_exposure": round(gross, 4),
        "net_exposure": round(float(w.sum()), 4),
        "expected_vol": round(math.sqrt(max(float(w @ cov @ w), 0.0)), 4),
    }
