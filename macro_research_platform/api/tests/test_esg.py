"""ESG evidence (api/marketdata/esg.py): EPA parent names and ownership shares, exact-name matching (no prefix
lookalikes), direct vs supplied emissions, biogenic CO2 left out, involvement flags, E/S/G headline triggers on word
starts, disclosure counts, and the fund-portfolio aggregation — offline."""
import pytest

from api.marketdata import esg

SECTORS = {4: ("Refineries", "E"), 10: ("Petroleum Product Suppliers", "S"), 15: ("Petroleum and Natural Gas Systems", "E")}


def test_parent_names_and_shares():
    assert esg.parse_parents("EXXON MOBIL CORP (36.4%); CONOCOPHILLIPS (36.1%)") == [("EXXON MOBIL CORP", 0.364), ("CONOCOPHILLIPS", 0.361)]
    assert esg.parse_parents("DUKE ENERGY CORP") == [("DUKE ENERGY CORP", 1.0)]
    assert esg.matches("EXXON MOBIL CORP", "ExxonMobil Holdings Corporation")
    assert esg.matches("DUKE ENERGY CORP", "Duke Energy Corporation")
    assert not esg.matches("APPLETON PROPERTY VENTURES LLC", "Apple Inc.")
    assert not esg.matches("DOW CORNING", "Dow Inc.")
    assert esg._search_terms("ExxonMobil Holdings Corporation") == ["EXXONMOBIL", "EXXON"]


def test_attribution_by_share_keeps_supplied_apart_and_drops_biogenic():
    rows = [
        {"facility_id": 1, "facility_name": "Baytown", "state": "TX", "parent_company": "EXXON MOBIL CORP", "sector_id": 4, "gas_id": 1, "co2e_emission": 1_000_000},
        {"facility_id": 1, "facility_name": "Baytown", "state": "TX", "parent_company": "EXXON MOBIL CORP", "sector_id": 4, "gas_id": 8, "co2e_emission": 500_000},
        {"facility_id": 1, "facility_name": "Baytown", "state": "TX", "parent_company": "EXXON MOBIL CORP", "sector_id": 10, "gas_id": 1, "co2e_emission": 80_000_000},
        {"facility_id": 2, "facility_name": "Prudhoe", "state": "AK", "parent_company": "EXXON MOBIL CORP (36.4%); BP AMERICA INC (63.6%)", "sector_id": 15, "gas_id": 2, "co2e_emission": 200_000},
        {"facility_id": 3, "facility_name": "Other", "state": "LA", "parent_company": "SHELL USA INC", "sector_id": 4, "gas_id": 1, "co2e_emission": 9_000_000},
        {"facility_id": 4, "facility_name": "Blank", "state": "LA", "parent_company": "EXXON MOBIL CORP", "sector_id": 4, "gas_id": 1, "co2e_emission": None},
    ]
    a = esg.attribute(rows, "ExxonMobil Holdings Corporation", SECTORS)
    assert a["direct_t"] == pytest.approx(1_000_000 + 0.364 * 200_000)
    assert a["supplied_t"] == pytest.approx(80_000_000)
    assert a["parents"][0] == "EXXON MOBIL CORP"
    assert [f["facility"] for f in a["facilities"]] == ["Baytown", "Prudhoe"] and a["facilities"][1]["share"] == 0.364


def test_emissions_by_year_and_not_covered(monkeypatch):
    monkeypatch.setattr(esg, "_cached", lambda key, ttl, fn: fn())
    monkeypatch.setattr(esg, "_sector_types", lambda: SECTORS)

    def epa(path):
        y = int(path.split("/year/=/")[1].split("/")[0])
        if "EXXON" not in path or y > 2023 or y < 2021:
            return []
        return [{"facility_id": 1, "facility_name": "Baytown", "state": "TX", "parent_company": "EXXON MOBIL CORP", "sector_id": 4,
                 "gas_id": 1, "co2e_emission": 1e6 * (y - 2020)}]
    monkeypatch.setattr(esg, "_epa", epa)
    r = esg.emissions("ExxonMobil Holdings Corporation")
    assert r["covered"] and r["latest_year"] == 2023 and r["direct_t"] == 3e6
    assert [h["year"] for h in r["history"]] == [2021, 2022, 2023]
    assert esg.emissions("Apple Inc.")["covered"] is False


def test_involvement_governance_and_headlines():
    assert [f["flag"] for f in esg.involvement("Oil & Gas Integrated", "Energy")] == ["fossil_fuels"]
    assert {f["flag"] for f in esg.involvement("Thermal Coal", "Energy")} == {"fossil_fuels", "thermal_coal"}
    assert esg.involvement("Consumer Electronics", "Technology") == []
    g = esg.governance({"auditRisk": 9, "boardRisk": 7, "overallRisk": 7, "governanceEpochDate": 1793491200})
    assert [r["decile"] for r in g["rows"]] == [9, 7, 7] and g["as_of"].startswith("2026-1")
    assert esg.classify_headline("Refinery spill forces shutdown") == "E"
    assert esg.classify_headline("Workers strike at plant") == "S"
    assert esg.classify_headline("SEC probe into accounting") == "G"
    assert esg.classify_headline("Refined products margins widen") is None          # 'fine' only at a word start
    c = esg.count_mentions("Climate risk and greenhouse emissions. Our employees. " + "word " * 93)
    assert c["words"] == 100 and c["climate"] == pytest.approx(300.0) and c["workforce"] == pytest.approx(100.0)


def test_portfolio_weights_flags_and_financed_emissions(monkeypatch):
    data = {"XOM": {"name": "ExxonMobil", "market_cap": 400e9, "governance": {"rows": [{"key": "overallRisk", "decile": 7}]},
                    "involvement": [{"label": "Oil, gas or coal"}], "emissions": {"covered": True, "direct_t": 40e6}},
            "AAPL": {"name": "Apple", "market_cap": 4e12, "governance": {"rows": [{"key": "overallRisk", "decile": 1}]},
                     "involvement": [], "emissions": {"covered": False}}}
    monkeypatch.setattr(esg, "company", lambda s: data[s])
    r = esg.portfolio([{"symbol": "XOM", "market_value": 4e6}, {"symbol": "AAPL", "market_value": 6e6}, {"symbol": "XOM", "market_value": None}])
    assert r["positions"] == 2 and r["gross"] == 10e6
    assert r["governance_overall_weighted"] == pytest.approx(0.4 * 7 + 0.6 * 1)
    assert r["flagged"] == [{"label": "Oil, gas or coal", "weight": pytest.approx(0.4)}]
    assert r["financed_direct_t"] == pytest.approx(4e6 / 400e9 * 40e6)                 # 400 t
    assert r["emissions_coverage"] == pytest.approx(0.4)
    assert esg.portfolio([])["positions"] == 0
