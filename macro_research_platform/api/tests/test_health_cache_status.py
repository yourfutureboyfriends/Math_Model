"""/api/health/cache must be able to say the cache is unusable.

health_cache returned a literal "healthy" while its own payload carried is_fresh and
stale_entries, so the endpoint could not report a problem, and health_overall -- which
aggregates the data, provider and cache statuses -- had a constant for its cache leg.
health_data in the same file already graded its status on the state it collected; this
follows that pattern rather than inventing one.
"""
import asyncio
from datetime import datetime, timedelta

import pytest

import api.diagnostics as diag
from api.normalization.prices import normalize_prices
from api.providers.yahoo_provider import PriceRecord
from api.core.clock import utcnow


@pytest.fixture(autouse=True)
def repo(monkeypatch):
    """Isolate the market_repository singleton, which lives for the whole pytest process."""
    from api.repository.market_repository import market_repository
    monkeypatch.setattr(market_repository, "_cache", {})
    monkeypatch.setattr(market_repository, "_changes", {})
    monkeypatch.setattr(market_repository, "_last_update", None)
    return market_repository


def _fill(repo, symbols=("SPY", "QQQ"), age_seconds=0):
    """Cache prices through the real normalize -> validate -> store path."""
    stamped = utcnow() - timedelta(seconds=age_seconds)
    records = {s: PriceRecord(symbol=s, price=100.0 + i, timestamp=stamped)
               for i, s in enumerate(symbols)}
    errors = repo.update_prices(normalize_prices(records))
    assert not errors, errors


def _cache_status():
    return asyncio.run(diag.health_cache())


def test_a_fresh_populated_cache_is_healthy(repo):
    _fill(repo)
    out = _cache_status()
    assert out["status"] == "healthy"
    market = out["caches"]["market_prices"]
    assert market["is_fresh"] is True and market["keys"] == 2
    assert market["stale_entries"] == 0


def test_a_cache_that_was_never_filled_is_degraded():
    """is_fresh() is False when nothing has been fetched, and an empty cache is not
    healthy whatever the key count says."""
    out = _cache_status()
    assert out["status"] == "degraded"
    assert out["caches"]["market_prices"]["keys"] == 0
    assert out["caches"]["market_prices"]["is_fresh"] is False


def test_a_stale_cache_is_degraded_even_though_it_holds_prices(repo, monkeypatch):
    _fill(repo)
    monkeypatch.setattr(repo, "_last_update", utcnow() - timedelta(minutes=10))
    out = _cache_status()
    assert out["status"] == "degraded"
    assert out["caches"]["market_prices"]["keys"] == 2, "the prices are still there"
    assert out["caches"]["market_prices"]["is_fresh"] is False


def test_stale_entries_degrade_a_cache_that_refreshed_on_time(repo):
    """Entry timestamps are graded separately from the last refresh: a refresh that
    re-stored two ten-minute-old quotes is current about nothing."""
    _fill(repo, age_seconds=600)
    out = _cache_status()
    assert out["caches"]["market_prices"]["is_fresh"] is True
    assert out["caches"]["market_prices"]["stale_entries"] == 2
    assert out["status"] == "degraded"


def test_the_overall_rollup_carries_the_cache_leg(repo, monkeypatch):
    _fill(repo)
    monkeypatch.setattr(repo, "_last_update", utcnow() - timedelta(minutes=10))

    async def healthy():
        return {"status": "healthy"}

    monkeypatch.setattr(diag, "health_data", healthy)
    monkeypatch.setattr(diag, "health_providers", healthy)

    overall = asyncio.run(diag.health_overall())
    assert overall["checks"]["cache"] == "degraded"
    assert overall["status"] == "degraded"


def test_the_overall_rollup_is_healthy_when_every_leg_is(repo, monkeypatch):
    _fill(repo)

    async def healthy():
        return {"status": "healthy"}

    monkeypatch.setattr(diag, "health_data", healthy)
    monkeypatch.setattr(diag, "health_providers", healthy)

    overall = asyncio.run(diag.health_overall())
    assert overall["checks"]["cache"] == "healthy"
    assert overall["status"] == "healthy"
