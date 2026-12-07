"""Global datasets (api/global_data.py): builders, parsers, freshness and the table shape the panel relies on."""
from datetime import date

import pytest

from api import global_data as gd

TODAY = date(2026, 12, 7)
NAMES = {"US": "United States", "JP": "Japan", "XM": "Euro area"}


def _monthly(end: str, values, start_back=None):
    y, m = int(end[:4]), int(end[5:7])
    out = {}
    for i, v in enumerate(reversed(values)):
        k = y * 12 + m - 1 - i
        out[f"{k // 12:04d}-{k % 12 + 1:02d}"] = v
    return out


def _shape(t):
    assert set(t) >= {"id", "available", "title", "description", "source", "columns", "rows", "summary", "notes", "as_of"}
    for r in t["rows"]:
        assert set(r) >= {"code", "name", "period", "status", "cells", "history"}
        assert all(c["key"] in r["cells"] for c in t["columns"])


def test_helpers():
    assert gd.months_between("2026-10", "2026-12") == 2 and gd.months_between("2026-Q2", "2026-12") == 6
    assert gd.grade("2026-10", TODAY, 2, 3) == "FRESH" and gd.grade("2026-08", TODAY, 2, 3) == "STALE"
    assert gd.grade(None, TODAY, 2, 3) == "UNKNOWN"
    s = {"2025-11-01": 90.0, "2026-11-01": 100.0}
    assert gd.value_ago(s, "2026-11-01", months=12) == 90.0 and gd.value_ago(s, "2026-11-01", days=400) is None
    assert gd.pct(110, 100) == 10.0 and gd.pct(1, None) is None


def test_liquidity_usd_conversion_and_constant_fx_change():
    levels = {"WALCL": _monthly("2026-11", [6_000_000.0] + [6_000_000.0] * 11 + [6_600_000.0]),     # $mn
              "ECBASSETSW": _monthly("2026-11", [5_000_000.0] * 12 + [4_500_000.0]),               # €mn
              "JPNASSETS": _monthly("2026-11", [7_000_000.0] * 13)}                                 # 100mn yen
    fx = {"DEXUSEU": {"2026-11-23": 1.1}, "DEXJPUS": {"2026-11-23": 150.0}}
    t = gd.build_liquidity(levels, fx, TODAY)
    _shape(t)
    fed, ecb, boj = t["rows"]
    assert fed["cells"]["usd"] == 6600.0 and fed["cells"]["chg_12m"] == 10.0
    assert ecb["cells"]["usd"] == 4950.0 and ecb["cells"]["chg_12m"] == -10.0
    assert boj["cells"]["local"] == 700000.0 and boj["cells"]["usd"] == pytest.approx(4666.7, abs=0.1)
    total = t["summary"][0]["value"]
    assert total == round(6600 + 4950 + 700000 / 150, 0)
    # constant FX: (6600 + 4950 + 4666.7) / (6000 + 5500 + 4666.7) - 1
    assert t["summary"][1]["value"] == pytest.approx((16216.67 / 16166.67 - 1) * 100, abs=0.01)


def test_liquidity_skips_a_bank_without_fx_rather_than_guessing():
    t = gd.build_liquidity({"ECBASSETSW": {"2026-11-27": 5_000_000.0}}, {}, TODAY)
    assert t["rows"] == [] and t["available"] is False


def test_stress_gauges_percentile_and_changes():
    g = _monthly("2026-11", [0.0] * 12 + [1.0, 1.2])
    t = gd.build_stress(g, {}, TODAY)
    _shape(t)
    r = t["rows"][0]
    assert r["cells"]["value"] == 1.2 and r["cells"]["chg_1m"] == 0.2 and r["cells"]["chg_12m"] == 1.2
    assert r["cells"]["pctile"] == 100


def test_indeed_parsing_and_postings_table():
    text = ("date,jobcountry,indeed_job_postings_index_SA,indeed_job_postings_index,variable\n"
            "2025-11-13,US,95.0,96,total postings\n2026-10-16,US,100.0,101,total postings\n"
            "2026-11-13,US,105.0,104,total postings\n2026-11-13,US,80.0,81,new postings\n")
    s = gd.parse_indeed(text)
    assert s == {"2025-11-13": 95.0, "2026-10-16": 100.0, "2026-11-13": 105.0}
    t = gd.build_postings({"US": s}, TODAY)
    _shape(t)
    c = t["rows"][0]["cells"]
    assert c["chg_4w"] == 5.0 and c["chg_12m"] == pytest.approx(10.53, abs=0.01) and c["vs_prepandemic"] == 5.0
    assert t["rows"][0]["status"] == "LAGGING"                  # 24 days old


