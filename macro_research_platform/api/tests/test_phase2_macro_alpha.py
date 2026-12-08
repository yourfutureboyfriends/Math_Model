"""Phase 2 tests: institutional data feed registry, unadjusted futures guard & FX conversion,
core macro quant alpha sleeves (CTA, FX carry/value, rates curve carry, commodity roll carry),
joint regime probabilities, long/short macro optimizer, PIT backtest scoring, and promotion bridge."""
from __future__ import annotations

import json
import numpy as np
import pandas as pd
import pytest


def test_institutional_feeds_fail_closed_and_register():
    from api.providers import institutional_feeds as feeds

    feeds.unregister_provider("futures_curve")
    st = feeds.status()
    assert st["domains"]["futures_curve"]["status"] == "unconfigured"
    res = feeds.fetch_or_unavailable("futures_curve", "term_structure", "CL", "2026-12-01")
    assert res["available"] is False and res["status"] == "unconfigured"
    with pytest.raises(feeds.FeedUnavailableError):
        feeds.get_provider("futures_curve", required=True)

    class _DummyProvider:
        name = "test_databento"
        def term_structure(self, root: str, as_of: str):
            return {"root": root, "as_of": as_of, "contracts": []}

    feeds.register_provider("futures_curve", _DummyProvider())
    try:
        res2 = feeds.fetch_or_unavailable("futures_curve", "term_structure", "CL", "2026-12-01")
        assert res2["available"] is True and res2["provider"] == "test_databento"
    finally:
        feeds.unregister_provider("futures_curve")


def test_unadjusted_futures_blocked_from_promotion_and_handoff():
    from api.quant import futures, oms_handoff
    from api.providers import institutional_feeds as feeds

    feeds.unregister_provider("futures_curve")
    assert futures.is_roll_adjusted("ES=F") is True
    assert futures.is_roll_adjusted("CL=F") is False
    ok, why = futures.promotion_eligible("CL=F")
    assert ok is False and "research_unadjusted_only" in why

    # Even if an adapter were patched to allow futures, handoff refuses unadjusted CL=F
    plan = oms_handoff.plan(
        deployment={"id": 1, "active": 1, "capital": 100_000.0},
        decision={"id": 10, "inputs_asof": "2026-12-01", "weights": {"CL=F": 0.2}},
        account_nav=100_000.0,
        prices={"CL=F": 70.0},
        positions={},
        mode="local_simulation",
        identify=lambda s: {"symbol": s, "asset_class": "future", "expiry": "2027-03-20"},
        support=lambda rec, mode: None,
    )
    assert plan["available"] is False
    assert any("research_unadjusted_only" in r for r in plan["reasons"])


def test_core_macro_quant_alpha_sleeves():
    from api.calculations.macro_alpha import (
        commodity_roll_carry_weights, futures_tsmom_weights, fx_carry_value_weights, rates_curve_carry_weights,
    )

    # 1. Futures CTA TSMOM
    rng = np.random.default_rng(11)
    idx = pd.date_range("2025-01-01", periods=300, freq="B")
    # Uptrend in ES, downtrend in ZN, uptrend in GC, downtrend in CL
    drifts = {"ES": 0.0009, "ZN": -0.0007, "GC": 0.0008, "CL": -0.0009}
    px = pd.DataFrame({k: 100.0 * np.exp(np.cumsum(rng.normal(d, 0.008, len(idx)))) for k, d in drifts.items()}, index=idx)
    cta = futures_tsmom_weights(px, vol_target=0.12, max_gross=2.0)
    assert cta["available"] is True
    assert cta["weights"]["ES"] > 0 and cta["weights"]["CL"] < 0
    assert cta["gross_exposure"] <= 2.001

    # 2. FX Carry & PPP/REER Value (USD-neutral)
    fx = fx_carry_value_weights(
        short_rates={"USD": 0.045, "MXN": 0.095, "BRL": 0.105, "JPY": 0.005, "CHF": 0.010, "EUR": 0.025},
        vols={"MXN": 0.12, "BRL": 0.15, "JPY": 0.10, "CHF": 0.08, "EUR": 0.08},
        reer_zscores={"MXN": -0.8, "BRL": -1.0, "JPY": -1.2, "CHF": 1.5, "EUR": 0.2},
    )
    assert fx["available"] is True
    assert fx["weights"]["BRL"] > 0 and fx["weights"]["CHF"] < 0
    assert abs(fx["net_usd_exposure"]) < 0.05

    # 3. Sovereign Rates Curve Carry & DV01-Neutral 2s10s
    rates = rates_curve_carry_weights(
        curves={
            "US": {"cash": 0.045, "2y": 0.042, "5y": 0.043, "10y": 0.048, "dur_2y": 1.9, "dur_10y": 8.2},
            "DE": {"cash": 0.025, "2y": 0.022, "5y": 0.024, "10y": 0.029, "dur_2y": 1.9, "dur_10y": 8.5},
            "JP": {"cash": 0.005, "2y": 0.006, "5y": 0.009, "10y": 0.014, "dur_2y": 1.95, "dur_10y": 9.1},
        },
        dv01_budget=10_000.0,
    )
    assert rates["available"] is True
    assert abs(rates["net_curve_dv01"]) < 1e-4  # exact DV01-neutral curve legs
    assert sum(abs(v) for v in rates["duration_dv01_by_country"].values()) == pytest.approx(10_000.0, rel=1e-2)

    # 4. Commodity Term-Structure Roll Carry
    comm = commodity_roll_carry_weights(
        term_structures={
            "CL": {"front_price": 76.0, "deferred_price": 72.0, "dte_diff_days": 90},  # backwardated
            "HG": {"front_price": 4.20, "deferred_price": 4.10, "dte_diff_days": 90},  # backwardated
            "NG": {"front_price": 2.40, "deferred_price": 3.10, "dte_diff_days": 90},  # deep contango
            "ZC": {"front_price": 4.10, "deferred_price": 4.40, "dte_diff_days": 90},  # contango
        },
        vols={"CL": 0.30, "HG": 0.22, "NG": 0.45, "ZC": 0.25},
    )
    assert comm["available"] is True
    assert comm["weights"]["CL"] > 0 and comm["weights"]["NG"] < 0


