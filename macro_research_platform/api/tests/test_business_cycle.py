"""Global business cycle board (api/business_cycle.py): indicator maths, OECD phases, freshness, diffusion, coverage."""
from datetime import date

from api.business_cycle import ISO3, build, phase

TODAY = date(2026, 12, 7)
COUNTRIES = {"US": {"name": "United States", "region": "Americas"},
             "DE": {"name": "Germany", "region": "Europe"},
             "JP": {"name": "Japan", "region": "Asia-Pacific"},
             "HK": {"name": "Hong Kong", "region": "Asia-Pacific"}}


def _months(values, end="2026-10"):
    y, m = int(end[:4]), int(end[5:])
    out = {}
    for i, v in enumerate(reversed(values)):
        k = y * 12 + m - 1 - i
        out[f"{k // 12:04d}-{k % 12 + 1:02d}"] = v
    return out


def _raw():
    return {
        "cli": {"USA": _months([100.5, 100.7, 100.9, 101.0]), "DEU": _months([99.0, 99.2, 99.4, 99.8])},
        "bci": {"USA": _months([99.0, 99.5, 100.2, 100.5]), "DEU": _months([100.4, 100.2, 100.0, 99.6]),
                "JPN": _months([101.0, 101.5, 101.8, 101.6], end="2026-09"), "OECD": _months([100.0, 100.4])},
        "cci": {"USA": _months([97.0, 96.5, 96.2, 96.0]),
                "JPN": _months([98.0, 98.2], end="2026-07")},              # 5 months behind → STALE
    }


def test_phase_follows_oecd_convention():
    assert phase(100.5, 0.1) == "expansion"
    assert phase(100.5, -0.1) == "downturn"
    assert phase(99.5, -0.1) == "slowdown"
    assert phase(99.5, 0.1) == "recovery"
    assert phase(100.0, 0.0) == "expansion"
    assert phase(None, 0.1) is None and phase(99.0, None) is None


def test_indicator_values_changes_and_history():
    out = build(_raw(), TODAY, COUNTRIES)
    us = next(r for r in out["economies"] if r["code"] == "US")
    assert us["cli"]["value"] == 101.0 and us["cli"]["period"] == "2026-10"
    assert us["cli"]["change_1m"] == 0.1 and us["cli"]["change_3m"] == 0.5
    assert [p["period"] for p in us["cli"]["history"]] == ["2026-07", "2026-08", "2026-09", "2026-10"]
    assert us["phase"] == "expansion" and us["phase_basis"] == "CLI"


def test_phase_falls_back_to_business_confidence_without_cli():
    out = build(_raw(), TODAY, COUNTRIES)
    jp = next(r for r in out["economies"] if r["code"] == "JP")
    assert jp["cli"] is None and jp["phase_basis"] == "Business conf."
    assert jp["phase"] == "downturn"                     # 101.6, −0.2 on the month


def test_freshness_grades_by_months_behind():
    out = build(_raw(), TODAY, COUNTRIES)
    jp = next(r for r in out["economies"] if r["code"] == "JP")
    assert jp["bci"]["status"] == "LAGGING" and jp["bci"]["months_behind"] == 3
    assert jp["cci"]["status"] == "STALE" and jp["cci"]["months_behind"] == 5
    us = next(r for r in out["economies"] if r["code"] == "US")
    assert us["bci"]["status"] == "FRESH" and us["bci"]["months_behind"] == 2


def test_diffusion_counts_countries_only_and_skips_stale():
    d = build(_raw(), TODAY, COUNTRIES)["diffusion"]
    # BCI: US rising (100.5, +0.3), DE falling (99.6), JP falling (101.6); OECD aggregate not counted
    assert d["bci_rising_1m"] == {"pct": 33.3, "n": 3, "count": 1}
    assert d["bci_above_100"] == {"pct": 66.7, "n": 3, "count": 2}
    # CCI: only the US is usable (Japan's is stale)
    assert d["cci_above_100"]["n"] == 1


def test_coverage_lists_uncovered_markets_and_aggregates_separately():
    out = build(_raw(), TODAY, COUNTRIES)
    assert out["available"] is True
    assert out["coverage"] == {"covered": 3, "universe": 4, "uncovered": [{"code": "HK", "name": "Hong Kong"}]}
    assert [a["code"] for a in out["aggregates"]] == ["OECD"]
    assert out["as_of"] == "2026-10"


def test_empty_input_is_unavailable_not_invented():
    out = build({}, TODAY, COUNTRIES)
    assert out["available"] is False and out["economies"] == [] and out["coverage"]["covered"] == 0


def test_every_platform_market_has_an_oecd_code():
    from api.markets import COUNTRIES as ALL
    assert set(ALL) <= set(ISO3)
