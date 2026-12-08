"""
Stock-level portfolio optimisation (long-only, fully invested, per-name cap).

Methods
  * Equal weight (1/N) — the benchmark; DeMiguel, Garlappi & Uppal (2009) show estimated
    optimisers often fail to beat it out of sample, so every method is compared against it.
  * Minimum variance — on a Ledoit-Wolf (2004) shrunk covariance; with a weight cap this is a
    norm-constrained portfolio (DeMiguel, Garlappi, Nogales & Uppal, 2009).
  * Equal risk contribution — each name contributes the same share of risk, correlations
    included (Maillard, Roncalli & Teiletche, 2010).
  * Hierarchical risk parity — clusters the correlation matrix, no matrix inversion
    (López de Prado, 2016).
  * Maximum diversification — maximises weighted average volatility / portfolio volatility
    (Choueifaty & Coignard, 2008).
  * Black-Litterman — equilibrium returns implied by a prior (market-cap or equal) weight,
    blended with the entry model's views; view confidence per Idzorek (2005); then the
    maximum-Sharpe portfolio under the same constraints (Black & Litterman, 1992).

Pure functions: arrays in, arrays out. Returns are daily simple returns, annualised by 252.
"""
from __future__ import annotations

import math
from typing import Callable, Dict, Optional, Sequence

import numpy as np

PERIODS = 252
METHODS = ("equal_weight", "min_variance", "erc", "hrp", "max_diversification", "black_litterman")
LABELS = {
    "equal_weight": "Equal weight (1/N)",
    "min_variance": "Minimum variance",
    "erc": "Equal risk contribution",
    "hrp": "Hierarchical risk parity",
    "max_diversification": "Maximum diversification",
    "black_litterman": "Black-Litterman (model views)",
}
CITATIONS = {
    "equal_weight": "DeMiguel, Garlappi & Uppal (2009), Review of Financial Studies",
    "min_variance": "Ledoit & Wolf (2004) shrinkage; DeMiguel et al. (2009), Management Science",
    "erc": "Maillard, Roncalli & Teiletche (2010), Journal of Portfolio Management",
    "hrp": "López de Prado (2016), Journal of Portfolio Management",
    "max_diversification": "Choueifaty & Coignard (2008), Journal of Portfolio Management",
    "black_litterman": "Black & Litterman (1992); Idzorek (2005) view confidence",
}


# ── Estimation ───────────────────────────────────────────────────────────────
def shrunk_cov(returns: np.ndarray) -> np.ndarray:
    """Annualised Ledoit-Wolf shrinkage covariance (sample covariance pulled toward a scaled
    identity by the optimal intensity) — far better conditioned than the sample estimate."""
    from sklearn.covariance import LedoitWolf
    r = np.asarray(returns, dtype=float)
    return LedoitWolf().fit(r).covariance_ * PERIODS


def ewma_cov(returns: np.ndarray, halflife: float = 63.0) -> np.ndarray:
    """Annualised exponentially weighted covariance matrix (RiskMetrics / Barra style) for dynamic volatility
    and correlation regimes."""
    r = np.asarray(returns, dtype=float)
    T, n = r.shape
    if T < 2:
        return np.eye(n) * 1e-4
    lam = 0.5 ** (1.0 / max(float(halflife), 1.0))
    w = np.array([lam ** (T - 1 - t) for t in range(T)], dtype=float)
    w /= w.sum()
    mu = w @ r
    xc = r - mu
    cov = (xc * w[:, None]).T @ xc
    cov = 0.5 * (cov + cov.T)
    return cov * PERIODS


