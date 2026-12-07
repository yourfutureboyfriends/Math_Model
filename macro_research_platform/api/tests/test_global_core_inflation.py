"""Global Macro core inflation and Brazil unemployment (api/global_macro.py): source choice per economy, parsing."""
from api import global_macro as gm


DATA = {
    "core_ca": {"2026-09": 1.9, "2026-10": 1.8},
    "core_eu": {"DE": {"2026-10": 2.4, "2026-11": 2.3}, "EA": {"2026-11": 2.4}},
    "core_oecd": [{"REF_AREA": "GBR", "TIME_PERIOD": "2026-10", "OBS_VALUE": "3.1"},
                  {"REF_AREA": "GBR", "TIME_PERIOD": "2026-Q3", "OBS_VALUE": "3.0"},
                  {"REF_AREA": "AUS", "TIME_PERIOD": "2026-10", "OBS_VALUE": ""}],
}


def test_source_order_us_canada_eurostat_oecd():
    us = gm.core_cpi_source("US", "USA", DATA, {"2026-09": 2.57})
    assert us == ({"2026-09": 2.57}, "FRED CPILFESL (SA)", "CPI-U less food and energy")
    assert gm.core_cpi_source("CA", "CAN", DATA)[1].startswith("Bank of Canada")
    de = gm.core_cpi_source("DE", "DEU", DATA)
    assert de[0]["2026-11"] == 2.3 and de[2] == "HICP excl. energy, food, alcohol & tobacco"
    gb = gm.core_cpi_source("GB", "GBR", DATA)
    assert gb == ({"2026-10": 3.1}, "OECD", "CPI excl. food and energy (national)")   # quarterly row ignored


def test_no_core_source_is_none_not_a_proxy():
    assert gm.core_cpi_source("JP", "JPN", DATA) is None
    assert gm.core_cpi_source("AU", "AUS", DATA) is None            # blank OECD value is not a reading
    assert gm.core_cpi_source("US", "USA", DATA, None) is None


def test_eurostat_geo_parsing(monkeypatch):
    payload = {"dimension": {"geo": {"category": {"index": {"DE": 0, "FR": 1}}},
                             "time": {"category": {"index": {"2026-10": 0, "2026-11": 1}}}},
               "value": {"0": 2.4, "1": 2.3, "3": 1.7}}
    monkeypatch.setattr(gm, "_get", lambda *a, **k: type("R", (), {"json": lambda self: payload})())
    assert gm._eurostat_geos("prc_hicp_minr", {}) == {"DE": {"2026-10": 2.4, "2026-11": 2.3}, "FR": {"2026-11": 1.7}}


def test_ibge_rolling_quarter_dated_by_last_month(monkeypatch):
    rows = [{"header": 1}, {"D3C": "202609", "V": "5.2"}, {"D3C": "202610", "V": "5.1"}, {"D3C": "202611", "V": "..."}]
    monkeypatch.setattr(gm, "_get", lambda *a, **k: type("R", (), {"json": lambda self: rows})())
    assert gm._ibge_unemployment() == {"2026-09": 5.2, "2026-10": 5.1}


def test_boc_core_parsing(monkeypatch):
    j = {"observations": [{"d": "2026-10-01", "CPI_TRIM": {"v": "1.8"}}, {"d": "2026-11-01", "CPI_TRIM": {"v": ""}}]}
    monkeypatch.setattr(gm, "_get", lambda *a, **k: type("R", (), {"json": lambda self: j})())
    assert gm._boc_core() == {"2026-10": 1.8}


def test_core_cpi_is_a_coverage_indicator():
    rows = [{"code": "JP", "policy": {"available": True}, **{f: {"value": 1.0} for f in
             ("cpi", "unemployment", "gdp", "ten_year", "three_month")}, "core_cpi": {"value": None}}]
    assert gm._coverage(rows)["missing"] == {"JP": ["core_cpi", "wages"]}


def test_national_core_sources_for_japan_brazil_china():
    data = {"core_jp": {"core": {"2026-10": 2.2}, "core_core": {"2026-10": 2.18}}, "core_br": {"2026-10": 4.41},
            "cn_nbs": {"core_cpi": {"2026-10": 0.8}, "unemployment": {"2026-10": 5.1}}}
    assert gm.core_cpi_source("JP", "JPN", data)[2] == "CPI less fresh food and energy (core-core)"
    assert gm.core_cpi_source("BR", "BRA", data)[1] == "Banco Central do Brasil (SGS 4466)"
    assert gm.core_cpi_source("CN", "CHN", data)[0] == {"2026-10": 0.8}
    assert gm.core_cpi_source("IN", "IND", data) is None


def test_wage_sources_and_euro_aggregate_choice():
    data = {"wages_eu": {"EA20": {"2026-Q3": 3.6}, "EA": {"2026-Q2": 3.0}, "DE": {"2026-Q2": 2.9}},
            "wages_gb": {"2026-09": 3.5}, "wages_au": {"2026-Q3": 3.5}}
    assert gm.wage_source("EA", data)[0] == {"2026-Q3": 3.6}               # the most recent euro aggregate
    assert gm.wage_source("DE", data)[1].startswith("Eurostat labour cost index")
    assert gm.wage_source("GB", data)[2].startswith("Average weekly earnings, regular pay")
    assert gm.wage_source("US", data, {"2026-09": 3.9})[0] == {"2026-09": 3.9}
    assert gm.wage_source("JP", data) is None and gm.wage_source("US", data) is None
