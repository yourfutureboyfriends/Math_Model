"""Non-PyTorch / Tabular ML tests for Stages 1–4 upgrades:
- Causal `fill_single_gaps(causal=True)` vs legacy interpolation
- Institutional macro ML feature bridge + terminal_inputs wiring + optimizer promotion overlay
- AdaptiveConformalInference (ACI), EnbPI, BetaCalibrator
- CombinatorialPurgedCV (CPCV), Deflated Sharpe Ratio (DSR), PBO, TwoStagePromotionGate
- QuantileLightGBM, ElasticNetMacroClassifier, optional CatBoost/TabPFN probes
- Walk-forward MacroRegimeHMM, indexed research_ledger helpers, sector-neutral valuation shadow
"""
from __future__ import annotations

import json
import numpy as np
import pandas as pd
import pytest


def test_causal_fill_single_gaps_has_zero_future_lookahead():
    from api.ml import features as F

    idx = pd.date_range("2025-01-01", periods=6, freq="MS")
    s1 = pd.Series([1.0, 2.0, np.nan, 4.0, 5.0, 6.0], index=idx)
    s2 = pd.Series([1.0, 2.0, np.nan, 999.0, 5.0, 6.0], index=idx)

    # Causal fill uses ONLY t-1 (2.0), invariant to t+1 (4.0 vs 999.0)
    c1 = F.fill_single_gaps(s1, causal=True)
    c2 = F.fill_single_gaps(s2, causal=True)
    assert c1.iloc[2] == 2.0 and c2.iloc[2] == 2.0


def test_institutional_features_bridge_promotion_bridge_and_optimizer_overlay(tmp_path):
    from api.ml import institutional_features as inst_f
    from api.ml import terminal_inputs as ti
    from api.quant import promotion_bridge
    from api.calculations import optimizer

    extracted = inst_f.extract_features_from_payloads(
        ofr={"available": True, "stress_regime": "WATCH", "spreads_bps": {"sofr_minus_effr": 16.0, "gcf_minus_triparty": 12.0, "sofr_minus_tgcr": 4.0},
             "series": {"dealer_ust_fails_bn": {"value": 140.0}}},
        vol={"available": True, "term_structure": {"vix_1m": 18.0, "vix_to_vix3m_ratio": 0.94, "vix3m_minus_vix": 1.1},
             "tail_and_vol_of_vol": {"skew": 146.0, "vvix": 95.0},
             "quotes": {"VIX": {"close": 18.0}, "OVX": {"close": 36.0}, "GVZ": {"close": 16.2}}},
        dtcc_rates={"available": True, "par_curve_decimal": {2.0: 0.041, 10.0: 0.044}},
        dtcc_credits={"available": True, "benchmarks": [
            {"underlier": "CDX.NA.IG.43", "median_spread_bps": 55.0},
            {"underlier": "CDX.NA.HY.43", "median_spread_bps": 330.0},
        ]},
        sovereigns={"available": True, "sovereigns": [
            {"currency": "USD", "yield_10y_pct": 4.35},
            {"currency": "EUR", "yield_10y_pct": 2.40},
            {"currency": "JPY", "yield_10y_pct": 1.10},
        ]},
    )
    assert extracted["available"] is True
    assert set(extracted["domains_ok"]) == {"funding_repo", "vol_surface", "otc_rates_credit", "global_sovereigns"}
    assert extracted["features"]["dtcc_cdx_hy_ig_ratio"] == pytest.approx(6.0)
    assert extracted["features"]["cboe_ovx_vix_ratio"] == pytest.approx(2.0)

    # Verify terminal_inputs loads institutional_macro_features.json on next-month causal schedule
    (tmp_path / "institutional_macro_features.json").write_text(json.dumps({"2026-10-15": extracted["features"]}))
    loaded = ti.load(directory=tmp_path, today=pd.Timestamp("2026-12-08").date())
    assert loaded["ofr_sofr_effr_bps"]["2026-11"] == pytest.approx(16.0)
    assert loaded["dtcc_cdx_ig_bps"]["2026-11"] == pytest.approx(55.0)

    # Verify promotion_bridge translates MacroTFT calibrated multi-horizon probabilities -> asset signals
    serving = tmp_path / "serving.json"
    serving.write_text(json.dumps({
        "model_id": "macro-tft-v3",
        "origin": "2026-12-01",
        "promoted": True,
        "horizons": [1, 3, 6, 12],
        "tasks": ["recession_12m", "spx_drawdown_6m", "hy_oas_wide", "inflation_up_3m", "yield_up_6m", "credit_stress"],
        "calibration_ready": [[True] * 6 for _ in range(4)],
        "probabilities": [
            [0.2, 0.2, 0.2, 0.2, 0.5, 0.2],
            [0.2, 0.3, 0.3, 0.25, 0.5, 0.3],
            [0.3, 0.75, 0.80, 0.3, 0.5, 0.7],
            [0.70, 0.65, 0.70, 0.3, 0.5, 0.6],
        ],
    }))
    ml_sig = promotion_bridge.load_promoted_ml_signals(serving)
    assert ml_sig["eligible"] is True
    assert ml_sig["signals"]["SPY"] < 0  # high drawdown + recession risk -> bearish SPY tilt
    assert ml_sig["signals"]["TLT"] > 0  # high recession, low inflation -> bullish duration tilt

    # Verify optimizer overlay blends promoted ML views and respects conformal uncertainty damping
    blend = optimizer.apply_promoted_ml_views(
        ["SPY", "TLT", "HYG"], [0.06, 0.03, 0.05], ml_weight=0.30,
        serving_path=str(serving), uncertainty_widths={"SPY": 0.5, "TLT": 0.5},
    )
    assert blend["ml_applied"] is True
    assert blend["effective_ml_weight"] == pytest.approx(0.20, abs=1e-3)
    assert blend["ordered_views"][0] < 0.06


