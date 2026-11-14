"""Independent checks of the historical VaR / CVaR convention (hand-computed fixtures).

Convention under test: simple daily returns, 1-day, 95%. k = floor(5% * n), min 1.
VaR = -(k-th worst return), CVaR = -(mean of the k worst). Positive = loss; negative means
even the tail days were gains and must not be described as a loss.
"""
import math

import pytest

from api.calculations.risk_analytics import performance_stats, tail_risk


def test_mixed_sample_hand_computed():
    # 40 returns -> k = floor(2.0) = 2. Worst two: -0.05, -0.03.
    r = [0.01] * 30 + [0.002] * 6 + [-0.01, -0.02, -0.03, -0.05]
    t = tail_risk(r)
    assert t["tail_count"] == 2
    assert t["quantile_return"] == pytest.approx(-0.03)
    assert t["var"] == pytest.approx(0.03)
    assert t["cvar"] == pytest.approx(0.04)          # (0.05 + 0.03) / 2
    assert t["cvar"] >= t["var"]


def test_quantile_direction_uses_the_lower_tail():
    # The best days must not leak into the tail.
    r = [0.10, 0.09, 0.08] + [0.0] * 17          # n=20 -> k=1, worst = 0.0
    t = tail_risk(r)
    assert t["quantile_return"] == 0.0 and t["var"] == 0.0


def test_all_positive_sample_is_not_reported_as_a_loss():
    r = [0.001 * (i + 1) for i in range(40)]     # 0.001 .. 0.040, k = 2
    t = tail_risk(r)
    assert t["quantile_return"] == pytest.approx(0.002)
    assert t["var"] == pytest.approx(-0.002)       # negative: a gain, not clamped to 0
    assert t["cvar"] == pytest.approx(-0.0015)
    p = performance_stats(r)
    assert p["var95"] < 0 and p["var95Return"] > 0


def test_ties_in_the_tail():
    r = [-0.02] * 5 + [0.01] * 95                 # n=100, k=5, all five worst tie
    t = tail_risk(r)
    assert t["tail_count"] == 5
    assert t["var"] == pytest.approx(0.02) and t["cvar"] == pytest.approx(0.02)


def test_small_sample_uses_the_worst_day_and_short_history_is_unavailable():
    r = [0.01] * 19 + [-0.04]                    # n=20 -> k=1
    p = performance_stats(r)
    assert p["varTailObservations"] == 1
    assert p["var95"] == pytest.approx(0.04) and p["cvar95"] == pytest.approx(0.04)
    short = performance_stats(r[:19])
    assert short["available"] is False and "needs at least 20" in short["reason"]
    assert "var95" not in short


def test_missing_observations_are_dropped_not_zero_filled():
    base = [0.01] * 36 + [-0.01, -0.02, -0.03, -0.05]
    holes = base + [float("nan"), None]
    p = performance_stats(holes)
    assert p["observations"] == 40 and p["droppedObservations"] == 2
    assert p["var95"] == pytest.approx(0.03)     # a zero-filled hole would not change this,
    # but would change the mean/vol; check it did not
    assert p["annualVolatility"] == performance_stats(base)["annualVolatility"]


def test_benchmark_alignment_survives_a_dropped_day():
    port = [0.01, -0.02, 0.015, -0.005, 0.01] * 8
    bench = [0.008, -0.01, 0.01, -0.004, 0.006] * 8
    port2, bench2 = port + [0.01], bench + [math.nan]
    a, b = performance_stats(port, bench), performance_stats(port2, bench2)
    assert b["observations"] == 40 and a["betaVsSpy"] == b["betaVsSpy"]


def test_units_are_fractions_and_method_is_stated():
    p = performance_stats([0.01] * 38 + [-0.012, -0.03])
    assert 0 < p["var95"] < 1                      # a fraction (0.012), not 1.2 (percent)
    assert "1-day" in p["varMethod"] and "95%" in p["varMethod"]


def test_full_risk_schema_accepts_an_unavailable_sample():
    from api.schemas.models import FullRiskData
    m = FullRiskData(status="Measured from 5 daily returns", drawdown={}, riskAdjustedReturns={},
                     correlation={})
    assert m.var95 is None and m.sharpe is None
