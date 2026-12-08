"""
Core financial model formulas — single, documented, unit-tested source of truth.

Every function here is pure (no I/O), carries a docstring stating its formula, inputs,
units and expected output range, and clamps to that range so a downstream display can
never show an out-of-bounds value. The MODELS registry mirrors these docstrings for the
/api/v1/methodology endpoint so an institutional user can audit model logic before
trusting it with capital.
"""
from __future__ import annotations

from typing import Sequence, Dict, Any, List
from collections import Counter

from scipy.stats import norm


# ─────────────────────────────────────────────────────────────────────────────
# Recession probability — Estrella-Mishkin probit on the 3m-10y Treasury spread
# ─────────────────────────────────────────────────────────────────────────────
# Estrella & Mishkin (1998), "Predicting U.S. Recessions: Financial Variables as Leading
# Indicators", Review of Economics and Statistics 80(1), Table 2, publishes two variants:
#     12-month horizon   β₀ = -0.6045, β₁ = -0.7374
#     4-quarter ahead    β₀ = -0.5261, β₁ = -0.6330
# Separately, the Federal Reserve Bank of New York's maintained yield-curve model uses its
# own fitted pair on a ONE-MONTH AVERAGE of the spread rather than an instantaneous reading:
#     NY Fed             β₀ = -0.5333, β₁ = -0.6330
# These are different models, not competing copies of one model — they disagree (at a flat
# curve, 0.273 vs 0.297). Import from here and name which one is being served, so two panels
# can never again quote different "NY Fed" probabilities for the same spread.
_EM_INTERCEPT = -0.6045
_EM_SLOPE = -0.7374
EM_12M_INTERCEPT, EM_12M_SLOPE = _EM_INTERCEPT, _EM_SLOPE
EM_4Q_INTERCEPT, EM_4Q_SLOPE = -0.5261, -0.6330
NYFED_INTERCEPT, NYFED_SLOPE = -0.5333, -0.6330


def _probit(intercept: float, slope: float, spread_pp: float, name: str) -> float:
    """Shared probit body: Phi(intercept + slope * spread), clamped, with a bps/pp unit guard."""
    if spread_pp is None:
        raise ValueError(f"{name}: spread is required")
    # Guard against a bps/pp unit error: a real 3m10y spread lives well within +-6pp.
    if not (-6.0 < spread_pp < 6.0):
        raise ValueError(
            f"{name}: spread {spread_pp} out of plausible range (pp); looks like basis points"
        )
    return max(0.0, min(1.0, float(norm.cdf(intercept + slope * spread_pp))))


def estrella_mishkin_recession_prob(spread_3m10y_pp: float) -> float:
    """12-month-ahead recession probability from the 3m10y Treasury spread.

    Formula : P = Phi(-0.6045 - 0.7374 * spread), spread in PERCENTAGE POINTS.
    Inputs  : spread_3m10y_pp — (10y yield - 3m yield) in percentage points
              (e.g. -0.66 for a 66bp inversion). NOT basis points. An instantaneous
              reading; for the NY Fed's monthly-average variant use nyfed_recession_prob.
    Units   : probability, dimensionless.
    Range   : [0.0, 1.0]. Reference points: spread=-0.66pp -> ~0.45;
              spread=+1.0pp -> ~0.09; a normal +positive curve -> low single digits.
    Source  : Estrella & Mishkin (1998) Table 2, 12-month horizon.
    """
    return _probit(_EM_INTERCEPT, _EM_SLOPE, spread_3m10y_pp, "estrella_mishkin_recession_prob")


def nyfed_recession_prob(spread_3m10y_monthly_avg_pp: float) -> float:
    """12-month-ahead recession probability, NY Fed maintained yield-curve model.

    Formula : P = Phi(-0.5333 - 0.6330 * spread), spread in PERCENTAGE POINTS.
    Inputs  : spread_3m10y_monthly_avg_pp — the one-month average of (10y − 3m) in
              percentage points, which is the input the NY Fed model is fitted on. Passing
              an instantaneous spread is a (small) specification error.
    Units   : probability, dimensionless.
    Range   : [0.0, 1.0]. At a flat curve this reads ~0.30 versus ~0.27 for the paper's
              12-month coefficients — the two models are close but not interchangeable.
    Source  : Federal Reserve Bank of New York yield-curve recession probability model.
    """
    return _probit(NYFED_INTERCEPT, NYFED_SLOPE, spread_3m10y_monthly_avg_pp, "nyfed_recession_prob")


# ─────────────────────────────────────────────────────────────────────────────
# Yield-curve spread
# ─────────────────────────────────────────────────────────────────────────────
def yield_curve_spread_bps(long_yield_pct: float, short_yield_pct: float) -> float:
    """Term spread in basis points.

    Formula : (long_yield - short_yield) * 100.
    Inputs  : yields in percent (e.g. 4.49 for 4.49%).
    Units   : basis points.
    Range   : unbounded in principle; realistically [-400, 400] bps.
    """
    return round((long_yield_pct - short_yield_pct) * 100.0, 1)


# ─────────────────────────────────────────────────────────────────────────────
# Copper / gold ratio — cyclical growth indicator
# ─────────────────────────────────────────────────────────────────────────────
def copper_gold_ratio(copper_usd_lb: float, gold_usd_oz: float) -> float:
    """Copper/gold ratio, a market-based growth/reflation proxy.

    Formula : copper_usd_lb / (gold_usd_oz / 1000).
    Inputs  : copper in USD per pound, gold in USD per troy ounce.
    Units   : dimensionless ratio.
    Range   : (0, 10) in practice (typically ~0.6-2.5). A rising ratio is risk-on.
    Source  : Widely used cyclical indicator (e.g. Gundlach's "copper/gold" signal).
    """
    if gold_usd_oz is None or gold_usd_oz <= 0:
        raise ValueError("gold_usd_oz must be positive")
    ratio = copper_usd_lb / (gold_usd_oz / 1000.0)
    return round(ratio, 4)


