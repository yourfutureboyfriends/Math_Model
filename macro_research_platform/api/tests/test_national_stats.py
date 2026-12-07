"""National statistics parsers (api/marketdata/national_stats.py): Japan e-Stat CSV, BCB SGS, NBS releases, MoSPI PLFS."""
import pytest

from api.marketdata import national_stats as ns

JP_CSV = ("類・品目,総合,生鮮食品を除く総合,生鮮食品及びエネルギーを除く総合\n"
          'Group/Item,All items,"All items, less fresh food","All items, less fresh food and energy"\n'
          "ウエイト(Weight),1,1,1\n"
          "202510,100.0,100.0,100.0\n202610,103.1,102.9,103.3\n202611,,,\n")


def test_japan_csv_columns_by_header_and_yoy():
    raw = ns.parse_japan_cpi(JP_CSV)
    assert raw["core_core"] == {"2025-10": 100.0, "2026-10": 103.3}
    assert ns.yoy(raw["core"]) == {"2026-10": 2.9}


def test_japan_csv_without_the_core_columns_is_rejected():
    with pytest.raises(ValueError):
        ns.parse_japan_cpi("Group/Item,All items\n202610,103.1\n")


def test_bcb_parsing_and_12_month_compounding_needs_consecutive_months():
    rows = [{"data": f"01/{m:02d}/2026", "valor": "0.5"} for m in range(1, 11)] + \
           [{"data": f"01/{m:02d}/2025", "valor": "0.5"} for m in range(10, 13)]
    monthly = ns.parse_bcb(rows)
    out = ns.compound_12m(monthly)
    assert out["2026-10"] == pytest.approx(((1.005 ** 12) - 1) * 100, abs=0.01)
    assert "2026-08" not in out                                       # only 11 months of history before it
    gap = dict(monthly); gap.pop("2026-05")
    assert "2026-10" not in ns.compound_12m(gap)


CPI_PAGE = ("<html><script>var x=1;</script><table><tr><td>Of which: Excluding food and energy</td>"
            "<td>0.0</td><td>0.8</td><td>1.1</td></tr></table></html>")
ECON_PAGE = "<p>In October, the urban surveyed unemployment rate was 5.1 percent, 0.1 percentage points lower.</p>"


def test_nbs_core_cpi_takes_the_year_on_year_column():
    assert ns.parse_nbs_core_cpi("Consumer Price Index in October 2026", CPI_PAGE) == ("2026-10", 0.8)
    with pytest.raises(ValueError):
        ns.parse_nbs_core_cpi("Consumer Price Index in October 2026", "<p>no table</p>")


def test_nbs_unemployment_dates_december_data_released_in_january():
    assert ns.parse_nbs_unemployment("202611", ECON_PAGE) == ("2026-10", 5.1)
    dec = ECON_PAGE.replace("October", "December")
    assert ns.parse_nbs_unemployment("202701", dec) == ("2026-12", 5.1)
    assert ns.parse_nbs_unemployment("202611", "<p>nothing</p>") is None


def test_nbs_listing_links():
    page = '<a href="./202611/t20261111_1965808.html">13.Consumer Price Index in October 2026</a>'
    assert ns.nbs_links(page) == [("202611", ns.NBS + "202611/t20261111_1965808.html", "13.Consumer Price Index in October 2026")]


def test_plfs_keeps_only_all_persons_15_plus_rural_urban():
    rows = [{"year": "2026", "month": "October", "gender": "person", "sector": "rural + urban", "AgeGroup": "15 years and above", "value": "4.9"},
            {"year": "2026", "month": "October", "gender": "male", "sector": "rural + urban", "AgeGroup": "15 years and above", "value": "4.6"},
            {"year": "2026", "month": "October", "gender": "person", "sector": "urban", "AgeGroup": "15 years and above", "value": "6.5"},
            {"year": "2026", "month": "September", "gender": "person", "sector": "rural + urban", "AgeGroup": "15-29 years", "value": "14.0"}]
    assert ns.parse_plfs(rows) == {"2026-10": 4.9}


def test_censtatd_series_selection_and_quarter_labels():
    rows = [{"freq": "M", "period": "202610", "sv": "CC_CM_1920", "svDesc": "Year-on-year % change", "figure": 2.2},
            {"freq": "M", "period": "202610", "sv": "CC_CM_1920", "svDesc": "Index", "figure": 111.8},
            {"freq": "M3M", "period": "202610", "sv": "SAUR", "svDesc": "(%)", "SEX": "", "figure": 3.8},
            {"freq": "M3M", "period": "202610", "sv": "SAUR", "svDesc": "(%)", "SEX": "F", "figure": 3.1},
            {"freq": "Q", "period": "202609", "sv": "CON", "svDesc": "Year-on-year % change", "figure": 5.2}]
    assert ns.parse_censtatd(rows, "CC_CM_1920", "Year-on-year % change") == {"2026-10": 2.2}
    assert ns.parse_censtatd(rows, "SAUR", "(%)", freq="M3M", SEX="") == {"2026-10": 3.8}
    assert ns.parse_censtatd(rows, "CON", "Year-on-year % change", freq="Q") == {"2026-Q3": 5.2}


def test_singstat_rows_periods_and_repeated_labels():
    assert ns.singstat_period("2026 Oct") == "2026-10" and ns.singstat_period("2026 3Q") == "2026-Q3"
    assert ns.singstat_period("2026") is None
    data = {"row": [{"rowText": "All Items", "columns": [{"key": "2026 Oct", "value": "1.9"}, {"key": "2026 Nov", "value": "na"}]},
                    {"rowText": "Services Inflation Measure", "columns": []},
                    {"rowText": "Percent Change Over Corresponding Period Of Previous Year", "columns": [{"key": "2026 Oct", "value": "1.1"}]},
                    {"rowText": "MAS Core Inflation Measure", "columns": []},
                    {"rowText": "Percent Change Over Corresponding Period Of Previous Year", "columns": [{"key": "2026 Oct", "value": "1.5"}]}]}
    assert ns.parse_singstat(data, "All Items") == {"2026-10": 1.9}
    assert ns.parse_singstat(data, "Percent Change Over Corresponding Period Of Previous Year",
                             after="MAS Core Inflation Measure") == {"2026-10": 1.5}


def test_abs_csv_quarters():
    text = "STRUCTURE,TIME_PERIOD,OBS_VALUE\nDATAFLOW,2026-Q2,3.2\nDATAFLOW,2026-Q3,3.5\nDATAFLOW,2026-Q4,\n"
    assert ns.parse_abs_csv(text) == {"2026-Q2": 3.2, "2026-Q3": 3.5}


def test_ndc_csv_trend_removed_leading_index():
    text = ('"Date","領先指標綜合指數","領先指標不含趨勢指數","同時指標綜合指數"\n'
            "202609,144.84,104.16,146.37\n202610,147.69,104.64,149.13\n")
    assert ns.parse_ndc_csv(text) == {"2026-09": 104.16, "2026-10": 104.64}
