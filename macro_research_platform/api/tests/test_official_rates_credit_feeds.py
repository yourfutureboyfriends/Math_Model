"""Unit & HTTP integration tests for deep free official rates/credit/repo/vol feeds,
live auto-hydrated desk endpoints, OMS/EMS routes, Quant Lab macro sleeves, and blotter cash posting."""
from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


def _resp(status: int = 200, *, text: str = "", content: bytes = b"", json_data=None):
    return SimpleNamespace(
        status_code=status,
        text=text,
        content=content or text.encode("utf-8"),
        json=lambda: json_data,
    )


def _zip_csv(filename: str, csv_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(filename, csv_text)
    return buf.getvalue()


def _auth_headers(username: str = "pm") -> dict[str, str]:
    from api.core import accounts
    accounts.migrate()
    accounts.set_password(username, "Deep-Feed-Test-2026!x")
    tok = accounts.issue_token(accounts.get_user(username))
    return {"Authorization": f"Bearer {tok}"}


def test_us_treasury_and_fiscal_deliverable_basket_parsers():
    from api.providers import official_rates_credit_feeds as feeds

    ust_csv = (
        "Date,1 Mo,3 Mo,6 Mo,1 Yr,2 Yr,5 Yr,10 Yr,30 Yr\n"
        "12/04/2026,4.55,4.48,4.42,4.30,4.18,4.22,4.38,4.62\n"
        "12/07/2026,4.52,4.45,4.40,4.28,4.15,4.20,4.40,4.65\n"
    )
    auctions_json = {
        "data": [
            {"cusip": "912828ZN1", "security_type": "Note", "int_rate": "4.25", "maturity_date": "2034-11-15", "high_yield": "4.35"},
            {"cusip": "912828ZN2", "security_type": "Note", "int_rate": "3.875", "maturity_date": "2035-08-15", "high_yield": "4.40"},
            {"cusip": "912828SH1", "security_type": "Note", "int_rate": "4.125", "maturity_date": "2028-05-15", "high_yield": "4.15"},  # out of ZN window
        ]
    }

    def fake_get(url, params=None, headers=None, timeout=20):
        if "daily-treasury-rates.csv" in url:
            return _resp(200, text=ust_csv)
        if "auctions_query" in url:
            return _resp(200, json_data=auctions_json)
        return _resp(404)

    curve = feeds.fetch_us_treasury_curve(year=2026, get=fake_get)
    assert curve["available"] is True
    assert curve["as_of"] == "2026-12-07"
    assert curve["spread_2s10s_bps"] == pytest.approx(25.0)
    assert curve["par_curve_decimal"][10.0] == pytest.approx(0.044)

    dlv_b = feeds.fetch_treasury_deliverable_basket(contract="ZN", as_of="2026-12-08", get=fake_get)
    assert dlv_b["available"] is True
    cusips = [b["cusip"] for b in dlv_b["basket"]]
    assert "912828ZN1" in cusips and "912828ZN2" in cusips and "912828SH1" not in cusips
    assert all(b["dv01"] > 0 and b["clean_price"] > 70 for b in dlv_b["basket"])


def test_dtcc_rates_swap_curve_and_credit_cds_tape_parsers():
    from api.providers import official_rates_credit_feeds as feeds

    rates_csv = (
        "Notional currency-Leg 1,Fixed rate-Leg 1,Effective Date,Expiration Date,Notional amount-Leg 1\n"
        "USD,0.0410,2026-12-09,2028-12-09,50000000\n"
        "USD,0.0412,2026-12-09,2028-12-09,100000000\n"
        "USD,0.0425,2026-12-09,2031-12-09,75000000\n"
        "USD,0.0442,2026-12-09,2036-12-09,80000000\n"
        "EUR,0.0245,2026-12-09,2036-12-09,40000000\n"
    )
    credits_csv = (
        "Underlying Asset Name,Spread-Leg 1,Notional amount-Leg 1,Other payment amount\n"
        "CDX.NA.IG.43,54.5,25000000,-120000\n"
        "CDX.NA.IG.43,55.0,50000000,-115000\n"
        "CDX.NA.HY.43,340.0,15000000,-620000\n"
    )
    rates_zip = _zip_csv("CFTC_CUMULATIVE_RATES.csv", rates_csv)
    credits_zip = _zip_csv("CFTC_CUMULATIVE_CREDITS.csv", credits_csv)

    def fake_get(url, params=None, headers=None, timeout=20):
        if "CFTC_CUMULATIVE_RATES" in url:
            return _resp(200, content=rates_zip)
        if "CFTC_CUMULATIVE_CREDITS" in url:
            return _resp(200, content=credits_zip)
        return _resp(404)

    sw = feeds.fetch_dtcc_rates_swap_curve(as_of="2026-12-07", currency="USD", get=fake_get)
    assert sw["available"] is True
    assert sw["matched_trades"] == 4
    assert sw["par_curve_decimal"][2.0] == pytest.approx(0.0412)
    assert sw["par_curve_decimal"][10.0] == pytest.approx(0.0442)

    cd = feeds.fetch_dtcc_credit_cds_tape(as_of="2026-12-07", get=fake_get)
    assert cd["available"] is True and cd["total_trades"] == 3
    by_u = {b["underlier"]: b for b in cd["benchmarks"]}
    assert by_u["CDX.NA.IG.43"]["median_spread_bps"] == pytest.approx(55.0)
    assert by_u["CDX.NA.IG.43"]["suggested_coupon_bps"] == 100.0
    assert by_u["CDX.NA.HY.43"]["suggested_coupon_bps"] == 500.0


def test_global_sovereigns_ofr_funding_stress_and_cboe_vol_surface():
    from api.providers import official_rates_credit_feeds as feeds

    ust_csv = "Date,3 Mo,2 Yr,10 Yr\n12/07/2026,4.45,4.15,4.35\n"
    ecb_yc_csv = (
        "DATA_TYPE_FM,TIME_PERIOD,OBS_VALUE\n"
        "SR_2Y,2026-12-07,2.15\n"
        "SR_10Y,2026-12-07,2.42\n"
    )
    ecb_estr_csv = "TIME_PERIOD,OBS_VALUE\n2026-12-07,2.40\n"
    jgb_csv = "Interest Rate\nDate,1Y,2Y,5Y,10Y,20Y,30Y\n2026/12/7,0.55,0.68,0.85,1.12,1.90,2.30\n"
    boc_json = {
        "observations": [{"d": "2026-12-07", "BD.CDN.2YR.DQ.YLD": {"v": "2.95"}, "BD.CDN.10YR.DQ.YLD": {"v": "3.28"}}]
    }
    rba_csv = (
        "Title,2Y,10Y\n"
        "Series ID,FCMYGBAG2D,FCMYGBAG10D\n"
        "07-Dec-2026,3.92,4.38\n"
    )
    ofr_json = {
        "FNYR-SOFR-A": {"timeseries": {"aggregation": [["2026-12-04", 4.48], ["2026-12-07", 4.55]]}},
        "FNYR-EFFR-A": {"timeseries": {"aggregation": [["2026-12-07", 4.33]]}},
        "FNYR-TGCR-A": {"timeseries": {"aggregation": [["2026-12-07", 4.49]]}},
        "REPO-TRI_AR_OO-P": {"timeseries": {"aggregation": [["2026-12-07", 4.48]]}},
        "REPO-GCF_AR_OO-P": {"timeseries": {"aggregation": [["2026-12-07", 4.72]]}},
        "NYPD-PD_AFtD_T-A": {"timeseries": {"aggregation": [["2026-12-07", 175_000_000_000.0]]}},
    }
    cboe_map = {
        "VIX9D": "DATE,CLOSE\n12/04/2026,18.0\n12/07/2026,21.5\n",
        "VIX": "DATE,CLOSE\n12/04/2026,17.5\n12/07/2026,20.4\n",
        "VIX3M": "DATE,CLOSE\n12/04/2026,18.2\n12/07/2026,19.1\n",
        "SKEW": "DATE,CLOSE\n12/04/2026,142.0\n12/07/2026,149.5\n",
        "VVIX": "DATE,CLOSE\n12/04/2026,95.0\n12/07/2026,108.0\n",
    }

    def fake_get(url, params=None, headers=None, timeout=20):
        if "daily-treasury-rates.csv" in url:
            return _resp(200, text=ust_csv)
        if "data-api.ecb.europa.eu/service/data/YC" in url:
            return _resp(200, text=ecb_yc_csv)
        if "data-api.ecb.europa.eu/service/data/EST" in url:
            return _resp(200, text=ecb_estr_csv)
        if "jgbcme.csv" in url:
            return _resp(200, text=jgb_csv)
        if "bankofcanada.ca" in url:
            return _resp(200, json_data=boc_json)
        if "rba.gov.au" in url:
            return _resp(200, text=rba_csv)
        if "data.financialresearch.gov" in url:
            return _resp(200, json_data=ofr_json)
        for sym, txt in cboe_map.items():
            if f"{sym}_History.csv" in url:
                return _resp(200, text=txt)
        return _resp(404)

    g = feeds.fetch_global_sovereign_curves(get=fake_get)
    assert g["available"] is True and len(g["sovereigns"]) == 5
    ccys = {s["currency"] for s in g["sovereigns"]}
    assert ccys == {"USD", "EUR", "JPY", "CAD", "AUD"}

    ofr = feeds.fetch_ofr_funding_and_dealer_stress(get=fake_get)
    assert ofr["available"] is True
    assert ofr["stress_regime"] == "STRESSED"
    assert ofr["spreads_bps"]["sofr_minus_effr"] == pytest.approx(22.0)
    assert ofr["spreads_bps"]["gcf_minus_triparty"] == pytest.approx(24.0)

    vol = feeds.fetch_cboe_cross_asset_vol_surface(symbols=list(cboe_map.keys()), get=fake_get)
    assert vol["available"] is True
    assert vol["term_structure"]["regime"] == "BACKWARDATION_STRESS"
    assert vol["tail_and_vol_of_vol"]["tail_regime"] == "STEEP_CRASH_SKEW"


def test_oms_ems_routes_quant_library_and_blotter_cash_posting(monkeypatch):
    from api.main import app
    from api.quant import library
    from api import blotter_store, multi_asset_accounting as maa

    # 1. Quant Lab library contains our 4 institutional macro sleeves
    ids = {s["id"] for s in library.LIBRARY}
    assert {"macro_cta_tsmom", "macro_fx_carry_value", "macro_rates_curve_carry", "macro_commodity_roll_carry"}.issubset(ids)

    # 2. OMS/EMS HTTP endpoints with RBAC
    c = TestClient(app)
    pm_h = _auth_headers("pm")
    an_h = _auth_headers("analyst")

    assert c.post("/api/v1/oms/algo-validate", json={"algorithm": "TWAP"}, headers=an_h).status_code == 403
    r_algo = c.post("/api/v1/oms/algo-validate", json={"algorithm": "POV", "max_participation": 0.12, "urgency": "passive"}, headers=pm_h)
    assert r_algo.status_code == 200 and r_algo.json()["valid"] is True and r_algo.json()["fix_tags"]["TargetStrategy"] == "POV"

    r_alloc = c.post(
        "/api/v1/oms/block-allocate",
        json={"filled_qty": 100, "avg_fill_price": 50.0, "book_targets": {"Macro": 60, "Tactical": 40}},
        headers=pm_h,
    )
    assert r_alloc.status_code == 200 and r_alloc.json()["allocated_total"] == 100.0

    r_tca = c.post(
        "/api/v1/oms/tca-analyze",
        json={"side": "BUY", "fill_price": 100.10, "quantity": 1000, "arrival_price": 100.0, "explicit_fees": 50.0},
        headers=pm_h,
    )
    assert r_tca.status_code == 200 and r_tca.json()["arrival_slippage_bps"] == pytest.approx(10.0)

    r_loc = c.post(
        "/api/v1/oms/short-locate",
        json={"symbol": "AAPL", "side": "SELL", "quantity": 100, "current_qty": 0, "asset_class": "equity"},
        headers=pm_h,
    )
    assert r_loc.status_code == 200 and r_loc.json()["required"] is True and r_loc.json()["approved"] is False

    # 3. Blotter fill posts cash when POST_CASH_ON_FILL=1
    monkeypatch.setenv("POST_CASH_ON_FILL", "1")
    before_usd = maa.get_cash_balances().get("USD", 0.0)
    blotter_store.book_fill("Macro", "SPY", 10.0, 500.0, 5.0, user="pm", source="test")
    after_usd = maa.get_cash_balances().get("USD", 0.0)
    assert after_usd == pytest.approx(before_usd - 5005.0, abs=1e-2)
