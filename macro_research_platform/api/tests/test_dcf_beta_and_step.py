"""DCF review (2026-11-28): a large company's beta averages the industry's with its own, and a one-year fall in
next year's consensus (a business sold) is applied once rather than faded as a trend."""
import pytest

from api.marketdata import dcf
from api.tests.test_dcf_refinements import base


def test_blend_beta_for_large_caps_only():
    assert dcf.blend_beta(1.34, 1.06, 3.5e12) == pytest.approx(1.20)          # Apple: averaged
    assert dcf.blend_beta(1.51, 1.83, 3.6e12) == pytest.approx(1.67)          # works both ways
    assert dcf.blend_beta(1.34, 1.06, 2e9) == 1.34                             # small: the regression is too noisy
    assert dcf.blend_beta(1.34, None, 3.5e12) == 1.34
    assert dcf.blend_beta(1.34, 1.06, None) == 1.34


def test_a_one_year_fall_is_a_step_not_a_trend():
    inp = base(growth=0.04, growth_y1=0.05, growth_step_y2=-0.03)
    v = dcf.value(inp)
    g = [r["growth"] for r in v["projection"][:4]]
    assert g[0] == pytest.approx(0.05) and g[1] == pytest.approx(-0.03) and g[2] == pytest.approx(0.04)
    assert v["assumptions"]["growth_step_y2"] == -0.03
    faded = dcf.value(base(growth=-0.03, growth_y1=0.05))                      # the old reading: −3% fading slowly
    assert v["per_share"] > faded["per_share"]
    by_hand = dcf.value(inp, growth=0.02)                                      # a hand-set growth rate overrides the step
    assert by_hand["projection"][1]["growth"] == pytest.approx(0.02) and by_hand["assumptions"]["growth_step_y2"] is None


def test_long_run_tax_is_the_effective_rate_within_the_floor_and_the_marginal_rate():
    assert dcf.terminal_tax({"tax_marginal": 0.256, "tax_effective": 0.19}) == 0.19
    assert dcf.terminal_tax({"tax_marginal": 0.256, "tax_effective": 0.08}) == dcf.TAX_FLOOR_TERMINAL   # 15% global minimum
    assert dcf.terminal_tax({"tax_marginal": 0.256, "tax_effective": 0.31}) == 0.256                   # never above marginal
    assert dcf.terminal_tax({"tax_marginal": 0.256, "tax_effective": None}) == 0.256


def test_defaults_are_the_reviewed_ones():
    assert dcf.ERP_BASIS == "implied" and dcf.VALUATION_METHOD == "two_stage"
