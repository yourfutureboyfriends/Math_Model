"""Offline unit tests for verified free official public-data adapters filling the 5 institutional
macro quant domains (ALFRED/Philly+ECB SPF, DTCC FOREX/NY Fed/BIS, EIA/Panama continuous futures,
CBOE Vol/prospective chain archive, SEC Form 25 delistings) + CFTC TFF/Disaggregated COT."""
from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import pandas as pd
import pytest


def _resp(text: str = "", json_data=None, content: bytes = b"", status_code: int = 200):
    def _raise():
        if status_code >= 400:
            raise RuntimeError(f"HTTP {status_code}")
    return SimpleNamespace(
        status_code=status_code, text=text, content=content,
        json=lambda: json_data, raise_for_status=_raise,
    )


def test_macro_pit_ecb_spf_and_philly_spf():
    from api.providers.free_institutional_adapters import FreeMacroPITAdapter

    ecb_csv = "KEY,TIME_PERIOD,OBS_VALUE\nQ.U2.HICP.POINT.P12M.Q.AVG,2026-Q1,2.1\nQ.U2.HICP.POINT.P12M.Q.AVG,2026-Q2,2.0\n"
    adapter = FreeMacroPITAdapter(getter=lambda url, **kw: _resp(text=ecb_csv))
    res = adapter.consensus_history("ECB:Q.U2.HICP.POINT.P12M.Q.AVG", "2026-01-01", "2026-12-31")
    assert res["tier"] == "free_official"
    assert res["count"] == 2
    assert res["observations"][-1] == {"period": "2026-Q2", "consensus": 2.0}

    # Philadelphia Fed SPF parser
    df = pd.DataFrame({"YEAR": [2025, 2026], "QUARTER": [4, 1], "RGDP2": [2.2, 1.9], "RGDP3": [2.1, 2.0]})
    parsed = adapter.parse_philly_spf_table(df, "RGDP")
    assert parsed == [{"period": "2025-Q4", "consensus": 2.2, "column": "RGDP2"},
                      {"period": "2026-Q1", "consensus": 1.9, "column": "RGDP2"}]


def test_fx_forward_dtcc_nyfed_bis_and_sleeve_wiring():
    from api.calculations.macro_alpha import fx_carry_value_weights
    from api.providers.free_institutional_adapters import FreeFXForwardAdapter

    # 1. NY Fed SOFR JSON
    nyfed_json = {"refRates": [{"effectiveDate": "2026-12-07", "percentRate": 4.35, "volumeInBillions": 2100.0}]}
    fx = FreeFXForwardAdapter(getter=lambda url, **kw: _resp(json_data=nyfed_json))
    sofr = fx.fetch_nyfed_rates("secured", "sofr", last_n=1)
    assert sofr["observations"][0]["rate_pct"] == 4.35

    # 2. BIS Policy Rates & REER CSV -> wired straight into fx_carry_value_weights
    bis_pol = "REF_AREA,TIME_PERIOD,OBS_VALUE\nUS:United States,2026-11,4.50\nMX:Mexico,2026-11,9.50\nJP:Japan,2026-11,0.50\nCH:Switzerland,2026-11,0.75\n"
    bis_reer = "REF_AREA,TIME_PERIOD,OBS_VALUE\nMX:Mexico,2026-11,95.0\nJP:Japan,2026-11,72.0\nCH:Switzerland,2026-11,118.0\n"
    def _bis_get(url, **kw):
        return _resp(text=bis_pol if "WS_CBPOL" in url else bis_reer)
    fx_bis = FreeFXForwardAdapter(getter=_bis_get)
    pol = fx_bis.fetch_bis_series("WS_CBPOL")
    reer = fx_bis.fetch_bis_series("WS_EER")
    area_to_ccy = {"US": "USD", "MX": "MXN", "JP": "JPY", "CH": "CHF"}
    rates = {area_to_ccy[a]: rows[-1]["value"] / 100.0 for a, rows in pol.items()}
    reer_z = {area_to_ccy[a]: (rows[-1]["value"] - 100.0) / 10.0 for a, rows in reer.items()}
    sleeve = fx_carry_value_weights(rates, {"MXN": 0.12, "JPY": 0.10, "CHF": 0.08}, reer_zscores=reer_z)
    assert sleeve["available"] is True
    assert sleeve["weights"]["MXN"] > sleeve["weights"]["CHF"]

    # 3. DTCC Part 43 FOREX zipped CSV + explicit CIP fallback when tenor absent
    dtcc_csv = (
        "Action type,Effective Date,Expiration Date,Notional currency-Leg 1,Notional currency-Leg 2,Exchange rate,UPI FISN\n"
        "NEWT,2026-12-07,2027-03-08,EUR,USD,1.0850,FX/Fwd EUR USD\n"
        "NEWT,2026-12-07,2027-03-09,USD,EUR,0.9208,FX/Fwd USD EUR\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CFTC_CUMULATIVE_FOREX_2026_12_07.csv", dtcc_csv)
    fx_dtcc = FreeFXForwardAdapter(getter=lambda url, **kw: _resp(content=buf.getvalue()))
    curve = fx_dtcc.forward_curve("EUR", "USD", "2026-12-07", tenors=("3M", "1Y"),
                                  spot_rate=1.0800, rate_base=0.025, rate_quote=0.045)
    assert curve["dtcc_prints_matched"] == 2
    assert curve["curve"]["3M"]["basis"] == "dtcc_cftc_part43_traded"
    assert curve["curve"]["1Y"]["basis"] == "cip_official_rates_no_xccy_basis"