def test_aci_enbpi_beta_calibrator_cpcv_dsr_pbo_and_two_stage_gate():
    from api.ml.institutional.uncertainty import AdaptiveConformalInference, BetaCalibrator, EnbPI
    from api.ml.institutional.validation import (
        CombinatorialPurgedCV,
        deflated_sharpe_ratio,
        probability_of_backtest_overfitting,
    )
    from api.ml.institutional.registry import TwoStagePromotionGate

    # 1. ACI tracks coverage across a sudden 3x volatility regime shift
    rng = np.random.default_rng(42)
    aci = AdaptiveConformalInference(alpha=0.10, gamma=0.05, window=60)
    for t in range(120):
        sigma = 1.0 if t < 60 else 3.0
        y = float(rng.normal(0.0, sigma))
        aci.update(y, 0.0, sigma=sigma)
    iv = aci.predict_interval(0.0, sigma=3.0)
    assert iv["empirical_coverage"] is not None and 0.78 <= iv["empirical_coverage"] <= 0.99
    assert 0.0 < iv["sizing_multiplier"] < 1.0

    # 2. EnbPI LOO residuals
    y_true = rng.normal(0.0, 1.0, size=50)
    in_bag = rng.random((12, 50)) < 0.63
    preds = y_true[None, :] + rng.normal(0.0, 0.25, size=(12, 50))
    enbpi = EnbPI(alpha=0.10).fit_loo_residuals(y_true, preds, in_bag)
    p_iv = enbpi.predict(np.array([0.5, 0.6, 0.4]))
    assert p_iv["lower"] < p_iv["point"] < p_iv["upper"]

    # 3. BetaCalibrator improves Brier on skewed miscalibrated probabilities
    z = rng.normal(0.0, 1.5, size=300)
    true_p = 1.0 / (1.0 + np.exp(-z))
    y_bin = (rng.random(300) < true_p).astype(float)
    skewed_p = np.clip(true_p ** 2.5, 1e-4, 1 - 1e-4)
    cal = BetaCalibrator().fit(skewed_p, y_bin)
    cal_p = cal.predict(skewed_p)
    assert float(np.mean((cal_p - y_bin) ** 2)) < float(np.mean((skewed_p - y_bin) ** 2))

    # 4. CPCV produces C(6, 2) = 15 purged non-overlapping splits
    starts = pd.date_range("2015-01-01", periods=120, freq="MS", tz="UTC")
    ends = starts + pd.Timedelta(days=60)
    splits = list(CombinatorialPurgedCV(n_groups=6, k_test=2, embargo="30D").split(starts, ends))
    assert len(splits) == 15
    for tr, te, _ in splits:
        assert len(set(tr) & set(te)) == 0

    # 5. DSR and PBO distinguish real skill from random noise
    strong_ret = rng.normal(0.0025, 0.008, size=500)
    noise_ret = rng.normal(0.0, 0.01, size=500)
    dsr_good = deflated_sharpe_ratio(strong_ret, n_trials=5)
    dsr_bad = deflated_sharpe_ratio(noise_ret, n_trials=50)
    assert dsr_good["dsr"] > 0.90 and dsr_bad["dsr"] < 0.50

    # Performance matrix: column 0 has true skill, columns 1..7 are pure noise -> low PBO
    mat = np.column_stack([strong_ret, rng.normal(0.0, 0.01, size=(500, 7))])
    pbo_res = probability_of_backtest_overfitting(mat, n_subsets=8)
    assert pbo_res["pbo"] < 0.20 and pbo_res["overfit_risk"] == "LOW"

    # 6. TwoStagePromotionGate Stage A + Stage B
    gate = TwoStagePromotionGate(min_dsr=0.85, max_pbo=0.30, min_relative_brier_gain=0.02, min_live_months=6)
    sa = gate.evaluate_stage_a(returns=strong_ret, n_trials=5, perf_matrix=mat, relative_brier_gain=0.04, pit_verified=True)
    assert sa["passed"] is True
    sb_pass = gate.evaluate_stage_b(stage_a_passed=True, live_months=8, ece=0.03, nominal_coverage=0.90, empirical_coverage=0.88)
    sb_fail = gate.evaluate_stage_b(stage_a_passed=True, live_months=8, ece=0.03, nominal_coverage=0.90, empirical_coverage=0.88, drift_alarm_active=True)
    assert sb_pass["passed"] is True and sb_fail["passed"] is False


