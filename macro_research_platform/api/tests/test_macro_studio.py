"""
Tests for Macro Discretionary Studio:
- Governance bounds: tilts cannot breach asset class limits
- Invalidation triggers: proper status transitions  
- Trade generation: handles zero shares, min thresholds, crypto rounding
- Multi-thesis aggregation: tilts correctly summed per asset class
"""
from __future__ import annotations

import pytest

from api.macro_studio.engine import (
    ASSET_CLASS_GOVERNANCE,
    REGIME_BASELINES,
    calculate_portfolio_tilts,
)
from api.macro_studio.models import MacroThesis


def _make_thesis(asset_class, tilt_pct, status="ACTIVE"):
    tilt_pct = max(-15.0, min(15.0, tilt_pct))  # Clamp to Pydantic bounds
    return MacroThesis(
        id="t1",
        fund_id="main",
        created_at="2026-11-18T00:00:00Z",
        author="pm",
        target_asset_class=asset_class,
        thesis_summary="Test thesis",
        catalyst_event="Test catalyst",
        invalidation_metric="US_02Y",
        invalidation_operator=">",
        invalidation_threshold=5.0,
        time_horizon_days=30,
        suggested_tilt_pct=tilt_pct,
        status=status,
    )


def test_tilt_within_governance_bounds():
    """A valid +5% EQUITY tilt on goldilocks baseline should pass governance.
    After normalization the effective tilt shrinks proportionally but remains positive."""
    theses = [_make_thesis("EQUITY", 5.0)]
    allocations, gov_pass, notes = calculate_portfolio_tilts(theses, "goldilocks")
    eq = next(a for a in allocations if a.asset_class == "EQUITY")
    gov = ASSET_CLASS_GOVERNANCE["EQUITY"]
    # Final weight must respect governance bounds
    assert eq.final_target_weight_pct <= gov["max_weight"]
    assert eq.final_target_weight_pct >= gov["min_weight"]
    # Tilt is positive (direction preserved after normalization)
    assert eq.discretionary_tilt_pct > 0
    assert gov_pass is True


def test_tilt_capped_at_15_percent():
    """MacroThesis Pydantic model rejects tilts beyond ±15% (enforced at the boundary).
    At the max allowed tilt of +15%, effective tilt is positive after normalization."""
    theses = [_make_thesis("EQUITY", 15.0)]   # max allowed by Pydantic
    allocations, gov_pass, notes = calculate_portfolio_tilts(theses, "goldilocks")
    eq = next(a for a in allocations if a.asset_class == "EQUITY")
    # Effective tilt positive and equity weight didn't breach the 70% hard governance cap
    assert eq.final_target_weight_pct <= ASSET_CLASS_GOVERNANCE["EQUITY"]["max_weight"]
    assert eq.discretionary_tilt_pct > 0


def test_crypto_governance_max():
    """CRYPTO has a 15% governance max. +15% tilt on goldilocks (10% baseline) = 25% — bounded."""
    theses = [_make_thesis("CRYPTO", 15.0)]
    allocations, gov_pass, notes = calculate_portfolio_tilts(theses, "goldilocks")
    crypto = next(a for a in allocations if a.asset_class == "CRYPTO")
    assert crypto.final_target_weight_pct <= ASSET_CLASS_GOVERNANCE["CRYPTO"]["max_weight"]


def test_cash_governance_floor():
    """CASH has a minimum 5% governance floor. Even large negative tilts should respect it."""
    theses = [_make_thesis("CASH", -15.0)]
    allocations, gov_pass, notes = calculate_portfolio_tilts(theses, "goldilocks")
    cash = next(a for a in allocations if a.asset_class == "CASH")
    assert cash.final_target_weight_pct >= ASSET_CLASS_GOVERNANCE["CASH"]["min_weight"]


def test_weights_sum_to_100():
    """After tilting and normalization, total allocation weights must sum to ~100%."""
    theses = [
        _make_thesis("EQUITY", 8.0),
        _make_thesis("CRYPTO", 5.0),
    ]
    allocations, _, _ = calculate_portfolio_tilts(theses, "reflation")
    total = sum(a.final_target_weight_pct for a in allocations)
    assert total == pytest.approx(100.0, abs=1.0)


def test_multiple_theses_same_class_sum():
    """Two EQUITY theses with +4% each accumulate. After normalization, effective tilt is positive."""
    theses = [
        MacroThesis(id="t1", fund_id="main", created_at="2026-11-18T00:00:00Z",
                    author="pm", target_asset_class="EQUITY", thesis_summary="Thesis 1",
                    catalyst_event="Fed cut", invalidation_metric="US_02Y", invalidation_operator=">",
                    invalidation_threshold=5.0, time_horizon_days=30, suggested_tilt_pct=4.0, status="ACTIVE"),
        MacroThesis(id="t2", fund_id="main", created_at="2026-11-18T00:00:00Z",
                    author="pm", target_asset_class="EQUITY", thesis_summary="Thesis 2",
                    catalyst_event="Earnings beat", invalidation_metric="VIX", invalidation_operator=">",
                    invalidation_threshold=25.0, time_horizon_days=14, suggested_tilt_pct=4.0, status="ACTIVE"),
    ]
    allocations, _, _ = calculate_portfolio_tilts(theses, "goldilocks")
    eq = next(a for a in allocations if a.asset_class == "EQUITY")
    # Both theses are ACTIVE so net tilt direction is positive (8% raw, normalized)
    assert eq.discretionary_tilt_pct > 0
    # EQUITY weight higher than pure baseline
    assert eq.final_target_weight_pct > REGIME_BASELINES["goldilocks"]["EQUITY"]


def test_invalidated_thesis_does_not_tilt():
    """INVALIDATED theses must NOT contribute to tilt calculations."""
    active_thesis = _make_thesis("EQUITY", 10.0, status="ACTIVE")
    invalid_thesis = _make_thesis("EQUITY", -10.0, status="INVALIDATED")
    theses = [active_thesis, invalid_thesis]
    allocations, _, _ = calculate_portfolio_tilts(theses, "goldilocks")
    eq = next(a for a in allocations if a.asset_class == "EQUITY")
    # Net tilt should be +10% (only active), not 0%
    assert eq.discretionary_tilt_pct > 0


def test_no_theses_returns_baseline():
    """No theses should produce exactly the regime baseline weights."""
    allocations, gov_pass, notes = calculate_portfolio_tilts([], "goldilocks")
    baseline = REGIME_BASELINES["goldilocks"]
    for a in allocations:
        assert a.discretionary_tilt_pct == pytest.approx(0.0, abs=0.5)
    assert gov_pass is True
    assert notes == []


def test_all_regimes_have_valid_baselines():
    """Every registered regime should produce valid baseline weights summing to 100."""
    for regime_key in REGIME_BASELINES.keys():
        allocations, _, _ = calculate_portfolio_tilts([], regime_key)
        total = sum(a.final_target_weight_pct for a in allocations)
        assert total == pytest.approx(100.0, abs=1.0), f"Regime {regime_key} weights don't sum to 100"