def test_reer_needs_five_years_for_the_average_and_sorts_cheapest_first():
    us = _monthly("2026-10", [100.0] * 119 + [110.0])
    jp = _monthly("2026-10", [100.0] * 119 + [80.0])
    xm = _monthly("2026-10", [100.0] * 30)                          # too short for a 10-year average
    t = gd.build_reer({"US": us, "JP": jp, "XM": xm, "ZZ": us}, TODAY, NAMES)
    _shape(t)
    assert [r["code"] for r in t["rows"]][:2] == ["JP", "XM"] or t["rows"][0]["code"] == "JP"
    jp_row = next(r for r in t["rows"] if r["code"] == "JP")
    assert jp_row["cells"]["vs_10y"] == pytest.approx((80 / (99.8333) - 1) * 100, abs=0.01)
    assert next(r for r in t["rows"] if r["code"] == "XM")["cells"]["vs_10y"] is None
    assert "ZZ" not in [r["code"] for r in t["rows"]]


def test_bis_csv_and_house_prices():
    text = "FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\nQ,US,2026-Q1,-2.0\nQ,US,2026-Q2,-2.6\nQ,JP,2026-Q2,NaN\n"
    real = gd.bis_csv(text)
    assert real == {"US": {"2026-Q1": -2.0, "2026-Q2": -2.6}}
    t = gd.build_houses(real, {"US": {"2026-Q2": 0.5}}, TODAY, NAMES)
    _shape(t)
    assert t["rows"][0]["cells"] == {"real_yoy": -2.6, "nominal_yoy": 0.5, "real_prev": -2.0}
    assert t["rows"][0]["status"] == "FRESH"


def test_pink_sheet_parsing_and_table():
    rows = [("World Bank Commodity Price Data",), (None, "Crude oil, Brent", "Gold"), (None, "($/bbl)", "($/troy oz)"),
            ("2025M11", 60.0, 2000.0), ("2026M10", 100.0, 2400.0), ("2026M11", 95.0, 2500.0)]
    prices, units = gd.parse_pink(rows)
    assert prices["Gold"]["2026-11"] == 2500.0 and units["Crude oil, Brent"] == "$/bbl"
    t = gd.build_commodities(prices, units, TODAY)
    _shape(t)
    brent = t["rows"][0]
    assert brent["cells"]["chg_1m"] == -5.0 and brent["cells"]["chg_12m"] == pytest.approx(58.33, abs=0.01)
    with pytest.raises(ValueError):
        gd.parse_pink([("nothing",)])


def test_unknown_dataset_is_unavailable():
    import asyncio
    assert asyncio.run(gd.dataset("nope"))["available"] is False


def test_fiscal_table_years_projection_and_sort():
    debt = {"JPN": {"2026": 199.4, "2027": 196.4, "2031": 188.9}, "USA": {"2026": 126.8, "2027": 128.7, "2031": 145.0}}
    bal = {"JPN": {"2026": -1.4, "2027": -2.1}, "USA": {"2026": -8.5}}
    t = gd.build_fiscal(debt, bal, 2026, {"JP": "Japan", "US": "United States", "HK": "Hong Kong"},
                        {"JP": "JPN", "US": "USA", "HK": "HKG"}, TODAY)
    _shape(t)
    assert [r["code"] for r in t["rows"]] == ["JP", "US"]                  # HK has no IMF row: left out, not invented
    us = t["rows"][1]["cells"]
    assert us == {"debt": 126.8, "debt_next": 128.7, "debt_5y": 18.2, "balance": -8.5, "balance_next": None}


def test_us_fiscal_rolling_deficit_debt_and_rate():
    deficit = {f"{2024 + (i // 12)}-{i % 12 + 1:02d}-01": -100_000.0 for i in range(24)}     # $mn per month
    deficit.update({f"2026-{m:02d}-01": -200_000.0 for m in range(1, 13)})
    gdp = {"2026-07-01": 30_000.0}
    debt = {"2025-12-01": 38e12, "2026-12-01": 40e12}
    rate = {"2025-11-30": 3.4, "2026-11-30": 3.6}
    interest = {"2025-07-01": 1200.0, "2026-07-01": 1320.0}
    t = gd.build_us_fiscal(deficit, gdp, debt, rate, interest, TODAY)
    _shape(t)
    by = {r["code"]: r["cells"] for r in t["rows"]}
    assert by["DEFICIT"] == {"value": -2400.0, "chg_12m": -1200.0, "pct_gdp": -8.0}
    assert by["DEBT"]["value"] == 40000.0 and by["DEBT"]["chg_12m"] == 2000.0
    assert by["RATE"]["chg_12m"] == 0.2
    assert by["INTEREST"]["value"] == 1320.0 and by["INTEREST"]["pct_gdp"] == 4.4
    assert gd.build_us_fiscal({}, {}, {}, {}, {}, TODAY)["available"] is False
