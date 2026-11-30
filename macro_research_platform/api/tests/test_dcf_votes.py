"""Voting on DCF inputs (api/marketdata/votes.py): one panel one vote, √analysts weights, outliers set aside."""
import pytest

from api.marketdata import votes as V


def test_weighted_mean_of_panels_weighs_by_analyst_count():
    t = V.tally([V.vote("A", 0.10, analysts=49), V.vote("B", 0.20, analysts=1)])
    assert t["consensus"] == pytest.approx((7 * 0.10 + 1 * 0.20) / 8, abs=1e-4) and t["counted"] == 2


def test_the_same_panel_quoted_twice_counts_once():
    t = V.tally([V.vote("Yahoo", 0.2079, analysts=38), V.vote("Alpha Vantage", 0.20791, analysts=38),
                 V.vote("FMP", 0.2070, analysts=41)])
    assert len(t["votes"]) == 2 and "Yahoo = Alpha Vantage" in t["votes"][0]["source"]


def test_an_outlier_is_set_aside_and_shown():
    t = V.tally([V.vote("Yahoo", 0.208, analysts=54), V.vote("FMP", 0.207, analysts=41), V.vote("trend", 0.40, weight=1)])
    trend = next(v for v in t["votes"] if v["source"] == "trend")
    assert trend["kept"] is False and "set aside" in trend["note"] and t["consensus"] == pytest.approx(0.2076, abs=1e-3)


def test_small_disagreements_are_not_outliers():
    t = V.tally([V.vote("a", 0.050, weight=1), V.vote("b", 0.052, weight=1), V.vote("c", 0.065, weight=1)])
    assert t["counted"] == 3                                   # 1.5 points apart: within the 1-point floor × 3


def test_no_votes_and_missing_values():
    assert V.tally([None, V.vote("x", None)]) is None
    t = V.tally([V.vote("only", 0.03)])
    assert t["agreement"] == "single source" and t["consensus"] == 0.03


def test_fmp_margin_is_put_on_the_reported_basis(monkeypatch):
    from api.providers import fmp
    rows = [{"date": "2025-12-31", "revenueAvg": 100.0, "ebitAvg": 41.0, "numAnalystsRevenue": 15},
            {"date": "2026-12-31", "revenueAvg": 105.0, "ebitAvg": 44.1, "numAnalystsRevenue": 16},
            {"date": "2027-12-31", "revenueAvg": 110.0, "ebitAvg": 47.3, "numAnalystsRevenue": 15}]
    monkeypatch.delenv("MACRO_TEST_OFFLINE", raising=False)
    monkeypatch.setattr(fmp, "available", lambda: True)
    monkeypatch.setattr(fmp, "_get", lambda *a, **k: rows)
    p = V.fmp_revenue_path("KO", "2025-12-31", 100.0, 0.30)
    assert p["year1"] == pytest.approx(0.05) and p["year2"] == pytest.approx(110 / 105 - 1)
    assert p["margin2"] == pytest.approx(0.30 + (0.43 - 0.41), abs=1e-6)      # analysts' +2pt change on the reported 30%
    assert V.fmp_revenue_path("KO", "2025-12-31", 40.0, 0.30) is None          # 105 vs 40: another currency or basis
