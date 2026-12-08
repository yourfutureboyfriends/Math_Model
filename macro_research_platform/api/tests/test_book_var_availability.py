"""Book-level VaR: hand-calculated values, and inadequate data is unavailable — never a zero-risk estimate."""
import math

import numpy as np
import pytest

from api.calculations import var_model as vm


def test_historical_var_matches_a_hand_interpolated_percentile():
    # 20 P&L values; numpy's linear percentile at 5% sits at index 0.05 × 19 = 0.95 between the two worst:
    # −10 + 0.95 × (−5 − (−10)) = −5.25 → VaR 5.25 (a positive loss).
    pnl = [-10, -5] + [1.0] * 18
    assert vm.historical_var(pnl, 0.95) == pytest.approx(5.25)


def test_parametric_var_is_z_times_sample_sigma():
    pnl = [1.0, -1.0] * 10                                    # sample σ (ddof 1) = sqrt(20/19)
    assert vm.parametric_var(pnl, 0.95) == pytest.approx(round(1.6448536269514722 * math.sqrt(20 / 19), 2))


def test_an_all_gain_sample_is_a_zero_potential_loss_not_a_negative_number():
    assert vm.historical_var([1.0 + i for i in range(25)], 0.95) == 0.0      # documented floor for this measure


@pytest.mark.parametrize("n", [0, 1, 5, 19])
def test_too_little_data_is_none_everywhere(n):
    pnl = list(np.linspace(-1, 1, n))
    assert vm.historical_var(pnl) is None and vm.parametric_var(pnl) is None
    assert vm.expected_shortfall_hist(pnl) is None and vm.expected_shortfall_normal(pnl) is None
    assert vm.cornish_fisher_var(pnl) is None and vm.ewma_var(pnl) is None
    assert vm.scale_horizon(vm.historical_var(pnl), 10) is None
    assert vm.monte_carlo_var([100.0], np.zeros((n, 1))) is None


def test_the_route_reports_a_short_history_as_unavailable(monkeypatch):
    import asyncio
    from api.routers import book
    R = np.full((5, 1), 0.01)

    async def matrix(_book, raw_positions=None):
        return {"symbols": ["SPY"], "market_values": [1000.0], "R": R, "dates": [f"2026-11-0{i}" for i in range(1, 7)],
                "enriched": {"summary": {"gross_exposure": 1000.0}}}, None, None
    monkeypatch.setattr(book, "_position_return_matrix", matrix)
    out = asyncio.run(book.risk_var_v1(None))
    assert out["available"] is False and out["observations"] == 5 and "at least 20" in out["reason"]