def test_tabular_challengers_walk_forward_hmm_ledger_and_sector_neutral_valuation(tmp_path, monkeypatch):
    from api.ml import challengers, research_ledger, valuation_shadow
    from api.models_ml.regime_hmm import MacroRegimeHMM

    # 1. QuantileLightGBM & ElasticNetMacroClassifier
    avail = challengers.available_challengers()
    assert avail["quantile_lightgbm"]["available"] is True
    assert avail["elasticnet_beta"]["available"] is True

    rng = np.random.default_rng(123)
    X = rng.normal(0, 1, size=(160, 6))
    y_reg = 1.5 * X[:, 0] - 0.8 * X[:, 1] + rng.normal(0, 0.5, size=160)
    qlgb = challengers.QuantileLightGBM(n_estimators=40).fit(X[:120], y_reg[:120])
    q_pred = qlgb.predict(X[120:])
    assert q_pred.shape == (40, 5)
    assert (q_pred[:, 1:] >= q_pred[:, :-1] - 1e-9).all()

    y_cls = (X[:, 0] - 0.5 * X[:, 1] + rng.normal(0, 0.4, size=160) > 0).astype(int)
    en = challengers.ElasticNetMacroClassifier().fit(X[:100], y_cls[:100], X_cal=X[100:130], y_cal=y_cls[100:130])
    ep = en.predict_proba(X[130:])
    assert ep.shape == (30, 2) and np.allclose(ep.sum(axis=1), 1.0)

    # 2. Walk-forward MacroRegimeHMM (strictly out-of-sample expanding fit)
    n_wf = 80
    dates = pd.date_range("2018-01-01", periods=n_wf, freq="MS")
    df = pd.DataFrame({
        "date": dates,
        "growth_z": np.sin(np.linspace(0, 6, n_wf)) + rng.normal(0, 0.2, n_wf),
        "inflation_z": np.cos(np.linspace(0, 5, n_wf)) + rng.normal(0, 0.2, n_wf),
        "credit_z": np.sin(np.linspace(0, 6, n_wf)) + rng.normal(0, 0.2, n_wf),
    })
    hmm = MacroRegimeHMM()
    wf_rows = hmm.get_walk_forward_sequence(df, min_train=50, refit_every=15)
    assert len(wf_rows) == 30 and all(r["out_of_sample"] is True for r in wf_rows)

    # 3. Indexed research_ledger fast count & latest_event
    monkeypatch.setattr(research_ledger, "ROOT", tmp_path / "ledger_test")
    research_ledger.append("trial", "t1", {"score": 0.1})
    research_ledger.append("trial", "t2", {"score": 0.2})
    assert research_ledger.count_events("trial") == 2
    assert research_ledger.latest_event("trial")["identity"] == "t2"
    assert research_ledger.latest_event("trial", identity="t1")["score"] == 0.1

    # 4. Expanded 24-ticker valuation shadow universe + sector-neutral z-scores
    assert len(valuation_shadow.universe()) >= 20
    sn = valuation_shadow.sector_neutral_signals([
        {"symbol": "MSFT", "sector": "Tech", "signal": 10.0},
        {"symbol": "AAPL", "sector": "Tech", "signal": 20.0},
        {"symbol": "JPM", "sector": "Fin", "signal": -5.0},
        {"symbol": "BAC", "sector": "Fin", "signal": 5.0},
    ])
    by_s = {r["symbol"]: r["neutral_z"] for r in sn}
    assert by_s["MSFT"] == pytest.approx(-by_s["AAPL"])
    assert by_s["JPM"] == pytest.approx(-by_s["BAC"])


