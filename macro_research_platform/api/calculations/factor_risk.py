"""
Factor risk model — pure math (no I/O): the portfolio's forecast risk split into factor and stock-specific parts.

Model, per position i with value x_i (base currency, signed):
    r_i = Σ_k b_ik f_k + ε_i            daily returns; b from OLS on the factor returns, ε the residual
    F   = EWMA covariance of the factors (half-life 63 trading days, so it reacts to the current regime)
    s_i = EWMA variance of ε_i           stock-specific variance
    Σ   = B F Bᵀ + diag(s)               position covariance implied by the model

Portfolio (in currency per day):
    e = Bᵀ x                             factor exposures ($ per unit factor return)
    factor variance   = eᵀ F e
    specific variance = Σ x_i² s_i
    risk contribution of factor k   = e_k (F e)_k / total variance        (Euler; signed, sums with specific to 1)
    risk contribution of position i = x_i (Σ x)_i / total variance
Stress: factor k moving 2σ alone (e_k · 2σ_k), and with the others moving as they usually do alongside it
(eᵀ F_{·k} / σ_k · 2). Bias test: realised daily P&L of the current holdings over recent days divided by the
model's forecast σ; a standard deviation near 1 means the forecast is right-sized (above 1: under-forecast).
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

import numpy as np

HALFLIFE = 63


def ewma_weights(n: int, halflife: float = HALFLIFE) -> np.ndarray:
    """Weights for n observations, newest last, summing to 1."""
    lam = 0.5 ** (1 / halflife)
    w = lam ** np.arange(n - 1, -1, -1, dtype=float)
    return w / w.sum()


def ewma_cov(R: np.ndarray, halflife: float = HALFLIFE) -> np.ndarray:
    """EWMA covariance of the columns of R (T × K), demeaned with the same weights."""
    R = np.asarray(R, dtype=float)
    w = ewma_weights(R.shape[0], halflife)
    mu = w @ R
    D = R - mu
    return (D * w[:, None]).T @ D / (1 - (w ** 2).sum())


def fit_position(y: np.ndarray, X: np.ndarray, halflife: float = HALFLIFE) -> Dict[str, object]:
    """OLS betas of y on the columns of X (with an intercept) and the EWMA variance of the residual."""
    A = np.column_stack([X, np.ones(len(y))])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    resid = y - A @ coef
    w = ewma_weights(len(resid), halflife)
    spec = float(w @ (resid - w @ resid) ** 2) / (1 - (w ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float((resid ** 2).sum()) / ss_tot if ss_tot > 0 else None
    return {"beta": coef[:-1], "specific_var": spec, "r2": r2}


def decompose(x: np.ndarray, B: np.ndarray, F: np.ndarray, s: np.ndarray) -> Dict[str, object]:
    """Risk of positions x (N) with loadings B (N × K), factor covariance F (K × K) and specific variances s (N)."""
    e = B.T @ x
    Fe = F @ e
    fvar = float(e @ Fe)
    svar = float((x ** 2) @ s)
    total = fvar + svar
    sigma_x = B @ Fe + s * x                                  # Σ x
    return {"exposures": e, "factor_var": fvar, "specific_var": svar, "total_var": total,
            "factor_contrib": (e * Fe / total) if total > 0 else np.zeros_like(e),
            "position_contrib": (x * sigma_x / total) if total > 0 else np.zeros_like(x),
            "specific_contrib": float(svar / total) if total > 0 else 0.0}


def stress(e: np.ndarray, F: np.ndarray, k: int, sigmas: float = 2.0) -> Dict[str, float]:
    """P&L when factor k moves `sigmas` standard deviations: alone, and with the others' usual co-movement."""
    sd = math.sqrt(F[k, k]) if F[k, k] > 0 else 0.0
    if sd == 0:
        return {"alone": 0.0, "correlated": 0.0, "move": 0.0}
    return {"alone": float(e[k] * sigmas * sd), "correlated": float(e @ F[:, k] / sd * sigmas), "move": sigmas * sd}


def bias_stat(realised: Sequence[float], forecast_sd: float) -> Optional[float]:
    """Standard deviation of realised daily P&L over the forecast σ (≈1 when the forecast is right-sized)."""
    r = np.asarray([v for v in realised if v is not None and math.isfinite(v)], dtype=float)
    if forecast_sd <= 0 or len(r) < 20:
        return None
    return float(np.std(r / forecast_sd, ddof=1))


def correlation(F: np.ndarray) -> np.ndarray:
    d = np.sqrt(np.clip(np.diag(F), 1e-18, None))
    return F / np.outer(d, d)


def var_95(sd: float) -> float:
    """One-day 95% value at risk under normality, as a positive loss."""
    return 1.6449 * sd