def regime_conditioned_cov(returns: np.ndarray, regimes: Sequence[str], current_regime: str,
                           shrinkage: float = 0.25, halflife: float = 63.0,
                           regime_probs: Optional[Dict[str, float]] = None) -> np.ndarray:
    """Blend regime-specific Ledoit-Wolf shrunk covariance with full-sample EWMA covariance.

    When `regime_probs` (e.g. from an HMM or soft 2x2 classifier) is supplied, computes the
    posterior-probability-weighted mixture `Σ = Σ_k p_k Σ_k^LW`, preventing hard-threshold
    whipsaws and ill-conditioned small-sample matrices.
    """
    r = np.asarray(returns, dtype=float)
    base = ewma_cov(r, halflife=halflife)
    reg = [str(x).strip().lower() for x in regimes]
    min_obs = max(15, r.shape[1] + 2)
    alpha = float(np.clip(shrinkage, 0.0, 1.0))

    if regime_probs and len(reg) == r.shape[0]:
        total_w = 0.0
        mix = np.zeros_like(base)
        for name, prob in regime_probs.items():
            p = float(prob)
            if p <= 0.0:
                continue
            key = str(name).strip().lower()
            mask = np.array([x == key for x in reg], dtype=bool)
            cov_k = shrunk_cov(r[mask]) if int(mask.sum()) >= min_obs else base
            mix += p * cov_k
            total_w += p
        if total_w > 0.0:
            mix /= total_w
            return (1.0 - alpha) * mix + alpha * base

    cur = str(current_regime or "").strip().lower()
    mask = np.array([x == cur for x in reg], dtype=bool)
    if mask.size != r.shape[0] or int(mask.sum()) < min_obs:
        return base
    cov_sub = shrunk_cov(r[mask])
    cov_sub = np.atleast_2d(0.5 * (cov_sub + cov_sub.T))
    return (1.0 - alpha) * cov_sub + alpha * base


def optimize_long_short(
    mu: np.ndarray,
    cov: np.ndarray,
    prev_weights: Optional[np.ndarray] = None,
    min_w: float = -0.50,
    max_w: float = 0.50,
    max_gross: float = 2.0,
    min_net: float = -0.50,
    max_net: float = 1.00,
    asset_classes: Optional[Sequence[str]] = None,
    asset_class_caps: Optional[Dict[str, float]] = None,
    margin_rates: Optional[Sequence[float]] = None,
    max_margin_to_equity: Optional[float] = None,
    tc_bps: float = 5.0,
    impact_bps: float = 10.0,
    vol_target: Optional[float] = None,
    funding_rate: float = 0.0,
    risk_aversion: float = 2.5,
) -> Dict[str, object]:
    """Leveraged, long/short, multi-asset portfolio optimizer with transaction-cost and market-impact
    penalties directly inside the objective, gross/net/asset-class/margin constraints, and optional
    volatility targeting with financing drag.

    Objective maximised (minimised negated):
      w^T mu - 0.5 * risk_aversion * (w^T Sigma w)
      - tc_cost(|w - w_prev|) - impact_cost(|w - w_prev|^1.5)
      - funding_rate * max(0, sum(w) - 1)
    """
    from scipy.optimize import minimize

    mu_v = np.asarray(mu, dtype=float)
    S = np.asarray(cov, dtype=float)
    n = mu_v.size
    if n == 0:
        return {"weights": np.array([]), "success": False}
    w0 = np.zeros(n, dtype=float) if prev_weights is None else np.asarray(prev_weights, dtype=float)
    tc = float(tc_bps) / 1e4
    imp = float(impact_bps) / 1e4
    eps = 1e-8

    def _l1(x: np.ndarray) -> float:
        return float(np.sum(np.sqrt(x * x + eps)))

    def objective(w: np.ndarray) -> float:
        dw = w - w0
        abs_dw = np.sqrt(dw * dw + eps)
        ret = float(w @ mu_v)
        var = float(w @ S @ w)
        cost = tc * float(np.sum(abs_dw)) + imp * float(np.sum(abs_dw ** 1.5))
        lev_borrow = max(0.0, float(np.sum(w)) - 1.0) * max(0.0, float(funding_rate))
        return -(ret - 0.5 * risk_aversion * var - cost - lev_borrow)

    constraints = [
        {"type": "ineq", "fun": lambda w: float(max_gross) - _l1(w)},
        {"type": "ineq", "fun": lambda w: float(np.sum(w)) - float(min_net)},
        {"type": "ineq", "fun": lambda w: float(max_net) - float(np.sum(w))},
    ]
    if margin_rates is not None and max_margin_to_equity is not None:
        mr = np.asarray(margin_rates, dtype=float)
        constraints.append({
            "type": "ineq",
            "fun": lambda w, _mr=mr, _cap=float(max_margin_to_equity): _cap - float(np.sum(np.sqrt(w * w + eps) * _mr)),
        })
    if asset_classes is not None and asset_class_caps:
        ac_list = [str(a).lower() for a in asset_classes]
        for ac_name, cap in asset_class_caps.items():
            idx = [i for i, a in enumerate(ac_list) if a == str(ac_name).lower()]
            if idx:
                constraints.append({
                    "type": "ineq",
                    "fun": lambda w, _idx=idx, _cap=float(cap): _cap - _l1(w[_idx]),
                })

    # Feasible starting point inside gross/net bounds
    x0 = np.clip(w0.copy(), min_w, max_w)
    if float(np.abs(x0).sum()) > max_gross and float(np.abs(x0).sum()) > 0:
        x0 *= max_gross / float(np.abs(x0).sum())
    if float(x0.sum()) < min_net or float(x0.sum()) > max_net:
        x0 = np.full(n, float(np.clip(0.0, min_net, max_net)) / n)

    res = minimize(
        objective, x0, method="SLSQP", bounds=[(float(min_w), float(max_w))] * n,
        constraints=constraints, options={"maxiter": 600, "ftol": 1e-10},
    )
    w = res.x if (res.success or np.isfinite(res.x).all()) else x0

    # Optional volatility targeting (scales down or up within gross & margin caps)
    port_vol = math.sqrt(max(float(w @ S @ w), 0.0))
    scaled = False
    if vol_target is not None and vol_target > 0 and port_vol > 1e-9:
        scale = float(vol_target) / port_vol
        gross_now = float(np.abs(w).sum())
        if gross_now > 0:
            scale = min(scale, float(max_gross) / gross_now)
        if margin_rates is not None and max_margin_to_equity is not None:
            m_now = float(np.sum(np.abs(w) * np.asarray(margin_rates, dtype=float)))
            if m_now > 0:
                scale = min(scale, float(max_margin_to_equity) / m_now)
        # Keep net exposure & per-asset bounds valid
        cand = w * scale
        if (float(cand.min()) >= min_w - 1e-9 and float(cand.max()) <= max_w + 1e-9
                and min_net - 1e-9 <= float(cand.sum()) <= max_net + 1e-9):
            w = cand
            port_vol = math.sqrt(max(float(w @ S @ w), 0.0))
            scaled = True

    dw = w - w0
    turnover = float(np.abs(dw).sum())
    est_cost = tc * turnover + imp * float(np.sum(np.abs(dw) ** 1.5))
    margin_used = float(np.sum(np.abs(w) * np.asarray(margin_rates, dtype=float))) if margin_rates is not None else None
    exp_ret = float(w @ mu_v) - max(0.0, float(np.sum(w)) - 1.0) * max(0.0, float(funding_rate))
    return {
        "weights": w,
        "success": bool(res.success),
        "gross_exposure": round(float(np.abs(w).sum()), 4),
        "net_exposure": round(float(np.sum(w)), 4),
        "expected_return": round(exp_ret, 4),
        "expected_vol": round(port_vol, 4),
        "turnover": round(turnover, 4),
        "est_rebalance_cost": round(est_cost, 6),
        "margin_to_equity": round(margin_used, 4) if margin_used is not None else None,
        "vol_targeted": scaled,
    }