def test_ml_institutional_and_macro_pulse_http_endpoints():
    from fastapi.testclient import TestClient
    from api.core import accounts
    from api.main import app

    c = TestClient(app)
    accounts.migrate()
    accounts.set_password("pm", "MlMacro-Test-Pass-2026!x")
    tok = accounts.issue_token(accounts.get_user("pm"))
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. ML institutional capabilities endpoint (must NOT import torch!)
    import sys
    had_torch = "torch" in sys.modules
    r_caps = c.get("/api/v1/ml/institutional/capabilities", headers=headers)
    assert r_caps.status_code == 200
    caps = r_caps.json()
    assert 3 in caps["neural_architecture"]["macro_tft_versions"]
    assert caps["tabular_challengers"]["quantile_lightgbm"]["available"] is True
    assert caps["institutional_feature_domains"]["domain_count"] == 5
    if not had_torch:
        assert "torch" not in sys.modules

    # 2. Interactive 2-stage gate simulator endpoint
    r_gate = c.post(
        "/api/v1/ml/institutional/evaluate-gate",
        json={
            "annual_sharpe": 1.8, "observations": 500, "n_trials": 4,
            "relative_brier_gain": 0.04, "pit_verified": True,
            "live_months": 8, "ece": 0.03, "nominal_coverage": 0.90,
            "empirical_coverage": 0.89, "drift_alarm_active": False,
        },
        headers=headers,
    )
    assert r_gate.status_code == 200
    g = r_gate.json()
    assert g["stage_a"]["passed"] is True and g["stage_b"]["passed"] is True

    # 3. Interactive ACI calibration endpoint
    rng = np.random.default_rng(7)
    y_t = rng.normal(0.0, 1.0, size=40).tolist()
    y_h = [0.0] * 40
    r_aci = c.post("/api/v1/ml/institutional/aci-calibrate", json={"y_true": y_t, "y_hat": y_h}, headers=headers)
    assert r_aci.status_code == 200 and r_aci.json()["observations"] == 40

    # 4. Macro institutional pulse endpoint (graceful in offline mode)
    r_pulse = c.get("/api/v1/macro/institutional-pulse?base_currency=USD", headers=headers)
    assert r_pulse.status_code == 200
    p = r_pulse.json()
    assert p["base_currency"] == "USD"
    assert set(p.keys()) >= {"funding_stress", "vol_surface", "global_sovereigns", "institutional_feeds", "promoted_ml"}