def test_joint_quadrant_probabilities_and_long_short_macro_optimizer():
    from api.model.core import joint_quadrant_probabilities, optimize_macro
    rng = np.random.default_rng(9)
    idx = pd.date_range("2010-01-01", periods=150, freq="MS")
    g = pd.Series(np.cumsum(rng.normal(0, 0.4, len(idx))), index=idx)
    i = pd.Series(np.cumsum(rng.normal(0, 0.4, len(idx))), index=idx)
    res = joint_quadrant_probabilities(g, i, k=3, horizon=1)
    assert res is not None and res["method"] == "joint_multinomial_logit"
    assert sum(res["probabilities"].values()) == pytest.approx(1.0, abs=1e-6)

    cov = np.eye(3) * 0.002
    w = optimize_macro(np.array([0.02, -0.02, 0.01]), cov, delta=2.5, max_w=0.6, vol_target_monthly=0.05,
                       allow_short=True, max_gross=1.5)
    assert w[0] > 0 and w[1] < 0
    assert float(np.abs(w).sum()) <= 1.501


def test_strategy_monthly_financing_and_borrow_accrual():
    from api.calculations.strategies import run_monthly
    T = 320
    dates = [d.strftime("%Y-%m-%d") for d in pd.date_range("2024-01-01", periods=T, freq="B")]
    px = np.ones((T, 2)) * 100.0
    zero_fin = run_monthly(px, dates, lambda t: np.array([0.5, -0.5]), cost_bps=0.0, start=260)
    with_fin = run_monthly(px, dates, lambda t: np.array([0.5, -0.5]), cost_bps=0.0, start=260,
                           cash_rate_annual=0.04, borrow_bps=150.0)
    # 100% cash earns +4% while 50% short pays 1.5% -> net positive carry vs 0% flat
    assert with_fin["equity"][-1] > zero_fin["equity"][-1]


def test_promotion_bridge_fail_closed_and_sha_check(tmp_path):
    from api.quant import promotion_bridge as pb

    assert pb.load_promoted_options_config(tmp_path / "missing.json")["eligible"] is False
    cfg = {"strategy": "bull_put", "delta": 0.20}
    manifest = {
        "status": "approved", "version": "1.0.0", "approved_by": "risk_officer",
        "config": cfg, "config_sha256": pb._canonical_sha256(cfg),
    }
    p = tmp_path / "production.json"
    p.write_text(json.dumps(manifest))
    loaded = pb.load_promoted_options_config(p)
    assert loaded["eligible"] is True and loaded["config"]["delta"] == 0.20

    # Tampered config fails closed
    manifest["config"]["delta"] = 0.50
    p.write_text(json.dumps(manifest))
    assert pb.load_promoted_options_config(p)["eligible"] is False

    # ML promotion gate check
    ml_path = tmp_path / "serving.json"
    ml_path.write_text(json.dumps({"promotion_gate": {"passed": False, "reason": "insufficient OOS"}, "signals": {"SPY": 0.1}}))
    ml_bad = pb.load_promoted_ml_signals(ml_path)
    assert ml_bad["eligible"] is False
    assert pb.blend_promoted_views({"SPY": 0.05}, ml_bad)["ml_applied"] is False

    ml_path.write_text(json.dumps({"promotion_gate": {"passed": True}, "model_id": "tft-v2", "signals": {"SPY": 0.15}}))
    ml_ok = pb.load_promoted_ml_signals(ml_path)
    assert ml_ok["eligible"] is True
    blended = pb.blend_promoted_views({"SPY": 0.05}, ml_ok, ml_weight=0.20)
    assert blended["ml_applied"] is True and blended["views"]["SPY"] == pytest.approx(0.07)
