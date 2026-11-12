"""convert_currency must agree with the FX convention its own module documents.

Both lookups were inverted: the reverse-named pair multiplied and the direct pair
divided. Against the convention normalize_fx_rate and FX_RANGES use -- pair is base+quote,
value is units of quote per one base -- 100 EUR at EURUSD=1.08 returned 92.59 instead of
108.0, and 100 USD at USDJPY=150 returned 0.667 instead of 15000. The function had no
caller, so nothing ever observed it; wiring it into a trade record would have inverted
every converted amount.
"""
import pytest

from api.normalization.fx import FX_RANGES, convert_currency, normalize_fx_rate


def test_direct_pair_multiplies():
    assert convert_currency(100.0, "EUR", "USD", {"EURUSD": 1.08}) == pytest.approx(108.0)


def test_reverse_pair_divides():
    assert convert_currency(15000.0, "JPY", "USD", {"USDJPY": 150.0}) == pytest.approx(100.0)


def test_same_currency_is_the_identity_and_needs_no_rate():
    assert convert_currency(123.45, "USD", "USD", {}) == 123.45


def test_a_missing_rate_returns_none_rather_than_guessing():
    assert convert_currency(100.0, "EUR", "JPY", {"EURUSD": 1.08}) is None
    assert convert_currency(100.0, "EUR", "USD", {}) is None


def test_no_triangulation_through_a_third_currency():
    """Both legs exist but the function only looks up the pair and its reverse. Returning
    a triangulated number here would be a second, undocumented conversion rule."""
    rates = {"EURUSD": 1.08, "USDJPY": 150.0}
    assert convert_currency(100.0, "EUR", "JPY", rates) is None


@pytest.mark.parametrize("pair", sorted(FX_RANGES))
def test_every_documented_pair_round_trips(pair):
    """The real invariant: converting base -> quote -> base returns what it started with,
    for every pair the module publishes a band for, at the band midpoint."""
    lo, hi = FX_RANGES[pair]
    rate = (lo + hi) / 2
    base, quote = pair[:3], pair[3:]

    assert normalize_fx_rate(pair, rate)["base"] == base, "the convention these tests assume"
    there = convert_currency(1000.0, base, quote, {pair: rate})
    assert there == pytest.approx(1000.0 * rate)
    assert convert_currency(there, quote, base, {pair: rate}) == pytest.approx(1000.0)


def test_a_zero_rate_is_not_used_as_a_divisor():
    assert convert_currency(100.0, "JPY", "USD", {"USDJPY": 0.0}) is None