def test_futures_panama_back_adjustment_and_eia_adapter(monkeypatch):
    from api.calculations.macro_alpha import commodity_roll_carry_weights
    from api.providers.free_institutional_adapters import FreeFuturesCurveAdapter, build_back_adjusted_continuous

    monkeypatch.delenv("EIA_API_KEY", raising=False)

    idx = pd.date_range("2024-01-15", periods=10, freq="B")
    front = pd.Series([70, 71, 72, 73, 74, 76, 77, 78, 79, 80], index=idx, dtype=float)
    deferred = pd.Series([72, 73, 74, 75, 76, 77, 78, 79, 80, 81], index=idx, dtype=float)
    # Roll on index[5]: jump of +2 in front vs deferred -> Panama adds +2 to prior segment so roll return is smooth
    res = build_back_adjusted_continuous(front, deferred, roll_dates=[idx[5]], method="panama")
    assert res["available"] is True and res["rolls_applied"] == 1
    assert res["continuous"].iloc[-1] == 80.0
    assert res["continuous"].iloc[4] == 76.0  # 74 + (76 - 74) = 76 -> zero artificial jump at roll

    # EIA adapter without key fails closed; with key parses RCLC1-4 and feeds commodity carry
    no_key = FreeFuturesCurveAdapter(api_key="")
    assert no_key.fetch_eia_curve_history("CL")["available"] is False

    def _fake_eia(url, params=None, **kw):
        sid = params["facets[series][]"]
        bump = {"RCLC1": 0.0, "RCLC2": -1.5, "RCLC3": -2.5, "RCLC4": -3.0}[sid]
        data = [{"period": d.strftime("%Y-%m-%d"), "value": 75.0 + bump + i * 0.2} for i, d in enumerate(idx)]
        return _resp(json_data={"response": {"data": data}})

    eia = FreeFuturesCurveAdapter(getter=_fake_eia, api_key="free-test-key")
    cl = eia.fetch_eia_curve_history("CL")
    assert cl["available"] is True and cl["observations"] == 10
    assert float(cl["roll_yield_annualized"].iloc[-1]) > 0  # backwardated (RCLC1 > RCLC2)

    carry = commodity_roll_carry_weights(
        {"CL": {"front_price": 76.8, "deferred_price": 75.3, "dte_diff_days": 30},
         "NG": {"front_price": 2.5, "deferred_price": 2.9, "dte_diff_days": 30}},
        vols={"CL": 0.30, "NG": 0.45},
    )
    assert carry["weights"]["CL"] > 0 and carry["weights"]["NG"] < 0


