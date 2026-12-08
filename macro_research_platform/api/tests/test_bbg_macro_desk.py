"""Unit and HTTP API tests for Bloomberg Macro / Rates / Credit Desk engines:
DLV (CTD/basis/IRR), SWPM (IRS/OIS swap manager), CDSW (ISDA CDS & hazard curve),
Global WIRP (G10 CB OIS path), FXWB (FX-hedged world sovereign yields), and
PORT multi-asset Campisi FI + FX + Equity attribution."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def test_dlv_conversion_factor_ctd_net_basis_and_irr():
    from api.calculations.bbg_macro_desk import cme_conversion_factor, treasury_futures_dlv

    # A 6% coupon bond has conversion factor == 1.0000 at 6% notional yield
    assert cme_conversion_factor(0.06, 10.0) == pytest.approx(1.0, abs=1e-4)
    # Lower coupon < 6% has CF < 1; higher coupon > 6% has CF > 1
    assert cme_conversion_factor(0.04, 10.0) < 0.88
    assert cme_conversion_factor(0.075, 10.0) > 1.10

    res = treasury_futures_dlv(
        futures_price=110.50,
        delivery_date="2027-03-31",
        as_of_date="2026-12-08",
        repo_rate=0.045,
        basket=[
            {"cusip": "912828A", "coupon_rate": 0.0425, "maturity_date": "2034-05-15", "clean_price": 98.20, "accrued_today": 0.30, "dv01": 0.062},
            {"cusip": "912828B", "coupon_rate": 0.0275, "maturity_date": "2033-11-15", "clean_price": 89.10, "accrued_today": 0.20, "dv01": 0.056},
            {"cusip": "912828C", "coupon_rate": 0.0475, "maturity_date": "2036-02-15", "clean_price": 102.50, "accrued_today": 1.10, "dv01": 0.078},
        ],
    )
    assert res["available"] is True
    assert len(res["basket"]) == 3
    assert res["ctd"]["is_ctd"] is True and res["ctd"]["rank"] == 1
    # Basket is sorted descending by Implied Repo Rate (highest IRR = CTD)
    irrs = [r["implied_repo_pct"] for r in res["basket"]]
    assert irrs == sorted(irrs, reverse=True)
    assert res["futures_dv01_per_100"] > 0


def test_swpm_bootstrap_npv_dv01_krd_and_shocks():
    from api.calculations.bbg_macro_desk import price_vanilla_swap

    par_curve = {1.0: 0.042, 2.0: 0.041, 5.0: 0.0425, 10.0: 0.0445, 30.0: 0.0465}
    # At-par 10Y swap should have NPV very close to 0
    par_10y = price_vanilla_swap(10_000_000, fixed_rate=0.0445, maturity_years=10.0, par_curve=par_curve, pay_receive="receive_fixed")
    assert abs(par_10y["npv"]) < 2500.0  # within small interpolation tolerance of par
    assert par_10y["dv01"] < 0           # receive-fixed loses when rates rise +1bp
    assert par_10y["pv01_abs"] > 7000.0  # ~8k DV01 on $10M 10Y swap
    assert sum(par_10y["key_rate_dv01"].values()) == pytest.approx(par_10y["dv01"], rel=0.05)
    assert par_10y["shock_grid_pnl"]["-100bp"] > 0 and par_10y["shock_grid_pnl"]["+100bp"] < 0

    # Pay-fixed swap has opposite sign DV01
    pay = price_vanilla_swap(10_000_000, fixed_rate=0.0445, maturity_years=10.0, par_curve=par_curve, pay_receive="pay_fixed")
    assert pay["dv01"] == pytest.approx(-par_10y["dv01"], abs=0.5)


def test_cdsw_isda_upfront_hazard_rate_and_default_curve():
    from api.calculations.bbg_macro_desk import price_cds

    # Par CDS (quoted_spread == coupon) -> upfront ~ 0%
    par = price_cds(notional=10_000_000, quoted_spread_bps=100.0, maturity_years=5.0, coupon_bps=100.0, recovery_rate=0.40)
    assert abs(par["upfront_pct"]) < 1e-3
    assert par["hazard_rate_pct"] == pytest.approx(100.0 / 60.0, rel=0.03)  # lambda ~ s / (1 - R)
    assert par["cs01"] > 0  # buying protection gains when spreads widen
    assert par["jump_to_default_pnl"] == pytest.approx(6_000_000.0, rel=0.01)

    # Wide HY name (spread 700bp vs 500bp coupon) -> positive upfront for protection buyer
    wide = price_cds(notional=10_000_000, quoted_spread_bps=700.0, maturity_years=5.0, coupon_bps=500.0,
                     recovery_rate=0.40, cash_bond_asw_bps=640.0)
    assert wide["upfront_cash"] > 500_000.0
    assert wide["cds_cash_basis_bps"] == 60.0
    # Cumulative default probability increases monotonically with tenor
    probs = [r["cum_default_prob"] for r in wide["default_curve"]]
    assert probs == sorted(probs) and probs[-1] > probs[0] > 0


def test_global_wirp_and_fx_hedged_world_bonds():
    from api.calculations.bbg_macro_desk import fx_hedged_world_bonds, global_cb_ois_path

    # 1. Global WIRP for ECB pricing cuts (OIS sloping down from 2.50% to 1.85%)
    ecb = global_cb_ois_path(
        central_bank="ECB", current_rate_pct=2.50,
        meeting_dates=["2027-01-28", "2027-03-11", "2027-04-29", "2027-06-10"],
        ois_curve_pct={0.08: 2.45, 0.25: 2.25, 0.50: 2.00, 1.0: 1.85},
        as_of="2026-12-08",
    )
    assert ecb["available"] is True
    assert len(ecb["meetings"]) == 4
    assert ecb["total_priced_bps"] < -25.0
    assert ecb["terminal_rate_pct"] < 2.50

    # 2. FX-hedged World Bonds for a USD investor (JPY 10Y + ~400bp USD-JPY hedge pickup beats unhedged JGB)
    wb = fx_hedged_world_bonds(
        base_currency="USD", base_short_rate_pct=4.50, base_10y_yield_pct=4.30,
        sovereigns=[
            {"country": "US", "currency": "USD", "yield_10y_pct": 4.30, "short_rate_pct": 4.50},
            {"country": "Japan", "currency": "JPY", "yield_10y_pct": 1.15, "short_rate_pct": 0.50},
            {"country": "Germany", "currency": "EUR", "yield_10y_pct": 2.40, "short_rate_pct": 2.50, "forward_hedge_pickup_bps": 195.0},
        ],
    )
    by_c = {r["country"]: r for r in wb["sovereigns"]}
    assert by_c["Japan"]["hedged_10y_pct"] == pytest.approx(5.15, abs=0.01)
    assert by_c["Japan"]["spread_vs_domestic_bps"] == pytest.approx(85.0, abs=0.5)
    assert by_c["Germany"]["hedge_basis"] == "traded_fx_forward_points"
    assert wb["sovereigns"][0]["country"] == "Japan"  # highest USD-hedged yield


def test_port_multi_asset_attribution_reconciles_exactly():
    from api.calculations.bbg_macro_desk import multi_asset_attribution

    out = multi_asset_attribution(
        nav=10_000_000.0,
        positions=[
            {"symbol": "UST10Y", "asset_class": "bond", "market_value": 4_000_000.0, "total_pnl": 65_000.0,
             "yield_pct": 4.40, "period_days": 30, "duration": 8.0, "convexity": 75.0,
             "roll_down_bps": -2.0, "parallel_shift_bps": -15.0,
             "key_rate_dv01": {"2Y": 200.0, "10Y": 3000.0}, "key_rate_twist_bps": {"2Y": 5.0, "10Y": -3.0}},
            {"symbol": "EUR_BUND", "asset_class": "bond", "market_value": 2_000_000.0, "total_pnl": 18_000.0,
             "yield_pct": 2.40, "period_days": 30, "duration": 8.5, "parallel_shift_bps": -5.0,
             "fx_spot_return": -0.01, "fx_hedge_pnl": 21_000.0},
            {"symbol": "SPY", "asset_class": "etf", "market_value": 3_000_000.0, "total_pnl": 90_000.0,
             "market_beta": 1.0, "benchmark_return": 0.028},
            {"symbol": "CL_FUT", "asset_class": "commodity", "market_value": 1_000_000.0, "total_pnl": 25_000.0,
             "roll_yield_return": 0.008},
        ],
    )
    assert out["reconciles_exactly"] is True
    assert out["total_pnl"] == 198_000.0
    assert out["components_pnl"]["fi_carry"] > 0
    assert out["components_pnl"]["fi_parallel_shift"] > 0
    assert out["components_pnl"]["fx_hedge"] == 21_000.0
    assert out["components_pnl"]["commodity_roll"] == 8_000.0
    assert out["total_return_bps"] == 198.0


def test_macro_desk_http_routes():
    from api.core import accounts
    from api.main import app

    c = TestClient(app)
    swpm_body = {
        "notional": 1_000_000, "fixed_rate": 0.04, "maturity_years": 5.0,
        "par_curve": {1.0: 0.04, 5.0: 0.04}, "pay_receive": "receive_fixed",
    }
    # Security check: unauthenticated POST is refused with 401
    assert c.post("/api/v1/desk/swpm", json=swpm_body).status_code == 401

    accounts.migrate()
    accounts.set_password("pm", "Desk-Test-Pass-2026!x")
    tok = accounts.issue_token(accounts.get_user("pm"))
    headers = {"Authorization": f"Bearer {tok}"}

    r1 = c.post("/api/v1/desk/swpm", json=swpm_body, headers=headers)
    assert r1.status_code == 200 and abs(r1.json()["npv"]) < 100.0

    r2 = c.post("/api/v1/desk/cdsw", json={
        "notional": 5_000_000, "quoted_spread_bps": 150.0, "maturity_years": 5.0, "coupon_bps": 100.0,
    }, headers=headers)
    assert r2.status_code == 200 and r2.json()["upfront_cash"] > 0

    r3 = c.post("/api/v1/desk/fx-hedged-wb", json={
        "base_currency": "USD", "base_short_rate_pct": 4.5, "base_10y_yield_pct": 4.3,
        "sovereigns": [{"country": "Japan", "currency": "JPY", "yield_10y_pct": 1.1, "short_rate_pct": 0.5}],
    }, headers=headers)
    assert r3.status_code == 200 and r3.json()["sovereigns"][0]["hedged_10y_pct"] == pytest.approx(5.1, abs=0.05)

    r4 = c.post("/api/v1/desk/dlv", json={
        "futures_contract": "ZN", "futures_price": 110.5, "delivery_date": "2027-03-31", "as_of_date": "2026-12-08",
        "repo_rate": 0.045, "basket": [{"cusip": "912828A", "coupon_rate": 0.0425, "maturity_date": "2034-05-15", "clean_price": 98.2}],
    }, headers=headers)
    assert r4.status_code == 200 and r4.json()["ctd"]["cusip"] == "912828A"

    r5 = c.post("/api/v1/desk/global-wirp", json={
        "central_bank": "BOE", "current_rate_pct": 4.25, "as_of": "2026-12-08",
        "meeting_dates": ["2027-02-04", "2027-03-18"], "ois_curve_pct": {0.1: 4.15, 0.5: 3.85},
    }, headers=headers)
    assert r5.status_code == 200 and r5.json()["available"] is True

    r6 = c.post("/api/v1/desk/port-attribution", json={
        "nav": 1_000_000.0,
        "positions": [{"symbol": "UST10Y", "asset_class": "bond", "market_value": 500_000.0, "total_pnl": 5000.0,
                       "yield_pct": 4.4, "period_days": 30, "duration": 8.0, "parallel_shift_bps": -10.0}],
    }, headers=headers)
    assert r6.status_code == 200 and r6.json()["reconciles_exactly"] is True
