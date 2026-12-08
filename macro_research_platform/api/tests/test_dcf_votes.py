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


def test_street_view_votes_targets_and_places_the_model():
    info = {"targetMeanPrice": 636.18, "numberOfAnalystOpinions": 54, "targetLowPrice": 440, "targetHighPrice": 870,
            "recommendationKey": "strong_buy", "recommendationMean": 1.34}
    fmp_view = {"target": {"consensus": 617.36, "low": 440, "high": 750},
                "target_trend": [{"window": "last quarter", "count": 39, "average": 628.03}],
                "consensus": {"strongBuy": 10, "buy": 40, "hold": 4, "sell": 0, "strongSell": 0, "label": "Buy"},
                "grade_changes": [{"date": "2026-11-20", "firm": "RBC Capital", "from": "Outperform", "to": "Outperform", "action": "maintain"}]}
    s = V.street_from(info, fmp_view, 488.37, 545.35)
    assert [v["source"] for v in s["votes"]] == ["Yahoo mean target", "FMP targets set last quarter"]
    assert 628 < s["target"] < 636.2 and s["low"] == 440 and s["high"] == 870
    assert s["rating_mix"] == {"buy": 50, "hold": 4, "sell": 0, "label": "Buy", "source": "FMP"}
    assert s["model_position"] == "within the analysts' range" and s["model_vs_target"] < 0


def test_street_view_without_fmp_uses_yahoo_alone():
    s = V.street_from({"targetMeanPrice": 243.5, "numberOfAnalystOpinions": 27, "targetLowPrice": 198.8,
                       "targetHighPrice": 290}, None, 192.36, 150.0)
    assert s["agreement"] == "single source" and s["model_position"] == "below the lowest target"
    assert V.street_from({}, None, 100.0, 90.0) is None


def test_price_votes_are_judged_relative_to_their_level():
    t = V.tally([V.vote("Yahoo", 636.2, analysts=54), V.vote("FMP", 628.0, analysts=39)], relative=True)
    assert t["agreement"] == "strong" and t["spread"] < 0.01                     # 1.3% apart: strong, not "weak"
    t = V.tally([V.vote("a", 100, weight=1), V.vote("b", 101, weight=1), V.vote("c", 160, weight=1)], relative=True)
    assert [v["kept"] for v in t["votes"]] == [True, True, False]


def test_estimate_revisions_direction_and_breadth():
    trend = {"0y": {"current": 20.08, "30daysAgo": 19.76, "90daysAgo": 19.75},
             "+1y": {"current": 24.26, "30daysAgo": 23.70, "90daysAgo": 23.57}}
    counts = {"0y": {"upLast30days": 25, "downLast30days": 3}, "+1y": {"upLast30days": 25, "downLast30days": 3}}
    r = V.revisions(trend, counts)
    assert r["direction"] == "rising" and r["next_year"]["breadth_30d"] == round(22 / 28, 3)
    assert r["next_year"]["change_90d"] == round(24.26 / 23.57 - 1, 4)
    falling = V.revisions({"+1y": {"current": 9.0, "30daysAgo": 9.5, "90daysAgo": 10.0}},
                          {"+1y": {"upLast30days": 1, "downLast30days": 9}})
    assert falling["direction"] == "falling"
    mixed = V.revisions({"+1y": {"current": 10.3, "90daysAgo": 10.0}}, {"+1y": {"upLast30days": 5, "downLast30days": 5}})
    assert mixed["direction"] == "stable"                                # moved up, but analysts split evenly
    assert V.revisions(None, None) is None
