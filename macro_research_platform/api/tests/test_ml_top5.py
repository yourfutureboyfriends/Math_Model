"""Best-five average (engine.top5): members chosen from known outcomes only, re-chosen yearly; candidate wiring."""
import numpy as np

from api.ml import engine


def test_trailing_best_uses_only_the_given_known_months_and_window():
    y = np.array([0, 1] * 100, float)
    good = np.where(y == 1, 0.9, 0.1)
    cal = {"a": good, "b": np.full(200, 0.5), "c": 1 - good, "d": good * 0.9 + 0.05, "e": np.full(200, 0.4), "f": np.full(200, 0.6)}
    assert engine.trailing_best(cal, y, list(range(150)), list(cal), k=2) == ["a", "d"]
    # under 60 known months: no selection, every model
    assert engine.trailing_best(cal, y, list(range(30)), list(cal)) == list(cal)


def test_top_k_series_rechooses_each_year_without_look_ahead():
    tm = [f"{1980 + i // 12}-{i % 12 + 1:02d}" for i in range(360)]
    y = np.array([i % 2 for i in range(360)], float)
    right = np.where(y == 1, 0.8, 0.2)
    # 'late' is useless before 1995 and perfect from 1995: only years whose cutoff includes 1995 outcomes may prefer it
    late = np.where(np.array([m >= "1995" for m in tm]), np.where(y == 1, 0.99, 0.01), 0.5)
    cal = {"right": right, "late": late, "flat": np.full(360, 0.5)}
    out, chosen = engine.top_k_series(cal, y, tm, 0, list(cal))
    assert set(chosen) == set(range(1980, 2010))
    best_1995 = engine.trailing_best(cal, y, [j for j, m in enumerate(tm) if m < engine.cutoff(1995, 0)], list(cal), k=1)
    best_2005 = engine.trailing_best(cal, y, [j for j, m in enumerate(tm) if m < engine.cutoff(2005, 0)], list(cal), k=1)
    assert best_1995 == ["right"] and best_2005 == ["late"]
    assert np.isclose(out[0], np.mean([cal[n][0] for n in chosen[1980]]))


def test_top5_is_a_gated_candidate_versioned_with_the_deep_model():
    assert "top5" in engine.CANDIDATES and "top5" in engine.MODEL_INFO
    assert "top5" in engine.DEEP_DEPENDENT and "average" in engine.DEEP_DEPENDENT
