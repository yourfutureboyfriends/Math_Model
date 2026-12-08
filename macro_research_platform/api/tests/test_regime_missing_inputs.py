"""An absent curve or credit series must not read as a genuine "Neutral".

`get_regime_data` mapped missing z-scores through `_val`, which returned 0.0, and `_dir` then
labelled 0.0 "Neutral" with a neutral tone — visually identical to a real dead-centre reading, and
contradicting this module's own "Data honesty" contract that values are never fabricated.
`_z()` returns an empty Series whenever the panel lacks the column, and `rolling(36,
min_periods=24)` leaves NaN regardless, so this is reachable on any FRED rate-limit.

The same 0.0 flowed into `forecast_tracker.log_regime_forecast` through `scores.get(..., 0.0)`,
recording a fabricated score against a real prediction.
"""
import numpy as np
import pandas as pd
import pytest

from api import regime_data as rd


def _frame(*, curve, credit, months=30, g_z=0.5, i_z=0.1):
    """A monthly regime history shaped like _monthly_regime_frame's output."""
    idx = pd.date_range("2020-01-31", periods=months, freq="ME")
    return pd.DataFrame(
        {
            "regime": ["Goldilocks"] * months,
            "confidence": [0.8] * months,
            "g_z": [g_z] * months,
            "i_z": [i_z] * months,
            "curve_z": curve,
            "credit_z": credit,
        },
        index=idx,
    )


@pytest.fixture
def regime(monkeypatch):
    logged = {}

    class _Tracker:
        def log_regime_forecast(self, **kw):
            logged.update(kw)
            return 1

    monkeypatch.setattr(rd, "forecast_tracker", _Tracker())

    def _run(frame):
        monkeypatch.setattr(rd, "_monthly_regime_frame", lambda: frame)
        return rd.get_regime_data(), logged

    return _run


def _impact(data, factor):
    return next(i for i in data.interpretations if i["factor"] == factor)


def test_present_z_scores_still_read_directionally(regime):
    data, _ = regime(_frame(curve=[0.5] * 30, credit=[0.5] * 30))
    assert _impact(data, "Liquidity")["impact"] == "Easing"          # steeper curve = easier
    assert _impact(data, "Liquidity")["color"] == "success"
    assert _impact(data, "Risk")["impact"] == "Risk-Off"             # wider spreads = risk-off
    assert _impact(data, "Risk")["color"] == "danger"


def test_missing_z_scores_report_unavailable_not_neutral(regime):
    nan = [np.nan] * 30
    data, _ = regime(_frame(curve=nan, credit=nan))
    assert _impact(data, "Liquidity")["impact"] == "Unavailable"
    assert _impact(data, "Risk")["impact"] == "Unavailable"
    # the point of the fix: absent must be distinguishable from dead-centre
    assert _impact(data, "Liquidity")["impact"] != "Neutral"


def test_a_genuine_zero_still_reads_neutral(regime):
    # Guards against the fix collapsing every reading into "Unavailable".
    data, _ = regime(_frame(curve=[0.0] * 30, credit=[0.0] * 30))
    assert _impact(data, "Liquidity")["impact"] == "Neutral"
    assert _impact(data, "Risk")["impact"] == "Neutral"


def test_one_missing_series_does_not_take_the_other_with_it(regime):
    data, _ = regime(_frame(curve=[0.5] * 30, credit=[np.nan] * 30))
    assert _impact(data, "Liquidity")["impact"] == "Easing"
    assert _impact(data, "Risk")["impact"] == "Unavailable"


def test_forecast_is_logged_with_real_scores(regime):
    _, logged = regime(_frame(curve=[0.5] * 30, credit=[0.5] * 30, g_z=0.7, i_z=0.3))
    assert logged["growth_score"] == pytest.approx(0.7)
    assert logged["inflation_score"] == pytest.approx(0.3)


def test_forecast_is_not_logged_when_its_inputs_are_missing(regime):
    frame = _frame(curve=[0.5] * 30, credit=[0.5] * 30)
    frame["g_z"] = np.nan
    _, logged = regime(frame)
    assert logged == {}, "a forecast built on a missing score must not be recorded as 0.0"


# ── The fallback z-score helper is held to the same contract ─────────────────
# _compute_regime_scores has no live caller today; it is the documented fallback for when the
# src/ feature pipeline is unavailable. It used to return 0.0 for every absent series, which
# would have reintroduced exactly the bug above the moment anything wired it up.
@pytest.fixture
def fallback_scores(monkeypatch):
    monkeypatch.setattr(rd, "_FEATURES_OK", False)

    def _run(frame):
        return rd._compute_regime_scores(frame)

    return _run


def test_fallback_scores_an_absent_series_as_none_not_zero(fallback_scores):
    idx = pd.date_range("2000-01-31", periods=60, freq="ME")
    rng = np.random.default_rng(0)
    scores = fallback_scores(pd.DataFrame({"us_cpi": rng.normal(3.0, 0.5, 60)}, index=idx))
    assert scores["inflation"] is not None, "a present, long-enough series must still score"
    assert scores["growth"] is None
    assert scores["liquidity"] is None
    assert scores["risk"] is None


def test_fallback_scores_on_an_empty_panel_are_all_none(fallback_scores):
    idx = pd.date_range("2000-01-31", periods=60, freq="ME")
    assert fallback_scores(pd.DataFrame(index=idx)) == {
        "growth": None, "inflation": None, "liquidity": None, "risk": None}


def test_fallback_scores_a_too_short_series_as_unavailable(fallback_scores):
    # Under 6 observations cannot be z-scored. That is absence, not a dead-centre reading.
    idx = pd.date_range("2000-01-31", periods=3, freq="ME")
    assert fallback_scores(pd.DataFrame({"us_cpi": [3.0, 3.1, 3.2]}, index=idx))["inflation"] is None


def test_fallback_scores_still_invert_risk_polarity(fallback_scores):
    # VIX enters the risk score inverted, so a rising VIX must push risk negative.
    idx = pd.date_range("2000-01-31", periods=60, freq="ME")
    rising = fallback_scores(pd.DataFrame({"vix": np.linspace(12.0, 40.0, 60)}, index=idx))["risk"]
    falling = fallback_scores(pd.DataFrame({"vix": np.linspace(40.0, 12.0, 60)}, index=idx))["risk"]
    assert rising < 0 < falling