def test_cboe_vol_surface_chain_archive_sec_form25_and_cot_institutional(tmp_path):
    from api import cot
    from api.providers import institutional_feeds as feeds
    from api.providers.free_institutional_adapters import (
        FreeOptionSurfaceAdapter, FreeSurvivorshipEquityAdapter, register_free_official_providers,
    )
    from api.quant import futures

    # 1. CBOE official vol term structure + prospective option chain archive
    cboe_csvs = {
        "VIX9D": "DATE,OPEN,HIGH,LOW,CLOSE\n12/04/2026,14,15,13,14.5\n",
        "VIX": "DATE,OPEN,HIGH,LOW,CLOSE\n12/04/2026,15,16,14,15.5\n",
        "VIX3M": "DATE,OPEN,HIGH,LOW,CLOSE\n12/04/2026,18,19,17,18.2\n",
        "VIX6M": "DATE,OPEN,HIGH,LOW,CLOSE\n12/04/2026,19,20,18,19.4\n",
        "SKEW": "DATE,SKEW\n12/04/2026,142.5\n",
        "VVIX": "DATE,VVIX\n12/04/2026,95.0\n",
    }
    def _cboe_get(url, **kw):
        for k, body in cboe_csvs.items():
            if f"/{k}_History.csv" in url:
                return _resp(text=body)
        return _resp(status_code=404)

    opt = FreeOptionSurfaceAdapter(getter=_cboe_get, archive_db=str(tmp_path / "chains.sqlite"))
    surf = opt.vol_surface("SPY", "2026-12-08")
    assert surf["available"] is True
    assert surf["indices"]["VIX"] == 15.5 and surf["indices"]["SKEW"] == 142.5
    assert surf["term_slope_3m_minus_1m"] == pytest.approx(2.7)

    assert opt.option_chain("SPY", "2026-12-08")["available"] is False
    opt.archive_option_chain("SPY", "2026-12-08", [{"strike": 500, "right": "C", "iv": 0.16}])
    loaded = opt.option_chain("SPY", "2026-12-08")
    assert loaded["available"] is True and loaded["chain"][0]["strike"] == 500

    # 2. SEC EDGAR EFTS Form 25 delistings
    efts_json = {"hits": {"hits": [{"_source": {
        "adsh": "0001193125-26-012345", "ciks": ["0000123456"],
        "file_date": "2026-06-15", "form": "25", "display_names": ["ACME CORP (ACME) (CIK 0000123456)"],
    }}]}}
    eq = FreeSurvivorshipEquityAdapter(getter=lambda url, **kw: _resp(json_data=efts_json))
    delist = eq.delisting_returns(["ACME", "SPY"], start_date="2026-01-01", end_date="2026-12-08")
    assert delist["ACME"]["delisted"] is True and delist["ACME"]["delisting_date"] == "2026-06-15"
    assert delist["ACME"]["delisting_return"] is None  # never fabricated
    assert delist["SPY"]["delisted"] is False

    # 3. Expanded CFTC TFF + Disaggregated COT
    def _fake_cot_get(url, params=None, **kw):
        code = params["cftc_contract_market_code"]
        if "gpe5-46if" in url:
            rows = [{"cftc_contract_market_code": code, "report_date_as_yyyy_mm_dd": f"2026-11-{25-i:02d}",
                     "lev_money_positions_long": 50000 + (0 if i else 25000),
                     "lev_money_positions_short": 40000,
                     "asset_mgr_positions_long": 80000, "asset_mgr_positions_short": 20000,
                     "open_interest_all": 200000} for i in range(24)]
        else:
            rows = [{"cftc_contract_market_code": code, "report_date_as_yyyy_mm_dd": f"2026-11-{25-i:02d}",
                     "m_money_positions_long_all": 60000, "m_money_positions_short_all": 45000 + (0 if i else 25000),
                     "prod_merc_positions_long": 30000, "prod_merc_positions_short": 90000,
                     "open_interest_all": 180000} for i in range(24)]
        return _resp(json_data=rows)

    inst_cot = cot.fetch_cot_institutional(getter=_fake_cot_get)
    assert inst_cot["contract_count"] == len(cot.TFF_CONTRACTS) + len(cot.DISAGG_CONTRACTS)
    sofr_row = next(c for c in inst_cot["contracts"] if c["name"] == "3M SOFR")
    assert sofr_row["primary_group"] == "leveraged_funds" and sofr_row["extreme_long"] is True

    # 4. Registry bootstrap preserves free_official tier & honest futures roll check
    for d in feeds.DOMAINS:
        feeds.unregister_provider(d)
    try:
        boot = register_free_official_providers(eia_api_key="free-key", option_archive_db=str(tmp_path / "c2.sqlite"))
        assert len(boot["registered"]) == 5
        assert boot["status"]["domains"]["fx_forward"]["tier"] == "free_official"
        # CL is now roll-adjusted via EIA with key; ZC remains honestly unadjusted!
        assert futures.is_roll_adjusted("CL=F") is True
        assert futures.is_roll_adjusted("ZC=F") is False
    finally:
        for d in feeds.DOMAINS:
            feeds.unregister_provider(d)
