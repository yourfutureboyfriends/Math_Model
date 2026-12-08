"""Inputs and tasks added in Nov 2026: CPI base effects, the floor-aware Fed inputs, and the two new tasks."""
import numpy as np
import pandas as pd

from api.ml import features as F
from api.ml import tasks as T


def test_base_effect_is_the_change_about_to_leave_the_window():
    idx = pd.date_range("2020-01-01", periods=24, freq="MS")
    cpi = pd.Series(np.exp(np.arange(24) * 0.01) * 100, index=idx)          # 1% (log) a month
    cpi.iloc[5:] *= 1.02                                                     # prices step up 2% in June 2020 and stay
    b = F._base_effect(cpi)
    # at data month t the window holds the monthly changes of months t−10..t−8: the step (month 5) is in it for
    # t = 13..15 — the three months over which it is about to leave the y/y rate — and nowhere else
    assert [round(v, 2) for v in b.iloc[11:17]] == [3.0, 3.0, 4.98, 4.98, 4.98, 3.0]


def test_fed_room_ignores_inversions_at_the_floor():
    funds = pd.Series([5.0, 5.0, 0.1, 0.1])
    two = pd.Series([4.0, 5.5, 0.0, 0.3])
    assert list(F._fed_room(funds, two)) == [-1.0, 0.0, 0.0, 0.0]


def test_new_tasks_are_registered_with_their_horizons():
    from api.ml.data_contracts import target_contract
    from api.ml.forecast_contract import HORIZON
    for name in ("fed_cut_6m", "indpro_down_6m", "housing_down_6m"):
        t = T.TASKS[name]
        assert HORIZON[name] == 6 and target_contract(t)["horizon_months"] == 6 and t.known_after > 6
        assert all(k in F.FEATURES for k in t.features)
    assert {"cpi_base", "cpi_mom3"} <= set(T.TASKS["inflation_up_3m"].features)


def test_fed_cut_target_needs_twenty_basis_points(monkeypatch):
    idx = pd.date_range("2000-01-01", periods=8, freq="MS")
    s = pd.Series([5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 4.85, 4.75], index=idx)
    monkeypatch.setattr(F, "_fred_monthly", lambda sid: s)
    y = T._fed_cut_6m()
    assert y == {"2000-01": 0, "2000-02": 1}


def test_only_isolated_one_month_holes_are_filled():
    idx = pd.date_range("2025-01-01", periods=9, freq="MS")
    s = pd.Series([1.0, 2.0, np.nan, 4.0, np.nan, np.nan, 7.0, 8.0, np.nan], index=idx)
    out = F.fill_single_gaps(s)
    assert out.iloc[2] == 3.0 and out.iloc[4:6].isna().all() and np.isnan(out.iloc[8])


def test_playbook_quotes_an_ml_forecast_only_with_skill_and_says_what_it_is_worth():
    from api.calculations.regime import ML_CALL_EVIDENCE, with_ml
    assert with_ml("Neutral equities", None, "equity") == "Neutral equities"          # no skill: line unchanged
    line = with_ml("Neutral equities", "ML: chance industrial production is lower in 6 months 26%", "equity")
    assert line.startswith("Neutral equities — ML: chance") and line.endswith(ML_CALL_EVIDENCE["equity"])
    assert "not a duration signal" in ML_CALL_EVIDENCE["fed_cut"]


def test_commodity_line_says_when_the_cpi_forecast_disagrees():
    from api.calculations.regime import commodity_agreement
    assert commodity_agreement("underweight", 0.66) == "points the other way"
    assert commodity_agreement("overweight", 0.66) == "agrees with the call"
    assert commodity_agreement("neutral", 0.66) is None and commodity_agreement("underweight", None) is None


def test_housing_target_compares_three_month_averages(monkeypatch):
    idx = pd.date_range("2000-01-01", periods=12, freq="MS")
    s = pd.Series([1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.7, 1.6, 1.0, 1.0], index=idx)
    monkeypatch.setattr(F, "_fred_monthly", lambda sid: s)
    y = T._housing_down_6m()
    # Mar 2000's 3-month average (1.0) against Sep's (Jul–Sep: 0.9) → lower; Apr (1.0) against Oct's (1.1) → not
    assert y == {"2000-03": 1, "2000-04": 0, "2000-05": 0, "2000-06": 0}


def test_mortgage_inputs():
    idx = pd.date_range("2000-01-01", periods=40, freq="MS")
    m = pd.Series(np.r_[np.full(36, 6.0), [6.5, 7.0, 7.0, 7.0]], index=idx)
    d6 = {k: fn for k, _, fn in F.FRED_JOBS}["mort_d6"](m)
    gap = {k: fn for k, _, fn in F.FRED_JOBS}["mort_gap"](m)
    assert round(d6.iloc[-1], 2) == 1.0 and round(gap.iloc[36], 3) == round(6.5 - (35 * 6.0 + 6.5) / 36, 3)


def test_a_cache_stamped_in_the_future_is_not_fresh(tmp_path, monkeypatch):
    import json, time
    from api.handlers import macro_inputs as MI
    monkeypatch.setattr(MI, "_DISK_DIR", tmp_path)
    (tmp_path / "x.json").write_text(json.dumps({"saved_at": time.time() + 86400 * 120, "data": {"a": {}}}))
    (tmp_path / "y.json").write_text(json.dumps({"saved_at": time.time() - 60, "data": {"a": {}}}))
    assert MI._disk_load("x", max_age=3600) is None            # dated four months ahead: expired, refreshed on read
    assert MI._disk_load("x") is not None                      # still available as a stale fallback
    assert MI._disk_load("y", max_age=3600) is not None


def test_an_empty_market_build_is_not_cached(monkeypatch):
    import pytest
    def fail(symbol):
        raise ConnectionError("rate limited")
    monkeypatch.setattr(F, "_yahoo_daily", fail)
    with pytest.raises(RuntimeError):
        F._build_market()