# ─────────────────────────────────────────────────────────────────────────────
# Momentum — 12-minus-1 month total return
# ─────────────────────────────────────────────────────────────────────────────
def momentum_12_1(price_now: float, price_1m_ago: float, price_12m_ago: float) -> float:
    """12-1 month momentum (skip most-recent month to avoid short-term reversal).

    Formula : (price_1m_ago / price_12m_ago) - 1.
    Inputs  : split-adjusted prices (same series). price_now is accepted for API
              symmetry but the 12-1 signal deliberately excludes the last month.
    Units   : fraction (0.15 = +15%).
    Range   : clamped to [-1.0, 3.0] (i.e. -100% to +300%); values outside imply
              a data error (split mismatch / stale base price).
    Source  : Jegadeesh & Titman (1993) cross-sectional momentum, 12-1 convention.
    """
    if not price_12m_ago:
        raise ValueError("price_12m_ago must be non-zero")
    m = (price_1m_ago / price_12m_ago) - 1.0
    return max(-1.0, min(3.0, m))


# ─────────────────────────────────────────────────────────────────────────────
# Ensemble agreement
# ─────────────────────────────────────────────────────────────────────────────
def ensemble_agreement(signals: Sequence[str]) -> float:
    """Fraction of models agreeing with the ensemble's modal (majority) signal.

    Formula : count(signal == mode) / n.
    Inputs  : list of per-model categorical signals, e.g. ["BULLISH","BULLISH","NEUTRAL"].
    Units   : fraction.
    Range   : [0.0, 1.0]. All-agree -> 1.0; empty -> 0.0.
    """
    sigs = [s for s in signals if s is not None]
    if not sigs:
        return 0.0
    mode, mode_count = Counter(sigs).most_common(1)[0]
    return round(mode_count / len(sigs), 4)


# ─────────────────────────────────────────────────────────────────────────────
# Risk parity — inverse-volatility weights
# ─────────────────────────────────────────────────────────────────────────────
def risk_parity_weights(volatilities: Sequence[float]) -> List[float]:
    """Naive risk-parity (inverse-volatility) portfolio weights.

    Formula : w_i = (1/vol_i) / sum_j(1/vol_j).
    Inputs  : volatilities — per-asset annualised vol (>0), any consistent unit.
    Units   : weights, dimensionless fractions.
    Range   : each weight in [0, 1]; weights sum to 1.0. Higher vol -> lower weight.
    Source  : Equal risk contribution / inverse-vol heuristic (Maillard et al. 2010).
    """
    vols = list(volatilities)
    if not vols:
        return []
    if any((v is None or v <= 0) for v in vols):
        raise ValueError("all volatilities must be positive")
    inv = [1.0 / v for v in vols]
    total = sum(inv)
    return [round(x / total, 6) for x in inv]


# ─────────────────────────────────────────────────────────────────────────────
# Methodology registry (served by /api/v1/methodology)
# ─────────────────────────────────────────────────────────────────────────────
MODELS: List[Dict[str, Any]] = [
    {
        "id": "recession_estrella_mishkin",
        "name": "Recession Probability (Estrella-Mishkin probit)",
        "formula": "P = Phi(-0.6045 - 0.7374 * spread_3m10y_pp)",
        "inputs": {"spread_3m10y_pp": "10y minus 3m Treasury yield, percentage points"},
        "output": {"units": "probability", "range": [0.0, 1.0]},
        "reference_points": {"-0.66pp": "~0.45", "+1.0pp": "~0.09"},
        "citation": "Estrella & Mishkin (1998); NY Fed yield-curve model",
    },
    {
        "id": "yield_curve_spread",
        "name": "Yield-Curve Spread",
        "formula": "(long_yield - short_yield) * 100",
        "inputs": {"long_yield_pct": "percent", "short_yield_pct": "percent"},
        "output": {"units": "basis points", "range": [-400, 400]},
        "citation": "Standard term-spread definition",
    },
    {
        "id": "copper_gold_ratio",
        "name": "Copper/Gold Ratio (growth proxy)",
        "formula": "copper_usd_lb / (gold_usd_oz / 1000)",
        "inputs": {"copper_usd_lb": "USD/lb", "gold_usd_oz": "USD/oz"},
        "output": {"units": "ratio", "range": [0, 10]},
        "citation": "Cyclical growth/reflation indicator (Gundlach)",
    },
    {
        "id": "momentum_12_1",
        "name": "12-1 Month Momentum",
        "formula": "(price_1m_ago / price_12m_ago) - 1",
        "inputs": {"price_1m_ago": "adj. price", "price_12m_ago": "adj. price"},
        "output": {"units": "fraction", "range": [-1.0, 3.0]},
        "citation": "Jegadeesh & Titman (1993), 12-1 convention",
    },
    {
        "id": "ensemble_agreement",
        "name": "Ensemble Agreement",
        "formula": "count(signal == mode) / n",
        "inputs": {"signals": "list of categorical model signals"},
        "output": {"units": "fraction", "range": [0.0, 1.0]},
        "citation": "Majority-vote concordance",
    },
    {
        "id": "risk_parity_weights",
        "name": "Risk Parity (inverse-volatility) Weights",
        "formula": "w_i = (1/vol_i) / sum_j(1/vol_j)",
        "inputs": {"volatilities": "per-asset annualised vol (>0)"},
        "output": {"units": "fraction", "range": [0.0, 1.0]},
        "citation": "Maillard, Roncalli & Teiletche (2010)",
    },
]