def cap_weights(w: np.ndarray, max_w: float) -> np.ndarray:
    """Project onto {w ≥ 0, Σw = 1, w ≤ max_w}: clip and redistribute the excess pro rata."""
    w = np.clip(np.asarray(w, dtype=float), 0, None)
    n = w.size
    if n == 0:
        return w
    if w.sum() <= 0:
        w = np.ones(n)
    w = w / w.sum()
    cap = max(max_w, 1.0 / n)                 # infeasible caps relax to equal weight
    for _ in range(100):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = float((w[over] - cap).sum())
        w[over] = cap
        free = ~over & (w < cap - 1e-12)
        if not free.any():
            break
        w[free] += excess * w[free] / w[free].sum() if w[free].sum() > 0 else excess / free.sum()
    return w / w.sum()


def _solve(objective: Callable[[np.ndarray], float], n: int, max_w: float, x0: Optional[np.ndarray] = None) -> np.ndarray:
    from scipy.optimize import minimize
    cap = max(max_w, 1.0 / n)
    x0 = np.ones(n) / n if x0 is None else x0
    res = minimize(objective, x0, method="SLSQP", bounds=[(0.0, cap)] * n,
                   constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1.0}],
                   options={"maxiter": 500, "ftol": 1e-12})
    w = res.x if res.success or np.isfinite(res.x).all() else x0
    return cap_weights(w, cap)


# ── Methods ──────────────────────────────────────────────────────────────────
def equal_weight(n: int) -> np.ndarray:
    """1/n weights."""
    return np.ones(n) / n


def min_variance(cov: np.ndarray, max_w: float) -> np.ndarray:
    """Long-only minimum-variance weights with a per-asset cap."""
    return _solve(lambda w: float(w @ cov @ w), cov.shape[0], max_w)


