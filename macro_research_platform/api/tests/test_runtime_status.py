"""The system-health surface must be able to report a problem.

Four defects, all of which made "healthy" the only reachable answer:

* get_data_freshness_status called get_freshness_summary() with no arguments, but that
  function requires the list of statuses to summarise, so it raised TypeError on every
  call -- and the except branch returned valid: True anyway, logged at debug.
* refresh_coordinator.is_healthy had no caller, and returned True on an empty status
  dict, so it reported healthy precisely when it had no evidence.
* get_system_health collected freshness and provider state into `components` and then
  ignored both; only the cache could ever move `status` off "healthy".
* get_cache_status imported a `price_cache` singleton and a `get_cache_info()` method
  that exist nowhere, so it raised ImportError on every call and returned a hardcoded
  inventory of three caches -- market_data, indicators, signals -- each valid and zero
  seconds old. The one component allowed to degrade the verdict therefore could not.
"""
from datetime import datetime, timedelta

import pytest

from api.services import runtime_status as rs
from api.services.refresh_coordinator import ProviderState, ProviderStatus


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    """Keep every read and write off the live database/macro_platform.db."""
    import database.db as d
    monkeypatch.setattr(d, "DB_PATH", tmp_path / "health.db")
    yield d


@pytest.fixture(autouse=True)
def repo(monkeypatch):
    """Isolate the market_repository singleton, which otherwise lives for the whole
    pytest process and would leak another module's prices into these verdicts."""
    from api.repository.market_repository import market_repository
    monkeypatch.setattr(market_repository, "_cache", {})
    monkeypatch.setattr(market_repository, "_changes", {})
    monkeypatch.setattr(market_repository, "_last_update", None)
    return market_repository


def _fill(repo, symbols=("SPY", "QQQ"), age_seconds=0):
    """Cache prices through the real normalize -> validate -> store path, so the entry
    shape is the one refresh_coordinator produces rather than one invented here."""
    from api.normalization.prices import normalize_prices
    from api.providers.yahoo_provider import PriceRecord

    stamped = datetime.utcnow() - timedelta(seconds=age_seconds)
    records = {s: PriceRecord(symbol=s, price=100.0 + i, timestamp=stamped)
               for i, s in enumerate(symbols)}
    errors = repo.update_prices(normalize_prices(records))
    assert not errors, errors


def _fresh(total=12, fresh=12, stale=0, unknown=0, available=True, **extra):
    base = {
        "available": available,
        "series": [], "categories": {},
        "fresh": fresh, "stale": stale, "unknown": unknown, "total": total,
        "score_pct": round(100 * fresh / (total - unknown)) if total - unknown else None,
        "checked_at": "2026-11-12T12:00:00",
    }
    base.update(extra)
    return base


@pytest.fixture
def live_freshness(monkeypatch):
    """Patch the release-calendar freshness call the status now uses."""
    import api.data_freshness as df

    def _set(result):
        monkeypatch.setattr(df, "get_live_freshness", lambda **kw: result)
    return _set


def test_all_fresh_reports_valid_with_counts(live_freshness):
    live_freshness(_fresh())
    status = rs.get_data_freshness_status()
    assert status["valid"] is True
    assert (status["fresh"], status["stale"], status["total"]) == (12, 0, 12)
    assert status["score_pct"] == 100
    assert "error" not in status and status.get("freshness") != "unavailable"


def test_any_stale_series_invalidates_freshness(live_freshness):
    live_freshness(_fresh(fresh=9, stale=3))
    status = rs.get_data_freshness_status()
    assert status["valid"] is False and status["stale"] == 3


def test_a_check_where_nothing_was_graded_is_not_a_pass(live_freshness):
    """FRED answering nothing leaves every series UNKNOWN: fresh=0, stale=0. Counting
    that as valid would report a blacked-out data source as clean."""
    live_freshness(_fresh(fresh=0, stale=0, unknown=12, score_pct=None))
    status = rs.get_data_freshness_status()
    assert status["valid"] is False and status["unknown"] == 12


def test_an_unavailable_feed_reports_invalid_with_the_reason(live_freshness):
    live_freshness({"available": False, "reason": "FRED provider unavailable: no key",
                    "series": []})
    status = rs.get_data_freshness_status()
    assert status["valid"] is False
    assert status["freshness"] == "unavailable"
    assert "no key" in status["reason"]


def test_a_raising_freshness_check_does_not_claim_valid(live_freshness):
    """The old except branch returned valid: True -- the defect that hid the TypeError."""
    import api.data_freshness as df
    live_freshness(_fresh())

    def boom(**kw):
        raise TypeError("get_freshness_summary() missing 1 required positional argument")

    with pytest.MonkeyPatch.context() as m:
        m.setattr(df, "get_live_freshness", boom)
        status = rs.get_data_freshness_status()
    assert status["valid"] is False
    assert "missing 1 required positional argument" in status["error"]


