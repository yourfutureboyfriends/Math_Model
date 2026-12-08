"""
Institutional Quantitative Econometric, Volatility, Term-Structure & Portfolio Models (Pure Math).

Closes the six highest-impact modeling gaps identified in the platform quantitative audit using
pure NumPy/SciPy (zero I/O, zero PyTorch/OpenMP coupling, strict input validation):

  1. HAR-RV & GJR-GARCH(1,1)-t Volatility Engine:
     • Corsi (2009) Heterogeneous Autoregressive Realized Volatility (daily/weekly/monthly + leverage)
     • Glosten-Jagannathan-Runkle (1993) asymmetric GARCH(1,1) with Student-t innovations via L-BFGS-B
       MLE + multi-step fat-tailed Monte Carlo path simulation for h-day VaR/ES.

  2. Dynamic Diebold-Li (2006) State-Space Yield Curve Model:
     • Nelson-Siegel Level/Slope/Curvature factor extraction + VAR(1) state-space forecasting,
       zero/forward curve reconstruction, exact 12M carry + roll-down, and twist shock profiles.

  3. Engle (2002) DCC-GARCH(1,1) & Rockafellar-Uryasev (2000) Mean-CVaR Optimizer:
     • Time-varying conditional correlation matrix R_t from GJR-GARCH standardized residuals
     • Exact Linear Program (HiGHS) minimizing portfolio Conditional Value-at-Risk (CVaR).

  4. Minnesota-Prior Bayesian VAR (BVAR) & EM-Kalman Dynamic Factor Model (DFM):
     • Closed-form Litterman/Minnesota shrinkage BVAR(p) with multi-step predictive fan charts,
       Pesaran-Shin (1998) Generalized Impulse Responses (GIRFs), and FEVD spillover decomposition
     • True ragged-edge missing-observation Kalman Filter + RTS Smoother DFM with deterministic
       pro-cyclical sign anchoring.

  5. Adrian-Boyarchenko-Giannone (2019) Growth-at-Risk & Discounted Online Hedge/BMA Combiner:
     • Exact LP quantile regression Q_τ(Δy_{t+h} | FCI_t, Δy_t) capturing nonlinear downside tails
     • Adaptive discounted Hedge / Bayesian Model Averaging over proper scoring rules.

  6. Triple-Barrier + Meta-Labeling Signal Filter (López de Prado 2018):
     • Volatility-scaled profit-take / stop-loss / time barriers + secondary probability classifier
       mapping calibrated success probability to half-Kelly bet sizing.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import linprog, minimize
from scipy.special import gammaln

TRADING_DAYS = 252


# ═════════════════════════════════════════════════════════════════════════════
# 1. HAR-RV (Corsi 2009) & GJR-GARCH(1,1)-t (Glosten-Jagannathan-Runkle 1993)
# ═════════════════════════════════════════════════════════════════════════════
def fit_har_rv(
    returns: Sequence[float],
    horizon: int = 5,
    ridge_alpha: float = 1e-2,
) -> Dict[str, Any]:
    """Fit asymmetric HAR-RV model on daily simple/log returns (Corsi 2009 + Patton-Sheppard leverage).

    Regression:
      log(RV_{t+1:t+h}) = c + β_d log(RV_t^{(1)}) + β_w log(RV_t^{(5)}) + β_m log(RV_t^{(22)}) + γ r_t^- + ε
    """
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    h = max(1, int(horizon))
    if len(r) < 60 + h:
        raise ValueError(f"HAR-RV requires at least {60 + h} daily return observations (got {len(r)})")

    eps = 1e-10
    rv_d = np.maximum(r * r, eps)

    def _rolling_mean(arr: np.ndarray, win: int) -> np.ndarray:
        cs = np.cumsum(np.insert(arr, 0, 0.0))
        out = np.full(len(arr), np.nan, dtype=float)
        out[win - 1:] = (cs[win:] - cs[:-win]) / float(win)
        return out

    rv_w = _rolling_mean(rv_d, 5)
    rv_m = _rolling_mean(rv_d, 22)

    # Forward h-day realized variance target
    fwd = np.full(len(r), np.nan, dtype=float)
    for t in range(len(r) - h):
        fwd[t] = float(np.mean(rv_d[t + 1:t + 1 + h]))

    valid = np.isfinite(rv_w) & np.isfinite(rv_m) & np.isfinite(fwd)
    idx = np.where(valid)[0]
    if len(idx) < 30:
        raise ValueError("Insufficient valid windows to fit HAR-RV")

    X = np.column_stack([
        np.ones(len(idx)),
        np.log(rv_d[idx]),
        np.log(rv_w[idx]),
        np.log(rv_m[idx]),
        np.minimum(r[idx], 0.0),  # negative-return leverage term
    ])
    y = np.log(np.maximum(fwd[idx], eps))

    # Ridge-stabilized closed-form normal equations (do not penalize intercept)
    reg = np.diag([0.0, ridge_alpha, ridge_alpha, ridge_alpha, ridge_alpha])
    beta = np.linalg.solve(X.T @ X + reg, X.T @ y)
    y_hat = X @ beta
    ss_res = float(np.sum((y - y_hat) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - ss_res / max(ss_tot, 1e-12)
    resid_var = ss_res / max(len(y) - X.shape[1], 1)

    # Current forecast using most recent observation (Jensen log-normal bias correction +0.5*σ_e^2)
    x_now = np.array([
        1.0,
        math.log(rv_d[-1]),
        math.log(rv_w[-1]),
        math.log(rv_m[-1]),
        min(float(r[-1]), 0.0),
    ])
    log_rv_pred = float(x_now @ beta)
    rv_pred_daily = math.exp(min(log_rv_pred + 0.5 * resid_var, 2.0))
    ann_vol_forecast = math.sqrt(max(rv_pred_daily, eps) * TRADING_DAYS)
    ann_vol_22d = math.sqrt(max(float(rv_m[-1]), eps) * TRADING_DAYS)

    return {
        "model": "HAR-RV-Leverage",
        "horizon_days": h,
        "observations": int(len(idx)),
        "r_squared": round(float(r2), 4),
        "coefficients": {
            "intercept": round(float(beta[0]), 5),
            "beta_daily": round(float(beta[1]), 5),
            "beta_weekly": round(float(beta[2]), 5),
            "beta_monthly": round(float(beta[3]), 5),
            "gamma_leverage": round(float(beta[4]), 5),
        },
        "current_22d_vol_pct": round(ann_vol_22d * 100.0, 2),
        "forecast_vol_pct": round(ann_vol_forecast * 100.0, 2),
        "vol_regime_ratio": round(ann_vol_forecast / max(ann_vol_22d, 1e-6), 3),
    }


def _gjr_garch_filter(
    r_centered: np.ndarray,
    omega: float,
    alpha: float,
    gamma: float,
    beta: float,
    init_var: float,
) -> np.ndarray:
    n = len(r_centered)
    h = np.empty(n, dtype=float)
    h[0] = max(init_var, 1e-10)
    for t in range(1, n):
        e_prev = r_centered[t - 1]
        ind = 1.0 if e_prev < 0.0 else 0.0
        h[t] = max(omega + (alpha + gamma * ind) * (e_prev * e_prev) + beta * h[t - 1], 1e-10)
    return h


def fit_gjr_garch_t(
    returns: Sequence[float],
    horizon: int = 10,
    n_paths: int = 2000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Fit GJR-GARCH(1,1) with Student-t innovations via MLE and simulate multi-step fat-tail VaR/ES.

    Model:
      σ_t^2 = ω + (α + γ·1_{r_{t-1}<0}) ε_{t-1}^2 + β σ_{t-1}^2,   ε_t / σ_t ~ standardized t_ν
    """
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 80:
        raise ValueError(f"GJR-GARCH-t requires at least 80 return observations (got {len(r)})")

    mu = float(np.mean(r))
    rc = r - mu
    s2 = max(float(np.var(rc)), 1e-9)

    def neg_log_lik(params: np.ndarray) -> float:
        omega, alpha, gamma, beta, nu = params
        persistence = alpha + 0.5 * gamma + beta
        if omega <= 1e-12 or alpha < 0.0 or gamma < -alpha or beta < 0.0 or persistence >= 0.996 or nu <= 2.3:
            return 1e12
        h = _gjr_garch_filter(rc, omega, alpha, gamma, beta, s2)
        # Standardized Student-t log-likelihood (unit variance scaling factor (nu - 2) / nu)
        c = gammaln(0.5 * (nu + 1.0)) - gammaln(0.5 * nu) - 0.5 * math.log(math.pi * (nu - 2.0))
        z2 = (rc * rc) / h
        ll = np.sum(c - 0.5 * np.log(h) - 0.5 * (nu + 1.0) * np.log1p(z2 / (nu - 2.0)))
        if not np.isfinite(ll):
            return 1e12
        return float(-ll)

    x0 = np.array([s2 * 0.05, 0.04, 0.08, 0.85, 7.0], dtype=float)
    bounds = [(1e-11, s2 * 2.0), (1e-5, 0.45), (-0.15, 0.50), (0.20, 0.985), (3.2, 40.0)]
    res = minimize(neg_log_lik, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 250})
    omega, alpha, gamma, beta, nu = [float(v) for v in res.x]
    persistence = alpha + 0.5 * gamma + beta
    if persistence >= 0.996:
        scale = 0.99 / max(persistence, 1e-6)
        alpha *= scale
        gamma *= scale
        beta *= scale
        persistence = alpha + 0.5 * gamma + beta

    h_series = _gjr_garch_filter(rc, omega, alpha, gamma, beta, s2)
    # 1-step ahead conditional variance
    last_e = rc[-1]
    h_next = max(omega + (alpha + (gamma if last_e < 0 else 0.0)) * (last_e * last_e) + beta * h_series[-1], 1e-10)
    uncond_var = omega / max(1.0 - persistence, 1e-4)

    # Multi-step Student-t Monte Carlo path simulation (captures vol clustering + leverage + fat tails)
    hor = max(1, int(horizon))
    paths = max(400, int(n_paths))
    rng = np.random.default_rng(int(seed))
    t_scale = math.sqrt((nu - 2.0) / nu)
    cum_ret = np.zeros(paths, dtype=float)
    var_t = np.full(paths, h_next, dtype=float)
    one_day_ret = np.zeros(paths, dtype=float)

    for step in range(hor):
        z = rng.standard_t(df=nu, size=paths) * t_scale
        eps_t = np.sqrt(var_t) * z
        ret_t = mu + eps_t
        if step == 0:
            one_day_ret = ret_t.copy()
        cum_ret += ret_t
        ind = (eps_t < 0.0).astype(float)
        var_t = np.maximum(omega + (alpha + gamma * ind) * (eps_t * eps_t) + beta * var_t, 1e-10)

    def _var_es(sim_rets: np.ndarray, conf: float) -> Tuple[float, float]:
        q = float(np.quantile(sim_rets, 1.0 - conf))
        tail = sim_rets[sim_rets <= q]
        es = float(np.mean(tail)) if len(tail) > 0 else q
        return round(-q * 100.0, 3), round(-es * 100.0, 3)

    var95_1d, es95_1d = _var_es(one_day_ret, 0.95)
    var99_1d, es99_1d = _var_es(one_day_ret, 0.99)
    var95_hd, es95_hd = _var_es(cum_ret, 0.95)
    var99_hd, es99_hd = _var_es(cum_ret, 0.99)

    return {
        "model": "GJR-GARCH(1,1)-t",
        "converged": bool(res.success),
        "observations": int(len(r)),
        "horizon_days": hor,
        "parameters": {
            "mu_daily": round(mu, 6),
            "omega": round(omega, 8),
            "alpha": round(alpha, 4),
            "gamma_leverage": round(gamma, 4),
            "beta": round(beta, 4),
            "df_nu": round(nu, 2),
            "persistence": round(persistence, 4),
        },
        "conditional_vol_ann_pct": round(math.sqrt(h_next * TRADING_DAYS) * 100.0, 2),
        "unconditional_vol_ann_pct": round(math.sqrt(uncond_var * TRADING_DAYS) * 100.0, 2),
        "tail_risk_pct": {
            "var_95_1d": var95_1d,
            "es_95_1d": es95_1d,
            "var_99_1d": var99_1d,
            "es_99_1d": es99_1d,
            f"var_95_{hor}d": var95_hd,
            f"es_95_{hor}d": es95_hd,
            f"var_99_{hor}d": var99_hd,
            f"es_99_{hor}d": es99_hd,
        },
        "standardized_residuals": (rc / np.sqrt(h_series)).tolist(),
        "conditional_vols_daily": np.sqrt(h_series).tolist(),
    }


