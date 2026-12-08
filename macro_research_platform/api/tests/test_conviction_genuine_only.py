"""Conviction metrics must not be computed from back-filled rows.

All 104 rows in the live conviction_history were written in a one-second burst on
2026-05-06 carrying dates spread across 2024, and realized_return_1m is filled for every
one of them -- so the one-month Sharpe and hit rate the calibration endpoints published
were computed from invented numbers. api/routers/fund.py:847 already excludes exactly this
shape for recession forecasts; this applies the same rule here.
"""
from datetime import datetime

import pytest

from api.services.conviction_calibration import conviction_calibrator as v
from api.core.clock import utcnow

_COMPONENTS = {
    "regime_confidence": 0.5, "recession_agreement": 0.5, "signal_dispersion": 0.5,
    "momentum_confirmation": 0.5, "volatility_stability": 0.5,
}


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    """Keep every read and write off the live database/macro_platform.db."""
    import database.db as d
    monkeypatch.setattr(d, "DB_PATH", tmp_path / "conv.db")
    yield d


def _log(date, realized=0.01):
    v.log_conviction(date=date, conviction_score=0.5, components=_COMPONENTS,
                     risk_budget=0.5, forecast_horizon="1M")
    assert v.update_realized_return(date, realized, "1M")


def test_backfilled_rows_are_excluded_by_default():
    """recorded_at is today, date is 2024 -- the burst shape."""
    _log("2024-01-15")
    _log("2024-02-15")
    assert len(v.get_conviction_history(genuine_only=False)) == 2
    assert v.get_conviction_history().empty


def test_a_conviction_logged_on_its_own_day_is_kept():
    today = utcnow().strftime("%Y-%m-%d")
    _log(today)
    df = v.get_conviction_history()
    assert len(df) == 1
    assert df.iloc[0]["date"] == today


def test_genuine_and_backfilled_are_separated_not_all_or_nothing():
    today = utcnow().strftime("%Y-%m-%d")
    _log("2024-01-15")
    _log(today)
    assert len(v.get_conviction_history(genuine_only=False)) == 2
    assert len(v.get_conviction_history()) == 1


def test_no_statistics_are_published_from_backfilled_rows_alone():
    """The load-bearing case: 34 back-filled rows used to yield a LOW bucket with
    sharpe_ratio -0.9569 and hit_rate 0.1765, presented as measured calibration."""
    for month in range(1, 13):
        _log(f"2024-{month:02d}-15", realized=0.01 * month)
    assert len(v.get_conviction_history(genuine_only=False)) == 12
    assert v.compute_conviction_buckets("1M") == []


def test_date_range_filters_still_apply_on_top_of_the_genuine_rule():
    today = utcnow().strftime("%Y-%m-%d")
    _log(today)
    assert len(v.get_conviction_history(start_date=today)) == 1
    assert v.get_conviction_history(start_date="2030-01-01").empty