def erc(cov: np.ndarray, max_w: float) -> np.ndarray:
    """Equal risk contribution weights (each asset contributes the same share of portfolio variance), capped."""
    from api.calculations.rebalance import risk_budget_weights
    return cap_weights(risk_budget_weights(cov, np.ones(cov.shape[0])), max_w)


def hrp(returns: np.ndarray, max_w: float) -> np.ndarray:
    """Hierarchical risk parity weights (López de Prado 2016) from the return history, capped."""
    from api.calculations.risk_parity import hrp_weights
    return cap_weights(hrp_weights(np.asarray(returns, dtype=float)), max_w)


def diversification_ratio(w: np.ndarray, cov: np.ndarray) -> float:
    """Weighted average of asset volatilities divided by portfolio volatility (Choueifaty & Coignard 2008); 1 means no
    diversification.
    """
    vol = float(np.sqrt(max(w @ cov @ w, 1e-18)))
    return float(w @ np.sqrt(np.diag(cov))) / vol


def max_diversification(cov: np.ndarray, max_w: float) -> np.ndarray:
    """Long-only weights maximising the diversification ratio, capped."""
    return _solve(lambda w: -diversification_ratio(w, cov), cov.shape[0], max_w)


def black_litterman_returns(cov: np.ndarray, prior_w: np.ndarray, views: np.ndarray, confidence: np.ndarray,
                            delta: float = 2.5, tau: float = 0.05,
                            P: Optional[np.ndarray] = None) -> np.ndarray:
    """Posterior expected excess returns (Black & Litterman 1992; Idzorek 2005).

    Supports both absolute views (default `P = I`, one view per asset) and general linear/relative
    views via `P` (`[K, N]` pick matrix, e.g. long Tech vs short Utilities). Solved via numerically
    stable linear systems (`np.linalg.solve`) instead of explicit matrix inversion.
    """
    S = np.asarray(cov, dtype=float)
    n = S.shape[0]
    pi = delta * (S @ np.asarray(prior_w, dtype=float))
    q = np.asarray(views, dtype=float)
    c = np.clip(np.asarray(confidence, dtype=float), 0.01, 0.99)
    P_mat = np.eye(n, dtype=float) if P is None else np.atleast_2d(np.asarray(P, dtype=float))

    ts = float(tau) * S + np.eye(n) * 1e-10
    p_ts_pt_diag = np.maximum(np.diag(P_mat @ ts @ P_mat.T), 1e-10)
    omega = np.diag(((1.0 / c) - 1.0) * p_ts_pt_diag)

    # Woodbury / Kalman-gain form: mu_BL = pi + τΣ P' (P τΣ P' + Ω)^{-1} (Q - P pi)
    innov = q - P_mat @ pi
    S_inn = P_mat @ ts @ P_mat.T + omega
    gain = np.linalg.solve(S_inn, innov)
    return pi + ts @ P_mat.T @ gain


def max_sharpe(mu: np.ndarray, cov: np.ndarray, max_w: float) -> np.ndarray:
    """Long-only weights maximising expected return per unit of volatility, capped."""
    def neg_sharpe(w):
        vol = math.sqrt(max(float(w @ cov @ w), 1e-18))
        return -float(w @ mu) / vol
    return _solve(neg_sharpe, cov.shape[0], max_w)


def model_views(setup_scores: Sequence[Optional[float]], scale: float = 0.10) -> tuple:
    """Entry-model set-up score (−1..+1) → an absolute annual excess-return view
    (score × `scale`) with confidence |score| (bounded 0.05–0.8). A missing score is a
    no-information view (zero return, minimal confidence)."""
    s = np.array([0.0 if x is None or not np.isfinite(x) else float(x) for x in setup_scores])
    return s * scale, np.clip(np.abs(s), 0.05, 0.8)


def apply_promoted_ml_views(
    symbols: Sequence[str],
    base_views: Sequence[float],
    *,
    ml_weight: float = 0.25,
    serving_path: Optional[str] = None,
    uncertainty_widths: Optional[Dict[str, float]] = None,
) -> Dict[str, object]:
    """Fail-closed Black-Litterman / MVO overlay blending base views with gate-promoted ML signals.
    Optionally scales down ML weight inversely to conformal interval width when uncertainty is wide."""
    from pathlib import Path
    from api.quant import promotion_bridge

    base_map = {str(s).upper(): float(v) for s, v in zip(symbols, base_views)}
    ml_payload = promotion_bridge.load_promoted_ml_signals(Path(serving_path) if serving_path else None)
    effective_weight = float(ml_weight)
    if uncertainty_widths:
        avg_w = float(np.mean([max(0.0, float(v)) for v in uncertainty_widths.values()]))
        effective_weight = effective_weight / (1.0 + avg_w)
    res = promotion_bridge.blend_promoted_views(base_map, ml_payload, ml_weight=effective_weight)
    ordered = np.array([float(res["views"][str(s).upper()]) for s in symbols], dtype=float)
    return {**res, "ordered_views": ordered, "effective_ml_weight": round(effective_weight, 4)}