# ═════════════════════════════════════════════════════════════════════════════
# 2. Dynamic Diebold-Li (2006) State-Space Yield Curve Model
# ═════════════════════════════════════════════════════════════════════════════
def _ns_loadings(maturities_yr: np.ndarray, lam: float) -> np.ndarray:
    """Nelson-Siegel factor loading matrix [M, 3] for (Level, Slope, Curvature)."""
    tau = np.maximum(np.asarray(maturities_yr, dtype=float), 1e-4)
    lt = lam * tau
    e = np.exp(-lt)
    slope = (1.0 - e) / lt
    curv = slope - e
    return np.column_stack([np.ones_like(tau), slope, curv])


def fit_diebold_li_curve(
    maturities_yr: Sequence[float],
    yield_history_pct: Sequence[Sequence[float]],
    forecast_horizons_months: Sequence[int] = (1, 3, 6, 12),
    lam: Optional[float] = None,
) -> Dict[str, Any]:
    """Dynamic Diebold-Li (2006) Nelson-Siegel yield curve factor & VAR(1) forecasting model.

    Inputs:
      maturities_yr     : maturities in years (e.g. [0.25, 0.5, 1, 2, 5, 10, 30])
      yield_history_pct : [T, M] matrix of historical yields in percent (monthly or daily snapshots;
                          works even with T=1 for cross-sectional NSS fit + roll-down!).
    """
    tau = np.asarray(maturities_yr, dtype=float)
    Y = np.atleast_2d(np.asarray(yield_history_pct, dtype=float))
    if Y.shape[1] != len(tau) or len(tau) < 3:
        raise ValueError("Need at least 3 maturities and yield_history_pct of shape [T, len(maturities_yr)]")

    # Select optimal decay λ by minimizing cross-sectional RMSE when not explicitly supplied
    if lam is None:
        best_lam, best_err = 0.7308, float("inf")
        for cand in np.linspace(0.25, 1.40, 24):
            L = _ns_loadings(tau, float(cand))
            f_hat, _, _, _ = np.linalg.lstsq(L, Y.T, rcond=None)
            err = float(np.mean((Y.T - L @ f_hat) ** 2))
            if err < best_err:
                best_err = err
                best_lam = float(cand)
        lam_use = best_lam
    else:
        lam_use = float(lam)

    L = _ns_loadings(tau, lam_use)
    # Cross-sectional factor extraction F: [T, 3] = (Level, Slope, Curvature)
    F = np.linalg.lstsq(L, Y.T, rcond=None)[0].T
    fitted = F @ L.T
    rmse_bps = float(np.sqrt(np.mean((Y - fitted) ** 2)) * 100.0)

    # Fit stabilized VAR(1) on (L_t, S_t, C_t) when T >= 6; otherwise mean-reverting prior
    T = F.shape[0]
    mu_f = np.mean(F, axis=0)
    if T >= 6:
        F_lag = F[:-1] - mu_f
        F_cur = F[1:] - mu_f
        # Ridge-stabilized VAR(1)
        phi = np.linalg.solve(F_lag.T @ F_lag + np.eye(3) * 0.25, F_lag.T @ F_cur).T
        eig_max = float(np.max(np.abs(np.linalg.eigvals(phi))))
        if eig_max >= 0.98:
            phi *= 0.96 / eig_max
    else:
        phi = np.diag([0.95, 0.90, 0.85])

    f_now = F[-1]
    forecasts: Dict[str, List[float]] = {}
    for h in forecast_horizons_months:
        h_int = max(1, int(h))
        phi_h = np.linalg.matrix_power(phi, h_int)
        f_h = mu_f + phi_h @ (f_now - mu_f)
        y_h = (L @ f_h).tolist()
        forecasts[f"{h_int}m"] = [round(float(v), 3) for v in y_h]

    # Exact 12M carry + roll-down per tenor using smooth parametric zero curve
    short_rate = float(L[0] @ f_now)
    roll_analysis: List[Dict[str, Any]] = []
    for idx_m, m in enumerate(tau):
        y_m = float(L[idx_m] @ f_now)
        m_rolled = max(0.083, float(m) - 1.0)
        y_rolled = float(_ns_loadings(np.array([m_rolled]), lam_use)[0] @ f_now)
        mod_dur = float(m) / (1.0 + max(y_m, 0.0) / 200.0)
        carry_bps = (y_m - short_rate) * 100.0
        rolldown_bps = mod_dur * (y_m - y_rolled) * 100.0 if m >= 1.5 else 0.0
        roll_analysis.append({
            "tenor_yr": float(m),
            "fitted_yield_pct": round(y_m, 3),
            "carry_bps": round(carry_bps, 1),
            "rolldown_12m_bps": round(rolldown_bps, 1),
            "total_carry_roll_bps": round(carry_bps + rolldown_bps, 1),
        })

    return {
        "model": "Diebold-Li-2006",
        "lambda_decay": round(lam_use, 4),
        "observations": int(T),
        "rmse_bps": round(rmse_bps, 2),
        "current_factors": {
            "level_pct": round(float(f_now[0]), 3),
            "slope_pct": round(float(f_now[1]), 3),
            "curvature_pct": round(float(f_now[2]), 3),
        },
        "var1_phi": [[round(float(x), 4) for x in row] for row in phi],
        "maturities_yr": [float(m) for m in tau],
        "fitted_latest_pct": [round(float(v), 3) for v in fitted[-1]],
        "forecasts_pct": forecasts,
        "carry_rolldown": roll_analysis,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 3. Engle (2002) DCC-GARCH(1,1) & Rockafellar-Uryasev (2000) Mean-CVaR LP
# ═════════════════════════════════════════════════════════════════════════════
def fit_dcc_garch(
    returns_matrix: Sequence[Sequence[float]],
    names: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Two-step Engle (2002) Dynamic Conditional Correlation GARCH(1,1).

    Step 1: Univariate GJR-GARCH(1,1) standardized residuals ε_t.
    Step 2: Q_t = (1 - a - b) Q̄ + a ε_{t-1} ε_{t-1}' + b Q_{t-1}, R_t = diag(Q_t)^{-1/2} Q_t diag(Q_t)^{-1/2}.
    """
    R = np.asarray(returns_matrix, dtype=float)
    if R.ndim != 2 or R.shape[0] < 80 or R.shape[1] < 2:
        raise ValueError("DCC-GARCH requires a [T>=80, N>=2] return matrix")
    T, N = R.shape
    labels = list(names) if names is not None and len(names) == N else [f"Asset_{i+1}" for i in range(N)]

    eps = np.zeros_like(R)
    last_vols = np.zeros(N, dtype=float)
    for i in range(N):
        g = fit_gjr_garch_t(R[:, i], horizon=1, n_paths=400, seed=42 + i)
        eps[:, i] = np.asarray(g["standardized_residuals"], dtype=float)
        last_vols[i] = float(g["conditional_vol_ann_pct"]) / 100.0

    Q_bar = np.corrcoef(eps, rowvar=False)
    Q_bar = 0.5 * (Q_bar + Q_bar.T)
    np.fill_diagonal(Q_bar, 1.0)
    # Ensure positive definiteness
    eigvals, eigvecs = np.linalg.eigh(Q_bar)
    Q_bar = eigvecs @ np.diag(np.maximum(eigvals, 1e-4)) @ eigvecs.T

    def dcc_nll(params: np.ndarray) -> float:
        a, b = float(params[0]), float(params[1])
        if a < 1e-5 or b < 1e-5 or a + b >= 0.992:
            return 1e12
        Qt = Q_bar.copy()
        nll = 0.0
        for t in range(1, T):
            e_prev = eps[t - 1]
            Qt = (1.0 - a - b) * Q_bar + a * np.outer(e_prev, e_prev) + b * Qt
            d = np.sqrt(np.maximum(np.diag(Qt), 1e-8))
            Rt = Qt / np.outer(d, d)
            Rt = 0.5 * (Rt + Rt.T) + np.eye(N) * 1e-6
            sign, logdet = np.linalg.slogdet(Rt)
            if sign <= 0:
                return 1e12
            et = eps[t]
            quad = float(et @ np.linalg.solve(Rt, et))
            nll += 0.5 * (logdet + quad)
        return float(nll)

    res = minimize(dcc_nll, np.array([0.04, 0.92]), method="L-BFGS-B", bounds=[(1e-4, 0.30), (0.50, 0.985)])
    a, b = float(res.x[0]), float(res.x[1])
    if a + b >= 0.992:
        b = 0.98 - a

    Qt = Q_bar.copy()
    for t in range(1, T):
        e_prev = eps[t - 1]
        Qt = (1.0 - a - b) * Q_bar + a * np.outer(e_prev, e_prev) + b * Qt
    d = np.sqrt(np.maximum(np.diag(Qt), 1e-8))
    R_now = Qt / np.outer(d, d)
    R_now = np.clip(0.5 * (R_now + R_now.T), -1.0, 1.0)
    np.fill_diagonal(R_now, 1.0)

    cov_now = np.outer(last_vols, last_vols) * R_now
    off_mask = ~np.eye(N, dtype=bool)
    avg_corr_now = float(np.mean(R_now[off_mask]))
    avg_corr_uncond = float(np.mean(Q_bar[off_mask]))

    return {
        "model": "DCC-GARCH(1,1)",
        "converged": bool(res.success),
        "names": labels,
        "dcc_params": {"a": round(a, 4), "b": round(b, 4), "persistence": round(a + b, 4)},
        "avg_pairwise_corr_now": round(avg_corr_now, 4),
        "avg_pairwise_corr_unconditional": round(avg_corr_uncond, 4),
        "correlation_shift": round(avg_corr_now - avg_corr_uncond, 4),
        "annualized_vols_pct": {labels[i]: round(float(last_vols[i]) * 100.0, 2) for i in range(N)},
        "dynamic_correlation_matrix": [[round(float(v), 4) for v in row] for row in R_now],
        "conditional_cov_annual": [[round(float(v), 6) for v in row] for row in cov_now],
    }


def optimize_mean_cvar(
    returns_matrix: Sequence[Sequence[float]],
    alpha: float = 0.95,
    min_return_annual: Optional[float] = None,
    max_weight: float = 0.40,
    names: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Exact Rockafellar & Uryasev (2000) Mean-CVaR Linear Program via HiGHS.

    Variables x = [w_1..w_N, zeta, u_1..u_T]:
      min  zeta + (1 / ((1 - alpha) * T)) * sum(u_t)
      s.t. -r_t' w - zeta - u_t <= 0,  u_t >= 0,  sum(w_i) = 1,  0 <= w_i <= max_w
    """
    R = np.asarray(returns_matrix, dtype=float)
    if R.ndim != 2 or R.shape[0] < 30 or R.shape[1] < 2:
        raise ValueError("Mean-CVaR requires a [T>=30, N>=2] return matrix")
    T, N = R.shape
    a = float(np.clip(alpha, 0.80, 0.995))
    cap = max(float(max_weight), 1.0 / N)
    labels = list(names) if names is not None and len(names) == N else [f"Asset_{i+1}" for i in range(N)]

    # Decision vector: [w (N), zeta (1), u (T)]
    n_vars = N + 1 + T
    c = np.zeros(n_vars, dtype=float)
    c[N] = 1.0
    c[N + 1:] = 1.0 / ((1.0 - a) * T)

    # Inequality constraints: -R w - zeta - u <= 0
    A_ub = np.zeros((T + (1 if min_return_annual is not None else 0), n_vars), dtype=float)
    b_ub = np.zeros(A_ub.shape[0], dtype=float)
    A_ub[:T, :N] = -R
    A_ub[:T, N] = -1.0
    A_ub[:T, N + 1:] = -np.eye(T)

    mu_ann = np.mean(R, axis=0) * TRADING_DAYS
    if min_return_annual is not None:
        A_ub[T, :N] = -mu_ann
        b_ub[T] = -float(min_return_annual)

    # Equality constraint: sum(w) = 1
    A_eq = np.zeros((1, n_vars), dtype=float)
    A_eq[0, :N] = 1.0
    b_eq = np.array([1.0], dtype=float)

    bounds = [(0.0, cap)] * N + [(None, None)] + [(0.0, None)] * T
    res = linprog(c, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")

    if not res.success or res.x is None:
        # Relax return constraint if infeasible
        res = linprog(c, A_ub=A_ub[:T], b_ub=b_ub[:T], A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")

    w = np.clip(res.x[:N], 0.0, cap)
    w /= max(float(w.sum()), 1e-12)
    port_r = R @ w
    ew_r = R @ (np.ones(N) / N)

    def _tail(series: np.ndarray) -> Tuple[float, float]:
        q = float(np.quantile(series, 1.0 - a))
        tail = series[series <= q]
        es = float(np.mean(tail)) if len(tail) > 0 else q
        return -q * 100.0, -es * 100.0

    var_opt, cvar_opt = _tail(port_r)
    var_ew, cvar_ew = _tail(ew_r)

    return {
        "model": "Rockafellar-Uryasev-Mean-CVaR",
        "success": bool(res.success),
        "alpha": a,
        "weights": {labels[i]: round(float(w[i]), 4) for i in range(N)},
        "expected_return_annual_pct": round(float(w @ mu_ann) * 100.0, 2),
        "annual_vol_pct": round(float(np.std(port_r, ddof=1) * math.sqrt(TRADING_DAYS)) * 100.0, 2),
        "var_daily_pct": round(var_opt, 3),
        "cvar_daily_pct": round(cvar_opt, 3),
        "equal_weight_cvar_daily_pct": round(cvar_ew, 3),
        "cvar_reduction_pct": round((1.0 - cvar_opt / max(cvar_ew, 1e-9)) * 100.0, 2),
    }


# ═════════════════════════════════════════════════════════════════════════════
# 4. Minnesota-Prior Bayesian VAR (BVAR) & EM-Kalman Dynamic Factor Model (DFM)
# ═════════════════════════════════════════════════════════════════════════════
def fit_minnesota_bvar(
    data_matrix: Sequence[Sequence[float]],
    var_names: Sequence[str],
    lags: int = 2,
    horizon: int = 6,
    lambda1: float = 0.20,
    lambda2: float = 0.50,
) -> Dict[str, Any]:
    """Closed-form Litterman / Minnesota-Prior Bayesian VAR(p) with GIRFs & FEVD spillovers.

    Shrinks each variable's own first lag toward random-walk (1.0) and all cross/higher lags
    toward 0.0 with variance scaled by (λ₁/l)² and (λ₁λ₂/l)²(σ_i²/σ_j²).
    """
    Y = np.asarray(data_matrix, dtype=float)
    p = max(1, int(lags))
    H = max(1, int(horizon))
    if Y.ndim != 2 or Y.shape[0] < p + 12 or Y.shape[1] < 2:
        raise ValueError(f"BVAR({p}) requires at least {p + 12} rows and >= 2 variables")
    T, K = Y.shape
    names = list(var_names) if len(var_names) == K else [f"V{i+1}" for i in range(K)]

    # Univariate AR(1) residual scales σ_i for Minnesota scaling
    sigmas = np.ones(K, dtype=float)
    for i in range(K):
        yi = Y[1:, i]
        xi = np.column_stack([np.ones(T - 1), Y[:-1, i]])
        bi = np.linalg.lstsq(xi, yi, rcond=None)[0]
        res_i = yi - xi @ bi
        sigmas[i] = max(float(np.std(res_i, ddof=1)), 1e-4)

    # Build lagged design matrix X: [T-p, 1 + K*p] and target Y_eff: [T-p, K]
    n_eff = T - p
    X_cols = [np.ones(n_eff, dtype=float)]
    for lag in range(1, p + 1):
        X_cols.append(Y[p - lag:T - lag, :])
    X = np.column_stack(X_cols)
    Y_eff = Y[p:, :]
    M = X.shape[1]

    # Equation-by-equation conjugate Normal posterior under independent Minnesota prior
    B_post = np.zeros((M, K), dtype=float)
    E_post = np.zeros_like(Y_eff)
    XtX = X.T @ X

    for i in range(K):
        b0 = np.zeros(M, dtype=float)
        v0 = np.zeros(M, dtype=float)
        v0[0] = (10.0 * sigmas[i]) ** 2  # diffuse intercept prior
        for lag in range(1, p + 1):
            for j in range(K):
                col_idx = 1 + (lag - 1) * K + j
                if i == j:
                    b0[col_idx] = 1.0 if lag == 1 else 0.0
                    v0[col_idx] = (lambda1 / lag) ** 2
                else:
                    b0[col_idx] = 0.0
                    v0[col_idx] = ((lambda1 * lambda2 / lag) ** 2) * ((sigmas[i] / sigmas[j]) ** 2)
        P0 = np.diag(1.0 / np.maximum(v0, 1e-10))
        prec = P0 + XtX / (sigmas[i] ** 2)
        rhs = P0 @ b0 + (X.T @ Y_eff[:, i]) / (sigmas[i] ** 2)
        B_post[:, i] = np.linalg.solve(prec, rhs)
        E_post[:, i] = Y_eff[:, i] - X @ B_post[:, i]

    Sigma_u = (E_post.T @ E_post) / max(n_eff - M, 1)
    Sigma_u = 0.5 * (Sigma_u + Sigma_u.T) + np.eye(K) * 1e-8

    # Extract lag matrices A_1..A_p and intercept c_vec
    c_vec = B_post[0, :]
    A_mats = [B_post[1 + (l - 1) * K:1 + l * K, :].T for l in range(1, p + 1)]

    # Multi-step point forecasts & MA(∞) impulse matrices Phi_h
    hist = list(Y[-p:])
    fcast = np.zeros((H, K), dtype=float)
    for step in range(H):
        nxt = c_vec.copy()
        for l in range(1, p + 1):
            nxt += A_mats[l - 1] @ hist[-l]
        fcast[step] = nxt
        hist.append(nxt)

    Phi: List[np.ndarray] = [np.eye(K)]
    for h in range(1, H):
        ph = np.zeros((K, K), dtype=float)
        for l in range(1, min(h, p) + 1):
            ph += A_mats[l - 1] @ Phi[h - l]
        Phi.append(ph)

    # Predictive error std per horizon + Pesaran-Shin (1998) GIRF & FEVD (order-invariant!)
    fcast_std = np.zeros((H, K), dtype=float)
    mse = np.zeros((K, K), dtype=float)
    girf: Dict[str, Dict[str, List[float]]] = {s: {r_name: [] for r_name in names} for s in names}
    fevd_num = np.zeros((K, K), dtype=float)

    for h in range(H):
        mse = mse + Phi[h] @ Sigma_u @ Phi[h].T
        fcast_std[h] = np.sqrt(np.maximum(np.diag(mse), 1e-10))
        for j in range(K):
            e_j = np.zeros(K)
            e_j[j] = 1.0
            resp = (Phi[h] @ Sigma_u @ e_j) / math.sqrt(max(float(Sigma_u[j, j]), 1e-10))
            for i in range(K):
                girf[names[j]][names[i]].append(round(float(resp[i]), 4))
                fevd_num[i, j] += float(resp[i] ** 2)

    fevd_pct: Dict[str, Dict[str, float]] = {}
    for i in range(K):
        row_sum = max(float(np.sum(fevd_num[i])), 1e-12)
        fevd_pct[names[i]] = {names[j]: round(float(fevd_num[i, j] / row_sum) * 100.0, 1) for j in range(K)}

    return {
        "model": f"Minnesota-BVAR({p})",
        "variables": names,
        "observations": int(T),
        "horizon": H,
        "priors": {"lambda1": lambda1, "lambda2": lambda2},
        "forecasts": {
            names[i]: {
                "mean": [round(float(fcast[h, i]), 4) for h in range(H)],
                "p10": [round(float(fcast[h, i] - 1.2816 * fcast_std[h, i]), 4) for h in range(H)],
                "p90": [round(float(fcast[h, i] + 1.2816 * fcast_std[h, i]), 4) for h in range(H)],
            }
            for i in range(K)
        },
        "girf_1sd_shock": girf,
        "fevd_spillover_pct": fevd_pct,
    }


def fit_kalman_dfm(
    panel_matrix: Sequence[Sequence[float]],
    var_names: Optional[Sequence[str]] = None,
    n_factors: int = 1,
    max_iter: int = 12,
) -> Dict[str, Any]:
    """Ragged-edge-safe EM-Kalman Dynamic Factor Model (Giannone-Reichlin-Small 2008 style).

    State space:
      x_t = Λ f_t + e_t,  e_t ~ N(0, R)  (handles NaN missing entries via observed-row subsetting!)
      f_t = A f_{t-1} + u_t, u_t ~ N(0, Q)
    Deterministic sign anchoring ensures Factor 1 always aligns positively with pro-cyclical series.
    """
    X_raw = np.asarray(panel_matrix, dtype=float)
    if X_raw.ndim != 2 or X_raw.shape[0] < 12 or X_raw.shape[1] < 2:
        raise ValueError("Kalman DFM requires at least 12 time steps and >= 2 indicator series")
    T, N = X_raw.shape
    k = max(1, min(int(n_factors), N - 1, 3))
    names = list(var_names) if var_names is not None and len(var_names) == N else [f"S{i+1}" for i in range(N)]

    # Standardize observed values per column (strictly ignoring NaNs, zero bfill!)
    col_means = np.nanmean(X_raw, axis=0)
    col_stds = np.nanstd(X_raw, axis=0)
    col_stds = np.where((np.isfinite(col_stds)) & (col_stds > 1e-8), col_stds, 1.0)
    X = (X_raw - col_means) / col_stds

    # Initialize loadings via SVD on zero-imputed standardized panel
    X0 = np.where(np.isfinite(X), X, 0.0)
    _, _, vt = np.linalg.svd(X0, full_matrices=False)
    Lambda = vt[:k, :].T.copy()  # [N, k]
    A = np.eye(k) * 0.75
    Q = np.eye(k) * 0.35
    R_diag = np.full(N, 0.5, dtype=float)

    f_filt = np.zeros((T, k), dtype=float)
    P_filt = np.zeros((T, k, k), dtype=float)
    f_pred = np.zeros((T, k), dtype=float)
    P_pred = np.zeros((T, k, k), dtype=float)

    for _ in range(max(1, int(max_iter))):
        # E-step: Kalman Filter with exact missing-row updates
        f_curr = np.zeros(k, dtype=float)
        P_curr = np.eye(k, dtype=float)
        for t in range(T):
            fp = A @ f_curr
            Pp = A @ P_curr @ A.T + Q
            f_pred[t] = fp
            P_pred[t] = Pp
            obs = np.where(np.isfinite(X[t]))[0]
            if len(obs) > 0:
                H_t = Lambda[obs, :]
                R_t = np.diag(R_diag[obs])
                innov = X[t, obs] - H_t @ fp
                S_t = H_t @ Pp @ H_t.T + R_t
                K_t = np.linalg.solve(S_t, H_t @ Pp).T
                f_curr = fp + K_t @ innov
                P_curr = (np.eye(k) - K_t @ H_t) @ Pp
                P_curr = 0.5 * (P_curr + P_curr.T)
            else:
                f_curr, P_curr = fp, Pp
            f_filt[t] = f_curr
            P_filt[t] = P_curr

        # Rauch-Tung-Striebel (RTS) Smoother
        f_smooth = f_filt.copy()
        P_smooth = P_filt.copy()
        for t in range(T - 2, -1, -1):
            J_t = np.linalg.solve(P_pred[t + 1] + np.eye(k) * 1e-8, A @ P_filt[t]).T
            f_smooth[t] = f_filt[t] + J_t @ (f_smooth[t + 1] - f_pred[t + 1])
            P_smooth[t] = P_filt[t] + J_t @ (P_smooth[t + 1] - P_pred[t + 1]) @ J_t.T

        # M-step: Update A, Q, Lambda, R_diag using observed entries only
        F_lag = f_smooth[:-1]
        F_cur = f_smooth[1:]
        A = np.linalg.solve(F_lag.T @ F_lag + np.eye(k) * 0.2, F_lag.T @ F_cur).T
        eig_max = float(np.max(np.abs(np.linalg.eigvals(A))))
        if eig_max >= 0.98:
            A *= 0.95 / eig_max
        U = F_cur - F_lag @ A.T
        Q = (U.T @ U) / max(T - 1, 1) + np.eye(k) * 1e-4

        for i in range(N):
            obs_t = np.where(np.isfinite(X[:, i]))[0]
            if len(obs_t) >= k + 2:
                Fi = f_smooth[obs_t]
                xi = X[obs_t, i]
                Lambda[i] = np.linalg.solve(Fi.T @ Fi + np.eye(k) * 0.1, Fi.T @ xi)
                resid = xi - Fi @ Lambda[i]
                R_diag[i] = max(float(np.mean(resid ** 2)), 0.05)

    # Deterministic pro-cyclical sign anchoring on Factor 1
    pro_hints = ("indpro", "payems", "gdp", "pmi", "ism", "retail", "growth", "activity")
    anc = [i for i, n in enumerate(names) if any(h in n.lower() for h in pro_hints)]
    sign_ref = float(np.mean(Lambda[anc, 0])) if anc else float(np.mean(Lambda[:, 0]))
    if sign_ref < 0.0:
        Lambda[:, 0] *= -1.0
        f_filt[:, 0] *= -1.0
        f_smooth[:, 0] *= -1.0

    next_factor = A @ f_filt[-1]
    return {
        "model": "EM-Kalman-DFM",
        "observations": int(T),
        "n_factors": k,
        "missing_cells_handled": int(np.isnan(X_raw).sum()),
        "latest_filtered_factor": [round(float(v), 4) for v in f_filt[-1]],
        "next_step_forecast": [round(float(v), 4) for v in next_factor],
        "transition_matrix": [[round(float(v), 4) for v in row] for row in A],
        "loadings": {names[i]: [round(float(v), 4) for v in Lambda[i]] for i in range(N)},
        "filtered_series_f1": [round(float(v), 4) for v in f_filt[:, 0]],
        "smoothed_series_f1": [round(float(v), 4) for v in f_smooth[:, 0]],
    }


# ═════════════════════════════════════════════════════════════════════════════
# 5. ABG (2019) Growth-at-Risk Quantile Regression & Discounted Online Hedge
# ═════════════════════════════════════════════════════════════════════════════
def _lp_quantile_regression(X: np.ndarray, y: np.ndarray, tau: float) -> np.ndarray:
    """Exact Linear Programming Quantile Regression minimizing pinball loss via HiGHS."""
    n, p = X.shape
    # Variables: [beta_pos (p), beta_neg (p), u_pos (n), u_neg (n)]
    c = np.concatenate([
        np.zeros(2 * p, dtype=float),
        np.full(n, float(tau), dtype=float),
        np.full(n, 1.0 - float(tau), dtype=float),
    ])
    A_eq = np.hstack([X, -X, np.eye(n), -np.eye(n)])
    b_eq = y
    res = linprog(c, A_eq=A_eq, b_eq=b_eq, bounds=(0.0, None), method="highs")
    if not res.success or res.x is None:
        return np.linalg.lstsq(X, y, rcond=None)[0]
    return res.x[:p] - res.x[p:2 * p]


def fit_growth_at_risk(
    fci: Sequence[float],
    growth_current: Sequence[float],
    growth_future: Sequence[float],
    quantiles: Sequence[float] = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90),
    current_fci: Optional[float] = None,
    current_growth: Optional[float] = None,
) -> Dict[str, Any]:
    """Adrian, Boyarchenko & Giannone (2019, AER) 'Vulnerable Growth' Growth-at-Risk engine.

    Estimates conditional quantiles Q_τ(Δy_{t+h} | FCI_t, Δy_t) via exact LP pinball minimization
    with non-crossing enforcement, capturing asymmetric downside vulnerability when FCI tightens.
    """
    f = np.asarray(fci, dtype=float)
    gc = np.asarray(growth_current, dtype=float)
    gf = np.asarray(growth_future, dtype=float)
    mask = np.isfinite(f) & np.isfinite(gc) & np.isfinite(gf)
    f, gc, gf = f[mask], gc[mask], gf[mask]
    if len(gf) < 25:
        raise ValueError(f"Growth-at-Risk requires at least 25 valid observations (got {len(gf)})")

    qs = sorted(float(q) for q in quantiles if 0.01 <= float(q) <= 0.99)
    X = np.column_stack([np.ones(len(gf)), f, gc])
    x_now = np.array([
        1.0,
        float(current_fci) if current_fci is not None else float(f[-1]),
        float(current_growth) if current_growth is not None else float(gc[-1]),
    ])

    raw_preds: List[float] = []
    fci_slopes: Dict[str, float] = {}
    for q in qs:
        beta = _lp_quantile_regression(X, gf, q)
        raw_preds.append(float(x_now @ beta))
        fci_slopes[f"q{int(round(q * 100)):02d}"] = round(float(beta[1]), 4)

    # Enforce strict non-crossing across quantiles
    mono_preds = np.sort(np.asarray(raw_preds, dtype=float))
    q_map = {f"q{int(round(qs[i] * 100)):02d}": round(float(mono_preds[i]), 3) for i in range(len(qs))}

    q05 = q_map.get("q05", float(mono_preds[0]))
    q50 = q_map.get("q50", float(np.median(mono_preds)))
    q90 = q_map.get("q90", float(mono_preds[-1]))
    # Bowley-style downside asymmetry: negative => heavier left tail than right tail
    tail_asymmetry = (q90 - q50) - (q50 - q05)

    return {
        "model": "ABG-2019-Growth-at-Risk",
        "observations": int(len(gf)),
        "eval_inputs": {"fci": round(float(x_now[1]), 3), "current_growth_pct": round(float(x_now[2]), 3)},
        "conditional_quantiles_pct": q_map,
        "growth_at_risk_5pct": round(float(q05), 3),
        "median_growth_pct": round(float(q50), 3),
        "tail_asymmetry_pp": round(float(tail_asymmetry), 3),
        "fci_quantile_slopes": fci_slopes,
    }


class DiscountedHedgeEnsemble:
    """Adaptive Discounted Hedge / Online Bayesian Model Averaging Combiner.

    Updates weights over time using exponentially discounted proper scoring losses (Brier, log-loss,
    or squared error):
      w_{m,t} ∝ w_{m,t-1}^δ * exp(-η * loss_{m,t}) + floor
    Ensures rapid adaptation across macro regime shifts without collapsing to a single expert.
    """

    def __init__(
        self,
        model_names: Sequence[str],
        *,
        eta: float = 1.5,
        discount: float = 0.96,
        min_weight: float = 0.02,
    ) -> None:
        if not model_names:
            raise ValueError("model_names must be non-empty")
        self.names = list(model_names)
        self.eta = float(eta)
        self.discount = float(np.clip(discount, 0.50, 1.0))
        self.min_weight = float(np.clip(min_weight, 0.0, 0.5 / len(self.names)))
        self.weights = np.full(len(self.names), 1.0 / len(self.names), dtype=float)
        self.cum_loss = np.zeros(len(self.names), dtype=float)
        self.steps = 0

    def update(self, losses: Sequence[float]) -> Dict[str, float]:
        arr = np.asarray(losses, dtype=float)
        if len(arr) != len(self.names):
            raise ValueError("losses length must match model_names")
        self.cum_loss = self.discount * self.cum_loss + arr
        # Shift losses by min for numerical stability
        shifted = arr - float(np.min(arr))
        raw = (self.weights ** self.discount) * np.exp(-self.eta * shifted)
        raw = raw / max(float(np.sum(raw)), 1e-12)
        # Apply diversity floor and re-normalize
        raw = np.maximum(raw, self.min_weight)
        self.weights = raw / float(np.sum(raw))
        self.steps += 1
        return self.weight_map()

    def predict(self, model_predictions: Sequence[float]) -> float:
        preds = np.asarray(model_predictions, dtype=float)
        return float(np.dot(self.weights, preds))

    def weight_map(self) -> Dict[str, float]:
        return {self.names[i]: round(float(self.weights[i]), 4) for i in range(len(self.names))}


# ═════════════════════════════════════════════════════════════════════════════
# 6. Triple-Barrier Labeling & Meta-Labeling Filter (López de Prado 2018)
# ═════════════════════════════════════════════════════════════════════════════
def triple_barrier_labels(
    prices: Sequence[float],
    primary_signals: Sequence[float],
    pt_mult: float = 2.0,
    sl_mult: float = 1.5,
    max_horizon: int = 20,
    vol_span: int = 21,
) -> Dict[str, Any]:
    """Volatility-scaled Triple-Barrier Method (López de Prado 2018, Ch. 3).

    Evaluates each active primary signal (+1 long / -1 short) against dynamic profit-take (+pt*σ),
    stop-loss (-sl*σ), and vertical time barriers. Returns binary meta-labels (1 = hit profit or
    positive return at horizon, 0 = stopped out or negative).
    """
    px = np.asarray(prices, dtype=float)
    sig = np.sign(np.asarray(primary_signals, dtype=float))
    if len(px) != len(sig) or len(px) < vol_span + max_horizon + 5:
        raise ValueError("prices and primary_signals must align with sufficient length")

    rets = np.diff(np.log(np.maximum(px, 1e-8)), prepend=math.log(max(px[0], 1e-8)))
    rets[0] = 0.0
    # Causal EWMA daily volatility
    alpha_ewm = 2.0 / (vol_span + 1.0)
    vol = np.zeros(len(px), dtype=float)
    v = float(np.var(rets[1:vol_span + 1])) if len(rets) > vol_span else 1e-4
    for t in range(len(px)):
        v = (1.0 - alpha_ewm) * v + alpha_ewm * (rets[t] * rets[t])
        vol[t] = max(math.sqrt(v), 0.002)

    records: List[Dict[str, Any]] = []
    H = max(1, int(max_horizon))
    for t in range(vol_span, len(px) - H):
        side = float(sig[t])
        if side == 0.0:
            continue
        p0 = px[t]
        sigma_h = vol[t] * math.sqrt(H)
        pt = pt_mult * sigma_h
        sl = sl_mult * sigma_h
        exit_reason = "time"
        realized = side * ((px[t + H] / p0) - 1.0)
        held = H
        for k in range(1, H + 1):
            r_k = side * ((px[t + k] / p0) - 1.0)
            if r_k >= pt:
                exit_reason = "profit_take"
                realized = r_k
                held = k
                break
            if r_k <= -sl:
                exit_reason = "stop_loss"
                realized = r_k
                held = k
                break
        records.append({
            "index": int(t),
            "side": int(side),
            "meta_label": 1 if realized > 0.0 else 0,
            "realized_return": round(float(realized), 5),
            "exit_reason": exit_reason,
            "holding_days": int(held),
        })

    hit_rate = float(np.mean([r["meta_label"] for r in records])) if records else 0.0
    return {
        "model": "Triple-Barrier-Meta-Labeling",
        "events": len(records),
        "hit_rate": round(hit_rate, 4),
        "profit_take_count": sum(1 for r in records if r["exit_reason"] == "profit_take"),
        "stop_loss_count": sum(1 for r in records if r["exit_reason"] == "stop_loss"),
        "time_exit_count": sum(1 for r in records if r["exit_reason"] == "time"),
        "records": records,
    }


def fit_meta_labeling_filter(
    features: Sequence[Sequence[float]],
    meta_labels: Sequence[int],
    current_features: Sequence[float],
    primary_side: int = 1,
    l2_reg: float = 0.5,
) -> Dict[str, Any]:
    """Secondary L2-regularized meta-classifier mapping signal quality probability to bet sizing.

    Given primary direction (`+1` or `-1`), estimates P(success | market context) and computes
    calibrated half-Kelly size multiplier `clip(2*p - 1, 0, 1)` so low-conviction signals are gated.
    """
    X_raw = np.asarray(features, dtype=float)
    y = np.asarray(meta_labels, dtype=float)
    if X_raw.ndim != 2 or len(y) != X_raw.shape[0] or len(y) < 15:
        raise ValueError("Meta-labeling filter requires at least 15 labeled signal events")

    mu = np.mean(X_raw, axis=0)
    sd = np.where(np.std(X_raw, axis=0) > 1e-8, np.std(X_raw, axis=0), 1.0)
    X = (X_raw - mu) / sd

    def obj(params: np.ndarray) -> Tuple[float, np.ndarray]:
        b0, w = params[0], params[1:]
        z = np.clip(b0 + X @ w, -30.0, 30.0)
        p = 1.0 / (1.0 + np.exp(-z))
        loss = -np.mean(y * np.log(np.clip(p, 1e-12, 1.0)) + (1.0 - y) * np.log(np.clip(1.0 - p, 1e-12, 1.0)))
        loss += 0.5 * l2_reg * float(np.dot(w, w)) / len(y)
        err = (p - y) / len(y)
        return float(loss), np.concatenate([[float(err.sum())], X.T @ err + (l2_reg / len(y)) * w])

    res = minimize(obj, np.zeros(X.shape[1] + 1), method="L-BFGS-B", jac=True)
    b0, w = float(res.x[0]), res.x[1:]
    x_now = (np.asarray(current_features, dtype=float) - mu) / sd
    z_now = float(np.clip(b0 + x_now @ w, -30.0, 30.0))
    prob = 1.0 / (1.0 + math.exp(-z_now))
    # Calibrated half-Kelly / probability bet-size scalar
    size_mult = float(np.clip(2.0 * prob - 1.0, 0.0, 1.0))
    side = 1 if primary_side >= 0 else -1

    return {
        "model": "Meta-Labeling-Secondary-Filter",
        "events_trained": int(len(y)),
        "primary_side": side,
        "success_probability": round(prob, 4),
        "bet_size_multiplier": round(size_mult, 4),
        "filtered_position": round(side * size_mult, 4),
        "action": "TAKE" if size_mult >= 0.15 else "SKIP_LOW_EDGE",
    }
