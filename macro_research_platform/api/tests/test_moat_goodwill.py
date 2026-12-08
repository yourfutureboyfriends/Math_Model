"""Moat rating: an advantage paid away in acquisitions doesn't count (§89)."""
from api.marketdata import dcf


def _inp(ex, with_gw, cyclical=False):
    return {"roic_history": ex, "roic_history_with_goodwill": with_gw, "cyclical": cyclical}


def test_wide_needs_a_spread_with_goodwill_counted():
    franchise = _inp([0.49, 0.50, 0.48], [0.20, 0.19, 0.21])          # Coca-Cola-like
    telecom = _inp([0.45, 0.44, 0.60], [0.093, 0.09, 0.095])          # Verizon-like: great business, goodwill-heavy
    assert dcf.moat(franchise, 0.068)["rating"] == "wide"
    m = dcf.moat(telecom, 0.057)
    assert m["rating"] == "narrow" and "once goodwill counts" in m["basis"]


def test_narrow_needs_returns_above_cost_with_goodwill():
    acquirer = _inp([0.16, 0.15, 0.17], [0.068, 0.06, 0.07])          # Disney-like
    assert dcf.moat(acquirer, 0.080)["rating"] == "none"


def test_without_goodwill_history_the_rating_is_unchanged():
    assert dcf.moat(_inp([0.49, 0.50, 0.48], []), 0.068)["rating"] == "wide"
