"""Phase 1 tests: multi-asset instrument master, leveraged long/short optimizer, macro & derivatives risk,
nonlinear full-revaluation VaR, FX factor risk, margin/collateral, and intraday risk monitor."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def test_multi_asset_instrument_master_and_margin():
    from api.oms.instruments import build_contract, execution_support, instrument_notional, margin_requirement

    fut = build_contract("ZN", "future", expiry="2027-03-19", multiplier=1000.0, tick_size=0.015625,
                         initial_margin=2200.0, maintenance_margin=2000.0, exchange="CBOT")
    assert fut["asset_class"] == "future"
    assert fut["multiplier"] == 1000.0
    assert execution_support(fut, "broker_paper") is not None  # fail-closed: Alpaca equities only
    assert instrument_notional(fut, 2, 110.5) == pytest.approx(221_000.0)
    assert margin_requirement(fut, 2, 110.5) == {"initial_margin": 4400.0, "maintenance_margin": 4000.0}

    fwd = build_contract("EURUSD", "fx_forward", base_currency="EUR", quote_currency="USD",
                         settlement_date="2027-03-15", forward_points=0.0045)
    assert fwd["deliverable"] is True
    ndf = build_contract("USDBRL", "ndf", base_currency="USD", quote_currency="BRL",
                         settlement_date="2027-03-15", forward_points=0.05)
    assert ndf["deliverable"] is False

    opt = build_contract("SPY_270319C500", "option", underlying="SPY", strike=500.0,
                         expiry="2027-03-19", right="C", implied_vol=0.20, underlying_price=500.0)
    assert opt["multiplier"] == 100.0
    # Long options paid in full have 0 additional initial margin; short options carry margin
    assert margin_requirement(opt, 5, 10.0)["initial_margin"] == 0.0
    assert margin_requirement(opt, -5, 10.0)["initial_margin"] > 0.0

    with pytest.raises(ValueError):
        build_contract("ZN", "future")  # missing expiry
    with pytest.raises(ValueError):
        build_contract("EURUSD", "fx_forward")  # missing settlement_date


def test_positions_persist_multi_asset_metadata(tmp_path, monkeypatch):
    from api import portfolio_store
    monkeypatch.setattr(portfolio_store, "_db_path", lambda: str(tmp_path / "fund.db"))
    pos = portfolio_store.add_position({
        "symbol": "ZN_H27", "asset_class": "future", "quantity": 5, "avg_cost": 110.25,
        "multiplier": 1000.0, "instrument_meta": {"expiry": "2027-03-19", "duration": 6.8, "initial_margin": 2200.0},
    })
    assert pos["multiplier"] == 1000.0
    assert pos["instrument_meta"]["duration"] == 6.8
    loaded = portfolio_store.get_position(pos["id"])
    assert loaded["instrument_meta"]["expiry"] == "2027-03-19"


def test_long_short_tc_aware_optimizer_and_dynamic_cov():
    from api.calculations.optimizer import ewma_cov, optimize_long_short, regime_conditioned_cov
    from api.calculations.rebalance import multi_asset_target_portfolio

    rng = np.random.default_rng(7)
    R = rng.normal(0.0002, 0.01, size=(252, 4))
    cov_e = ewma_cov(R, halflife=42)
    assert cov_e.shape == (4, 4)
    assert np.allclose(cov_e, cov_e.T)

    regimes = ["goldilocks"] * 126 + ["stagflation"] * 126
    cov_r = regime_conditioned_cov(R, regimes, "stagflation", shrinkage=0.25)
    assert cov_r.shape == (4, 4)

    mu = np.array([0.12, -0.10, 0.08, -0.06])
    res_free = optimize_long_short(
        mu, cov_e, prev_weights=np.zeros(4), min_w=-0.6, max_w=0.6, max_gross=1.8,
        min_net=-0.3, max_net=0.3, margin_rates=[0.25, 0.08, 0.05, 0.05], max_margin_to_equity=0.25,
        tc_bps=2.0, impact_bps=5.0,
    )
    w_free = res_free["weights"]
    assert w_free[0] > 0 and w_free[1] < 0
    assert res_free["gross_exposure"] <= 1.801
    assert -0.301 <= res_free["net_exposure"] <= 0.301
    assert res_free["margin_to_equity"] <= 0.251

    # High transaction cost should strictly reduce turnover from prev_weights
    res_high_tc = optimize_long_short(
        mu, cov_e, prev_weights=np.array([0.2, 0.0, 0.0, 0.0]), min_w=-0.6, max_w=0.6, max_gross=1.8,
        tc_bps=200.0, impact_bps=500.0,
    )
    res_low_tc = optimize_long_short(
        mu, cov_e, prev_weights=np.array([0.2, 0.0, 0.0, 0.0]), min_w=-0.6, max_w=0.6, max_gross=1.8,
        tc_bps=1.0, impact_bps=1.0,
    )
    assert res_high_tc["turnover"] < res_low_tc["turnover"]

    daily = {"ES": R[:, 0], "ZN": R[:, 1], "EURUSD": R[:, 2], "CL": R[:, 3]}
    ma = multi_asset_target_portfolio(
        daily, {"ES": 0.10, "ZN": -0.08, "EURUSD": 0.05, "CL": -0.04},
        asset_classes={"ES": "future", "ZN": "future", "EURUSD": "fx_forward", "CL": "future"},
        margin_rates={"ES": 0.08, "ZN": 0.04, "EURUSD": 0.05, "CL": 0.10},
        max_margin_to_equity=0.20, allow_short=True, vol_target=0.12,
    )
    assert ma["available"] is True
    assert any(row["weight"] < 0 for row in ma["weights"])


def test_rates_credit_fx_greeks_nonlinear_var_and_margin():
    from api.calculations.macro_risk import (
        bond_analytics, bsm_greeks, portfolio_fx_exposure, portfolio_margin_summary,
        portfolio_option_greeks, portfolio_rates_credit_risk,
    )
    from api.calculations.var_model import full_revaluation_stress, nonlinear_var_es

    # 1. Exact bond DV01, convexity, and key-rate durations sum to total DV01
    ba = bond_analytics(face=100.0, coupon_rate=0.04, ytm=0.045, maturity_years=10.0, credit_spread_bps=120.0)
    assert ba["valid"] is True
    assert ba["modified_duration"] > 7.5
    assert ba["convexity"] > 60.0
    assert ba["cs01"] == ba["dv01"]
    assert sum(ba["key_rate_dv01"].values()) == pytest.approx(ba["dv01"], rel=1e-2)

    # 2. Portfolio rates/credit + FX + options Greeks
    positions = [
        {"symbol": "UST10Y", "asset_class": "bond", "quantity": 1000, "price": 96.0, "currency": "USD",
         "instrument_meta": {"face_value": 100.0, "coupon_rate": 0.04, "ytm": 0.045, "maturity_years": 10.0, "is_treasury": True}},
        {"symbol": "EUR_BUND", "asset_class": "future", "quantity": 5, "price": 130.0, "multiplier": 1000.0,
         "currency": "EUR", "fx_rate_to_base": 1.10, "previous_close": 129.0,
         "instrument_meta": {"duration": 8.5, "convexity": 80.0, "maturity_years": 10.0, "initial_margin": 3000.0}},
        {"symbol": "EURUSD_FWD", "asset_class": "fx_forward", "quantity": -1, "market_value": -500_000.0,
         "instrument_meta": {"base_currency": "EUR", "quote_currency": "USD"}},
        {"symbol": "SPY_P480", "asset_class": "option", "quantity": -10, "multiplier": 100.0, "price": 8.0, "currency": "USD",
         "instrument_meta": {"underlying": "SPY", "underlying_price": 500.0, "strike": 480.0,
                             "time_to_expiry": 0.25, "implied_vol": 0.20, "right": "P"}},
    ]
    rr = portfolio_rates_credit_risk(positions)
    assert rr["total_dv01"] > 0
    assert rr["key_rate_dv01"]["10Y"] > 0

    fx = portfolio_fx_exposure(positions, base_currency="USD")
    assert "EUR" in fx["net_by_currency"]
    assert fx["fx_forward_hedges"]["EUR"] == -500_000.0

    g_single = bsm_greeks(spot=500.0, strike=480.0, t=0.25, r=0.04, q=0.0, sigma=0.20, right="P")
    assert -1.0 < g_single["delta"] < 0.0
    assert g_single["gamma"] > 0 and g_single["vega"] > 0
    assert np.isfinite(g_single["vanna"]) and np.isfinite(g_single["volga"])

    pg = portfolio_option_greeks(positions)
    # Short put has positive delta, negative gamma, negative vega, positive theta
    assert pg["totals"]["dollar_delta"] > 0
    assert pg["totals"]["dollar_gamma_1pct"] < 0
    assert pg["totals"]["vega_1pct"] < 0
    assert pg["totals"]["theta_daily"] > 0

    # 3. Nonlinear stress captures short-put crash acceleration & bond convexity
    crash = full_revaluation_stress(positions, {"equity_shocks": {"SPY": -0.15}, "vol_shocks": {"SPY": 0.15}, "rate_shocks_bps": {"10Y": 100}})
    assert crash["total_pnl"] < -50_000.0
    rng = np.random.default_rng(123)
    scenarios = [{"equity_shocks": {"SPY": float(rng.normal(0, 0.015))},
                  "vol_shocks": {"SPY": float(rng.normal(0, 0.01))},
                  "rate_shocks_bps": float(rng.normal(0, 8.0)),
                  "fx_shocks": {"EUR": float(rng.normal(0, 0.006))}} for _ in range(40)]
    nl = nonlinear_var_es(positions, scenarios, conf=0.95)
    assert nl["available"] is True
    assert nl["expected_shortfall"] >= nl["var"] >= 0.0

    # 4. Margin summary includes futures variation margin & collateral buffer
    ms = portfolio_margin_summary(positions, nav=1_000_000.0, cash=200_000.0)
    assert ms["variation_margin"] == pytest.approx(5 * (130.0 - 129.0) * 1000.0 * 1.10)
    assert ms["initial_margin"] > 0
    assert ms["margin_to_equity"] is not None


def test_factor_risk_includes_explicit_fx_factor():
    from api import factor_risk_model as frm
    rng = np.random.default_rng(42)
    idx = pd.date_range("2024-01-01", periods=200, freq="B")
    cols = {t: rng.normal(0, 0.01, 200) for t in ("SPY", "IWM", "IWD", "IWF", "MTUM", "TLT", "HYG", "IEF", "DBC", "UUP", "^VIX", "ASML.AS")}
    cols["fx:EUR"] = rng.normal(0, 0.005, 200)
    rets = pd.DataFrame(cols, index=idx)
    positions = [{"symbol": "ASML.AS", "market_value": 100_000.0, "currency": "EUR", "book": "Macro"}]
    out = frm.model(positions, rets, {"ASML.AS": None}, nav=100_000.0, base_currency="USD")
    assert out["available"] is True
    fx_factors = [f for f in out["factors"] if f["factor"] == "fx:EUR"]
    assert len(fx_factors) == 1
    assert fx_factors[0]["exposure"] == pytest.approx(100_000.0, rel=1e-6)


def test_intraday_risk_monitor_auto_halts_on_hard_breach(tmp_path, monkeypatch):
    from api import governance, limit_monitor, portfolio_store
    monkeypatch.setattr(portfolio_store, "_db_path", lambda: str(tmp_path / "fund.db"))
    limit_monitor._ready.clear()
    governance.init_db()
    res = limit_monitor.run_intraday_risk_check(
        evaluation={"limits": []},
        nav=1_000_000.0,
        margin_summary={"margin_to_equity": 0.65, "margin_call_breach": False, "free_collateral_buffer": 100_000.0},
        max_margin_to_equity=0.50,
        rates_risk={"total_dv01": 5000.0},
        max_dv01_pct_nav=0.002,
        auto_halt_on_hard_breach=True,
    )
    assert res["breach_count"] == 2
    assert res["auto_halted"] is True
    assert governance.active_halt() is not None
    assert governance.active_halt()["kind"] == "risk_limit_breach"