def weights_for(method: str, returns: np.ndarray, cov: np.ndarray, max_w: float,
                prior_w: Optional[np.ndarray] = None, setup_scores: Optional[Sequence] = None) -> np.ndarray:
    """Dispatch to a construction method by name: equal_weight, min_variance, erc, hrp, max_diversification, or
    black_litterman (model views from setup scores blended with the prior).

    Args:
        method: the method name.
        returns: return history (T × n), for HRP.
        cov: covariance (n × n).
        max_w: per-asset cap.
        prior_w: market / prior weights for Black–Litterman.
        setup_scores: per-asset scores turned into views for Black–Litterman.
    """
    n = cov.shape[0]
    if method == "equal_weight":
        return equal_weight(n)
    if method == "min_variance":
        return min_variance(cov, max_w)
    if method == "erc":
        return erc(cov, max_w)
    if method == "hrp":
        return hrp(returns, max_w)
    if method == "max_diversification":
        return max_diversification(cov, max_w)
    if method == "black_litterman":
        prior = equal_weight(n) if prior_w is None else np.asarray(prior_w, dtype=float) / np.sum(prior_w)
        q, conf = model_views(setup_scores if setup_scores is not None else [None] * n)
        return max_sharpe(black_litterman_returns(cov, prior, q, conf), cov, max_w)
    raise ValueError(method)


# ── Diagnostics ──────────────────────────────────────────────────────────────
def describe(w: np.ndarray, cov: np.ndarray) -> Dict[str, object]:
    """Summary of a weight vector: volatility, diversification ratio, effective number of positions (1/Σw²), largest
    weight and each asset's share of risk.
    """
    from api.calculations.rebalance import risk_contributions
    rc = risk_contributions(cov, w)
    return {"vol": round(float(np.sqrt(max(w @ cov @ w, 0))), 4),
            "diversification_ratio": round(diversification_ratio(w, cov), 3),
            "effective_n": round(float(1 / np.sum(w ** 2)), 2),
            "max_weight": round(float(w.max()), 4),
            "risk_contributions": [round(float(x), 4) for x in rc]}


def walk_forward(returns: np.ndarray, method: str, max_w: float, lookback: int = 252, rebalance: int = 21,
                 cost_bps: float = 10.0, prior_w: Optional[np.ndarray] = None,
                 setup_fn: Optional[Callable[[int], Sequence]] = None) -> Dict[str, object]:
    """Out-of-sample test: re-estimate on the trailing `lookback` days every `rebalance` days,
    hold (weights drift) until the next rebalance; costs on turnover. `setup_fn(t)` supplies
    the model's set-up scores known at day t (Black-Litterman views)."""
    r = np.asarray(returns, dtype=float)
    T, n = r.shape
    if T < lookback + rebalance:
        return {}
    port, turnover = [], []
    w = np.zeros(n)
    for t in range(lookback, T):
        if (t - lookback) % rebalance == 0:
            win = r[t - lookback:t]
            target = weights_for(method, win, shrunk_cov(win), max_w, prior_w,
                                 setup_fn(t) if setup_fn else None)
            to = float(np.abs(target - w).sum())
            turnover.append(to)
            day = float(target @ r[t]) - to * cost_bps / 1e4
            w = target
        else:
            day = float(w @ r[t])
        port.append(day)
        grown = w * (1 + r[t])
        w = grown / grown.sum() if grown.sum() > 0 else w
    p = np.array(port)
    nav = np.cumprod(1 + p)
    yrs = p.size / PERIODS
    vol = float(p.std(ddof=1) * math.sqrt(PERIODS))
    return {"cagr": round(float(nav[-1] ** (1 / yrs) - 1), 4), "vol": round(vol, 4),
            "sharpe": round(float(p.mean() * PERIODS / vol), 2) if vol > 0 else None,
            "max_drawdown": round(float((nav / np.maximum.accumulate(nav) - 1).min()), 4),
            "turnover_annual": round(float(np.mean(turnover) * PERIODS / rebalance), 2) if turnover else None,
            "nav": nav}