def test_is_healthy_needs_evidence():
    from api.services.refresh_coordinator import RefreshCoordinator

    c = RefreshCoordinator()
    assert c.is_healthy() is False, "no refresh has run, so nothing is known to be healthy"

    c._statuses["yahoo_finance"] = ProviderStatus(
        name="yahoo_finance", state=ProviderState.SUCCESS, is_stale=False)
    assert c.is_healthy() is True

    c._statuses["fred"] = ProviderStatus(
        name="fred", state=ProviderState.FAILED, is_stale=True)
    assert c.is_healthy() is False, "one failing provider is enough"


def test_provider_status_separates_cold_start_from_failure(monkeypatch):
    from api.services import refresh_coordinator as rc

    monkeypatch.setattr(rc.refresh_coordinator, "_statuses", {})
    cold = rs.get_provider_status()
    assert cold == {"refreshed": False, "healthy": False, "providers": {}}

    monkeypatch.setattr(rc.refresh_coordinator, "_statuses", {
        "yahoo_finance": ProviderStatus(name="yahoo_finance",
                                        state=ProviderState.SUCCESS, is_stale=False)})
    warm = rs.get_provider_status()
    assert warm["refreshed"] is True and warm["healthy"] is True


def test_system_health_degrades_on_stale_data(monkeypatch):
    monkeypatch.setattr(rs, "get_data_freshness_status",
                        lambda: {"valid": False, "stale": 3})
    monkeypatch.setattr(rs, "get_provider_status",
                        lambda: {"refreshed": True, "healthy": True, "providers": {}})
    assert rs.get_system_health()["status"] == "degraded"


def test_system_health_degrades_on_a_failing_provider(monkeypatch):
    monkeypatch.setattr(rs, "get_data_freshness_status", lambda: {"valid": True})
    monkeypatch.setattr(rs, "get_provider_status",
                        lambda: {"refreshed": True, "healthy": False, "providers": {}})
    assert rs.get_system_health()["status"] == "degraded"


def test_a_cold_start_is_not_an_outage(monkeypatch):
    """Nothing refreshed yet is normal for the first minute after startup, and must not
    read as a failure -- but it must not read as verified-healthy either."""
    monkeypatch.setattr(rs, "get_data_freshness_status", lambda: {"valid": True})
    monkeypatch.setattr(rs, "get_provider_status",
                        lambda: {"refreshed": False, "healthy": False, "providers": {}})
    health = rs.get_system_health()
    assert health["status"] == "healthy"
    assert health["components"]["providers"]["refreshed"] is False


def test_cache_status_reports_a_cache_that_was_never_filled():
    status = rs.get_cache_status()
    assert status["cache_type"] == "market_repository"
    assert status["refreshed"] is False
    assert status["valid"] is False
    assert status["symbols_cached"] == 0
    assert status["age_seconds"] is None and status["last_update"] is None
    # The fabricated inventory named three caches that exist nowhere in the backend.
    assert "caches" not in status
    assert "error" not in status


def test_cache_status_reads_the_repository_the_coordinator_fills(repo):
    _fill(repo)
    status = rs.get_cache_status()
    assert status["refreshed"] is True and status["valid"] is True
    assert status["symbols_cached"] == 2
    assert status["stale_symbols"] == 0
    assert 0 <= status["age_seconds"] < 60
    assert status["last_update"] is not None


def test_a_stale_cache_reports_invalid_and_counts_the_stale_symbols(repo, monkeypatch):
    _fill(repo, age_seconds=600)
    monkeypatch.setattr(repo, "_last_update", datetime.utcnow() - timedelta(minutes=10))
    status = rs.get_cache_status()
    assert status["refreshed"] is True
    assert status["valid"] is False, "is_fresh() grades at 120s; ten minutes is stale"
    assert status["stale_symbols"] == 2, "per-entry timestamps are ten minutes old too"
    assert status["age_seconds"] >= 600


def test_a_fresh_cache_holding_no_prices_is_not_valid(repo):
    """A refresh in which every price failed validation stamps the time and stores
    nothing. Calling that valid would report an empty cache as healthy."""
    repo._last_update = datetime.utcnow()
    status = rs.get_cache_status()
    assert status["refreshed"] is True
    assert status["valid"] is False
    assert status["symbols_cached"] == 0


def test_system_health_degrades_on_a_stale_cache(repo, monkeypatch):
    _fill(repo)
    monkeypatch.setattr(repo, "_last_update", datetime.utcnow() - timedelta(minutes=10))
    monkeypatch.setattr(rs, "get_data_freshness_status", lambda: {"valid": True})
    monkeypatch.setattr(rs, "get_provider_status",
                        lambda: {"refreshed": True, "healthy": True, "providers": {}})
    health = rs.get_system_health()
    assert health["status"] == "degraded"
    assert health["components"]["cache"]["valid"] is False


def test_an_unfilled_cache_leaves_the_system_healthy(monkeypatch):
    """Same cold-start rule the providers follow: nothing fetched yet is not an outage."""
    monkeypatch.setattr(rs, "get_data_freshness_status", lambda: {"valid": True})
    monkeypatch.setattr(rs, "get_provider_status",
                        lambda: {"refreshed": False, "healthy": False, "providers": {}})
    health = rs.get_system_health()
    assert health["status"] == "healthy"
    assert health["components"]["cache"]["refreshed"] is False
