"""
Comprehensive Unit & API Tests for the Institutional Quantitative Models Suite & Bug Fixes.

Zero PyTorch imports (keeps LightGBM / SciPy / NumPy OpenMP-isolated).
Tests:
  1. HAR-RV Asymmetric Volatility (Corsi 2009)
  2. GJR-GARCH(1,1)-t MLE + Multi-Step Fat-Tail Monte Carlo VaR/ES
  3. Dynamic Diebold-Li (2006) State-Space Yield Curve Model
  4. Engle (2002) DCC-GARCH(1,1) Dynamic Correlations & Rockafellar-Uryasev Mean-CVaR LP
  5. Minnesota-Prior Bayesian VAR (GIRF + FEVD) & EM-Kalman Ragged-Edge DFM
  6. ABG (2019) Growth-at-Risk Quantile Regression & Discounted Hedge BMA Ensemble
  7. Triple-Barrier + Meta-Labeling Signal Filter (López de Prado 2018)
  8. Existing Model Bug Fixes (RecessionModel L-BFGS-B calibration, CreditStress/FCI neutral-0 retention,
     NowcastingModel no-bfill + pro-cyclical sign anchoring, optimizer soft regime shrunk cov + relative BL)
  9. FastAPI `/api/v1/models/*` Router Endpoints
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from api.calculations import optimizer, quant_models as qm
from api.main import app


def _synth_garch_returns(n: int = 320, seed: int = 123) -> np.ndarray:
    rng = np.random.default_rng(seed)
    r = np.zeros(n, dtype=float)
    h = 0.00012
    for t in range(1, n):
        ind = 1.0 if r[t - 1] < 0 else 0.0
        h = 5e-6 + (0.05 + 0.12 * ind) * (r[t - 1] ** 2) + 0.84 * h
        r[t] = 0.0002 + np.sqrt(h) * rng.standard_t(df=6.0) * np.sqrt(4.0 / 6.0)
    return r


def test_har_rv_and_gjr_garch_t_tail_risk():
    rets = _synth_garch_returns(320, seed=7)
    har = qm.fit_har_rv(rets, horizon=5)
    assert har["model"] == "HAR-RV-Leverage"
    assert har["forecast_vol_pct"] > 0.0
    assert -1.0 <= har["r_squared"] <= 1.0

    gjr = qm.fit_gjr_garch_t(rets, horizon=10, n_paths=1200, seed=7)
    assert gjr["model"] == "GJR-GARCH(1,1)-t"
    assert 0.0 < gjr["parameters"]["persistence"] < 1.0
    assert gjr["parameters"]["df_nu"] >= 3.2
    tr = gjr["tail_risk_pct"]
    assert tr["es_95_1d"] >= tr["var_95_1d"] > 0.0
    assert tr["var_99_10d"] >= tr["var_95_10d"] > 0.0


def test_diebold_li_dynamic_yield_curve_and_rolldown():
    tau = [0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0]
    rng = np.random.default_rng(11)
    # 18 monthly yield curve snapshots with realistic Level/Slope/Curvature dynamics
    L = qm._ns_loadings(np.array(tau), 0.70)
    factors = np.zeros((18, 3))
    factors[0] = [4.5, -0.8, 0.4]
    for t in range(1, 18):
        factors[t] = [4.4, -0.3, 0.2] + np.array([0.85, 0.80, 0.70]) * (factors[t - 1] - np.array([4.4, -0.3, 0.2])) + rng.normal(0, 0.08, 3)
    Y = factors @ L.T + rng.normal(0, 0.02, (18, len(tau)))

    res = qm.fit_diebold_li_curve(tau, Y, forecast_horizons_months=(1, 3, 6, 12))
    assert res["rmse_bps"] < 12.0
    assert set(res["forecasts_pct"].keys()) == {"1m", "3m", "6m", "12m"}
    assert len(res["carry_rolldown"]) == len(tau)


def test_dcc_garch_and_mean_cvar_optimizer():
    rng = np.random.default_rng(21)
    T = 180
    # 3 assets: Equity (volatile), Bonds (low vol, negative corr), Gold (medium vol)
    cov = np.array([
        [0.012 ** 2, -0.00003, 0.00002],
        [-0.00003, 0.004 ** 2, 0.00001],
        [0.00002, 0.00001, 0.008 ** 2],
    ])
    R = rng.multivariate_normal([0.0004, 0.00015, 0.00025], cov, size=T)

    dcc = qm.fit_dcc_garch(R, names=["SPY", "TLT", "GLD"])
    assert dcc["model"] == "DCC-GARCH(1,1)"
    corr = np.array(dcc["dynamic_correlation_matrix"])
    assert corr.shape == (3, 3)
    assert np.allclose(np.diag(corr), 1.0, atol=1e-4)
    assert np.allclose(corr, corr.T, atol=1e-4)

    cvar = qm.optimize_mean_cvar(R, alpha=0.95, max_weight=0.70, names=["SPY", "TLT", "GLD"])
    assert cvar["success"] is True
    assert abs(sum(cvar["weights"].values()) - 1.0) < 1e-3
    # Tail-risk optimizer should achieve CVaR <= Equal-Weight CVaR
    assert cvar["cvar_daily_pct"] <= cvar["equal_weight_cvar_daily_pct"] + 1e-4


def test_minnesota_bvar_and_kalman_dfm_ragged_edge():
    rng = np.random.default_rng(33)
    T = 60
    Y = np.zeros((T, 3))
    for t in range(1, T):
        Y[t] = 0.7 * Y[t - 1] + np.array([0.0, 0.2 * Y[t - 1, 0], -0.15 * Y[t - 1, 1]]) + rng.normal(0, 0.3, 3)

    bvar = qm.fit_minnesota_bvar(Y, ["GDP", "CPI", "FFR"], lags=2, horizon=6)
    assert bvar["model"] == "Minnesota-BVAR(2)"
    for v in ["GDP", "CPI", "FFR"]:
        assert len(bvar["forecasts"][v]["mean"]) == 6
        assert all(p10 <= p90 for p10, p90 in zip(bvar["forecasts"][v]["p10"], bvar["forecasts"][v]["p90"]))
        assert abs(sum(bvar["fevd_spillover_pct"][v].values()) - 100.0) < 0.6

    # Ragged-edge panel with NaNs at the end (no bfill!)
    f_true = np.cumsum(rng.normal(0, 0.4, T))
    panel = np.column_stack([
        1.2 * f_true + rng.normal(0, 0.2, T),
        0.9 * f_true + rng.normal(0, 0.2, T),
        0.7 * f_true + rng.normal(0, 0.3, T),
    ])
    panel[-1, 0] = np.nan
    panel[-2:, 2] = np.nan
    dfm = qm.fit_kalman_dfm(panel, var_names=["INDPRO", "PAYEMS", "RETAIL"], n_factors=1)
    assert dfm["missing_cells_handled"] == 3
    assert dfm["loadings"]["INDPRO"][0] > 0.0  # deterministic pro-cyclical sign anchor


def test_growth_at_risk_discounted_hedge_and_meta_labeling():
    rng = np.random.default_rng(55)
    n = 120
    fci = rng.normal(0, 1.0, n)
    g_cur = rng.normal(2.2, 0.8, n)
    # Asymmetric downside tail when FCI tightens (> 0)
    downside = -1.6 * np.maximum(fci, 0.0) * rng.exponential(1.0, n)
    g_fut = 2.0 + 0.4 * g_cur - 0.5 * fci + downside + rng.normal(0, 0.5, n)

    gar = qm.fit_growth_at_risk(fci, g_cur, g_fut, current_fci=1.5, current_growth=1.2)
    q = gar["conditional_quantiles_pct"]
    assert q["q05"] <= q["q10"] <= q["q25"] <= q["q50"] <= q["q75"] <= q["q90"]
    assert gar["growth_at_risk_5pct"] < gar["median_growth_pct"]

    # Online Discounted Hedge adapts weight to superior expert & enforces diversity floor
    ens = qm.DiscountedHedgeEnsemble(["M1", "M2", "M3"], eta=1.5, discount=0.95)
    for _ in range(2):
        ens.update([0.05, 0.25, 0.40])
    w_early = ens.weight_map()
    assert w_early["M1"] > w_early["M2"] > w_early["M3"]
    for _ in range(15):
        ens.update([0.05, 0.25, 0.40])
    w = ens.weight_map()
    assert w["M1"] > 0.90 and w["M2"] >= 0.015 and w["M3"] >= 0.015
    assert abs(sum(w.values()) - 1.0) < 1e-3

    # Triple-Barrier + Meta-Labeling
    px = 100.0 * np.exp(np.cumsum(rng.normal(0.0005, 0.012, 160)))
    sig = np.where(np.arange(160) % 2 == 0, 1.0, -1.0)
    tb = qm.triple_barrier_labels(px, sig, pt_mult=1.5, sl_mult=1.2, max_horizon=10)
    assert tb["events"] > 50
    feats = rng.normal(0, 1, (tb["events"], 3))
    labels = [r["meta_label"] for r in tb["records"]]
    mf = qm.fit_meta_labeling_filter(feats, labels, [0.2, -0.1, 0.5], primary_side=1)
    assert 0.0 <= mf["success_probability"] <= 1.0
    assert 0.0 <= mf["bet_size_multiplier"] <= 1.0


def test_audit_bug_fixes_in_existing_models():
    # 1. RecessionModel L-BFGS-B calibration converges cleanly across mismatched scales (pp vs bps)
    from src.models.recession_risk.recession_model import RecessionModel
    rng = np.random.default_rng(99)
    n = 180
    yc = pd.Series(rng.normal(1.0, 1.2, n))
    hy = pd.Series(rng.normal(450.0, 150.0, n))
    logits = -1.5 - 1.2 * yc + 0.005 * (hy - 400.0)
    actual = pd.Series((rng.uniform(0, 1, n) < 1.0 / (1.0 + np.exp(-logits))).astype(int))
    rm = RecessionModel()
    b0, b_yc, b_hy = rm.calibrate(yc, hy, actual)
    assert np.isfinite(b0) and b_yc < 0.0 and b_hy > 0.0

    # 2. CreditStressModel retains genuine 0.0 calm components instead of dropping them
    from src.models.recession_risk.credit_stress_model import CreditStressModel
    csm = CreditStressModel()
    hist = pd.Series([280.0] * 12)
    res_cs = csm.compute_stress(current_spread=280.0, spread_history=hist, hy_spread=280.0, ig_spread=90.0)
    assert res_cs.confidence > 0.5
    assert res_cs.stress_score < 0.35

    # 3. FinancialConditionsModel retains genuine 0.0 neutral components
    from src.models.macro_regime.financial_conditions_model import FinancialConditionsModel
    fcm = FinancialConditionsModel()
    res_fci = fcm.compute_impulse(nominal_yield=1.5, credit_spread=350.0, equity_momentum_3m=0.0, dollar_index=100.0, vix=15.0)
    assert res_fci.confidence >= 0.8

    # 4. Soft regime-probability Ledoit-Wolf covariance & general relative Black-Litterman views
    R = rng.normal(0, 0.01, (120, 4))
    regimes = ["goldilocks"] * 60 + ["stagflation"] * 60
    cov_soft = optimizer.regime_conditioned_cov(
        R, regimes, "goldilocks", regime_probs={"goldilocks": 0.7, "stagflation": 0.3}
    )
    assert cov_soft.shape == (4, 4)
    assert np.all(np.linalg.eigvalsh(cov_soft) > 0)

    # Relative view: Asset 0 outperforms Asset 1 by +4%
    P = np.array([[1.0, -1.0, 0.0, 0.0]])
    mu_bl = optimizer.black_litterman_returns(cov_soft, np.full(4, 0.25), np.array([0.04]), np.array([0.75]), P=P)
    assert mu_bl[0] > mu_bl[1]


def test_quant_models_api_endpoints():
    from api.core import accounts

    accounts.migrate()
    accounts.set_password("pm", "Quant-Models-Test-2026!x")
    tok = accounts.issue_token(accounts.get_user("pm"))
    headers = {"Authorization": f"Bearer {tok}"}

    client = TestClient(app)
    cat = client.get("/api/v1/models/catalog")
    assert cat.status_code == 200
    assert len(cat.json()["models"]) >= 10

    rets = _synth_garch_returns(120, seed=42).tolist()
    # Unauthenticated POST must remain protected (401)
    assert client.post("/api/v1/models/har-rv", json={"returns": rets, "horizon": 5}).status_code == 401

    r_har = client.post("/api/v1/models/har-rv", json={"returns": rets, "horizon": 5}, headers=headers)
    assert r_har.status_code == 200
    assert r_har.json()["forecast_vol_pct"] > 0

    r_dl = client.post(
        "/api/v1/models/diebold-li",
        json={
            "maturities_yr": [0.25, 1.0, 2.0, 5.0, 10.0, 30.0],
            "yield_history_pct": [[4.5, 4.3, 4.1, 4.0, 4.2, 4.5]],
        },
        headers=headers,
    )
    assert r_dl.status_code == 200
    assert "12m" in r_dl.json()["forecasts_pct"]

    r_hedge = client.post(
        "/api/v1/models/hedge-ensemble",
        json={
            "model_names": ["DLinear", "PatchTST", "MacroTFT"],
            "loss_history": [[0.08, 0.12, 0.18], [0.07, 0.11, 0.20]],
            "latest_predictions": [0.65, 0.55, 0.45],
        },
        headers=headers,
    )
    assert r_hedge.status_code == 200
    body = r_hedge.json()
    assert body["weights"]["DLinear"] > body["weights"]["MacroTFT"]
    assert 0.45 <= body["blended_prediction"] <= 0.65
