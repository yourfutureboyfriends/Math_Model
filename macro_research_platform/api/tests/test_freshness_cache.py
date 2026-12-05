"""Freshness report: never block a request on a cold FRED check when a recent report exists."""
import time

import pytest

from api import data_freshness as dfr


@pytest.fixture
def env(tmp_path, monkeypatch):
    calls = []

    def compute(today=None):
        calls.append(today)
        time.sleep(0.3)
        res = {"available": True, "unknown": 0, "total": 1, "tag": f"fresh{len(calls)}"}
        if today is None:
            dfr._FRESHNESS_CACHE.update(data=res, ts=time.time())
        return res
    monkeypatch.setattr(dfr, "_FRESHNESS_SNAPSHOT", tmp_path / "freshness.json")
    monkeypatch.setattr(dfr, "_FRESHNESS_CACHE", {"data": None, "ts": 0.0})
    monkeypatch.setattr(dfr, "_FRESHNESS_REFRESH", {"thread": None})
    monkeypatch.setattr(dfr, "_compute_live_freshness", compute)
    return calls


def _join():
    t = dfr._FRESHNESS_REFRESH["thread"]
    if t:
        t.join(5)


def test_cold_start_serves_disk_report_then_refreshes(env):
    dfr._save_freshness_snapshot({"tag": "disk"}, time.time() - 3600)
    t0 = time.perf_counter()
    assert dfr.get_live_freshness()["tag"] == "disk"
    assert time.perf_counter() - t0 < 0.1
    _join()
    assert dfr.get_live_freshness()["tag"] == "fresh1" and len(env) == 1


def test_expired_cache_returns_at_once_with_one_refresh(env):
    dfr._FRESHNESS_CACHE.update(data={"tag": "old"}, ts=time.time() - 400)
    assert [dfr.get_live_freshness()["tag"] for _ in range(3)] == ["old"] * 3
    _join()
    assert len(env) == 1


def test_force_and_today_compute_inline(env):
    assert dfr.get_live_freshness(force=True)["tag"] == "fresh1"
    assert dfr.get_live_freshness(today="2026-01-01")["tag"] == "fresh2"


def test_nothing_cached_computes_inline(env):
    assert dfr.get_live_freshness()["tag"] == "fresh1"


def test_a_blank_yoy_for_a_released_month_grades_on_the_release(monkeypatch):
    """October 2025 CPI was never published, so FRED's y/y for October 2026 is blank although the release is out: the
    series is current (graded on the index's date), shows September's y/y with its own date, and says why."""
    from datetime import date
    from api import release_calendar as rc
    from api.providers import fred_provider

    class Obs:
        def __init__(self, d, v):
            self.date, self.value = d, v

    latest = {"CPIAUCSL_PC1": Obs("2026-09-01", 3.717), "CPIAUCSL": Obs("2026-10-01", 337.476)}

    class FakeFred:
        api_key = None

        def fetch_latest(self, sid, limit=10):
            return latest.get(sid, Obs("2026-11-28", 1.0))
    cpi = next(s for s in rc.SERIES if s.series_id == "CPIAUCSL")
    monkeypatch.setattr(rc, "SERIES", [cpi])
    monkeypatch.setattr(fred_provider, "FREDProvider", FakeFred)
    row = dfr._compute_live_freshness(today=date(2026, 12, 5))["series"][0]
    assert row["state"] == "CURRENT" and row["last_observation_date"] == "2026-10-01"
    assert row["value_date"] == "2026-09-01" and row["latest_value"] == 3.717
    assert "October 2025 CPI was never published" in row["note"] and "Sep 2026" in row["note"]
    latest["CPIAUCSL_PC1"] = Obs("2026-10-01", 3.9)                    # once computable, no note
    row = dfr._compute_live_freshness(today=date(2026, 12, 5))["series"][0]
    assert "note" not in row and row["last_observation_date"] == "2026-10-01"
