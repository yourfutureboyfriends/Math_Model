"""Cost of debt from a synthetic rating (Damodaran): interest coverage → rating → default spread over risk-free."""
import pytest

from api.marketdata import dcf
from api.providers import damodaran as D


@pytest.fixture(autouse=True)
def builtin_table(monkeypatch):
    monkeypatch.setattr(D, "_ratings_tables", lambda: {"tables": D.RATINGS_FALLBACK, "source": "built-in"})


def test_coverage_maps_to_rating_and_spread_by_firm_size():
    assert D.synthetic_rating(3.8, 200e9)["rating"] == "A3/A-" and D.synthetic_rating(3.8, 200e9)["spread"] == 0.0089
    assert D.synthetic_rating(3.8, 1e9)["rating"] == "Ba1/BB+"                 # smaller firms need more cover
    assert D.synthetic_rating(50, 3e12)["rating"] == "Aaa/AAA"
    assert D.synthetic_rating(-2, 10e9)["rating"] == "D2/D"
    assert D.synthetic_rating(None, 10e9) is None


def test_dcf_cost_of_debt_is_risk_free_plus_the_spread_capped(monkeypatch):
    monkeypatch.setattr(dcf, "to_usd", lambda amount, ccy: amount)
    out = {"interest_expense": 7.6e9, "ebit": 29e9, "risk_free": 0.0469, "market_cap": 200e9, "revenue": 135e9}
    dcf._synthetic_cost_of_debt(out)
    assert out["cost_of_debt"] == round(0.0469 + 0.0089, 4) and out["synthetic_rating"]["rating"] == "A3/A-"
    bust = {"interest_expense": 5e9, "ebit": -1e9, "risk_free": 0.04, "market_cap": 20e9, "revenue": 50e9}
    dcf._synthetic_cost_of_debt(bust)
    assert bust["cost_of_debt"] == 0.10                                         # D rating, capped at rf + 6%


def test_a_one_off_year_is_rated_on_normalised_profit(monkeypatch):
    monkeypatch.setattr(dcf, "to_usd", lambda amount, ccy: amount)
    out = {"interest_expense": 0.3e9, "ebit": 0.02e9, "risk_free": 0.0469, "market_cap": 60e9,                # 12bn × 24% ÷ 0.3bn = 9.6×
           "revenue": 12e9, "margin_normalized": 0.24}
    dcf._synthetic_cost_of_debt(out)
    assert out["synthetic_rating"]["rating"] == "Aaa/AAA" and "normalised" in out["cost_of_debt_source"]
