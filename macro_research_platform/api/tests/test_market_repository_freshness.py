"""MarketRepository.is_fresh must grade against the TTL it was configured with.

The constructor took `cache_ttl_seconds` and stored it, and is_fresh() ignored it in
favour of a hardcoded 120. Both callers pass no argument, so the effective window was
always 120; the parameter was a switch that did nothing.
"""
from datetime import datetime, timedelta

import pytest

from api.normalization.prices import normalize_prices
from api.providers.yahoo_provider import PriceRecord
from api.core.clock import utcnow


@pytest.fixture
def repo(monkeypatch):
    """Isolate the market_repository singleton, which lives for the whole pytest process."""
    from api.repository.market_repository import market_repository
    monkeypatch.setattr(market_repository, "_cache", {})
    monkeypatch.setattr(market_repository, "_changes", {})
    monkeypatch.setattr(market_repository, "_last_update", None)
    return market_repository


def _fill(repo):
    stamped = utcnow()
    errors = repo.update_prices(normalize_prices(
        {"SPY": PriceRecord(symbol="SPY", price=100.0, timestamp=stamped)}))
    assert not errors, errors


def test_an_unfilled_cache_is_never_fresh(repo):
    assert repo.is_fresh() is False


def test_is_fresh_grades_against_the_configured_ttl(repo, monkeypatch):
    _fill(repo)
    monkeypatch.setattr(repo, "_last_update", utcnow() - timedelta(seconds=300))

    monkeypatch.setattr(repo, "_cache_ttl", 600)
    assert repo.is_fresh() is True, "300s old is inside a 600s TTL"

    monkeypatch.setattr(repo, "_cache_ttl", 120)
    assert repo.is_fresh() is False, "and outside the 120s default actually in force"

    monkeypatch.setattr(repo, "_cache_ttl", 0)
    assert repo.is_fresh() is False, "a zero TTL means nothing is ever fresh"


def test_an_explicit_max_age_still_overrides_the_configured_ttl(repo, monkeypatch):
    _fill(repo)
    monkeypatch.setattr(repo, "_last_update", utcnow() - timedelta(seconds=300))
    monkeypatch.setattr(repo, "_cache_ttl", 120)
    assert repo.is_fresh(max_age_seconds=600) is True
    assert repo.is_fresh(60) is False


def test_the_default_ttl_is_twice_the_refresh_interval():
    """The coordinator refreshes every 60 seconds (api/main.py:687); a window equal to
    the interval would read ordinary scheduling jitter as stale."""
    from api.repository.market_repository import MarketRepository
    assert MarketRepository.__init__.__defaults__ == (120,)
