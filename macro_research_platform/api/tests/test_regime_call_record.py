"""Regime call record and score drivers (api/calculations/regime.py)."""
from api.calculations.regime import confirmed_path, regime_call_record, score_drivers


def test_confirmed_path_needs_five_days():
    raw = ["slowdown"] * 3 + ["reflation"] * 4 + ["slowdown"] + ["reflation"] * 5
    path = confirmed_path(raw)
    assert path[:8] == ["slowdown"] * 8                      # 4 reflation days then a break: never confirmed
    assert path[-1] == "reflation" and path[-2] == "slowdown"  # the 5th consecutive day switches


def test_call_record_scores_growth_side_against_forward_return():
    closes = [100 + i for i in range(10)] + [110 - i for i in range(10)]
    conf = ["reflation"] * 10 + ["slowdown"] * 10
    rec = regime_call_record(conf, closes, horizon=3)
    assert rec["reflation"]["hit_rate"] < 1.0 and rec["reflation"]["days_scored"] == 10
    assert rec["slowdown"]["hit_rate"] == 1.0 and rec["slowdown"]["days_scored"] == 7    # last 3 days unscored
    assert rec["slowdown"]["episodes"] == 1 and rec["slowdown"]["side"] == "growth down"


def test_drivers_sorted_by_move_with_thresholds_crossed():
    d = score_drivers({"growth": 0.65, "inflation": 0.52, "liquidity": None},
                      {"growth": 0.45, "inflation": 0.50, "liquidity": 0.4}, 21)
    assert d[0]["input"] == "growth" and d[0]["crossed"] == [0.5, 0.6] and d[0]["change"] == 0.2
    assert next(x for x in d if x["input"] == "liquidity")["change"] is None
