"""The model scorecard must keep its blocking queries off the event loop.

model_scorecard is mounted (api/main.py:1021) and every other blocking call in it goes
through the module's own `_thread` helper -- the regime frame and the FRED fetch both do.
The recession leg was the exception: it opened SQLite and ran two queries inline in the
coroutine, holding the loop for the duration on an endpoint the desk polls.
"""
import asyncio
import sqlite3
import threading
from types import SimpleNamespace

import pytest

import api.routers.fund as fund


@pytest.fixture
def scratch_db(tmp_path, monkeypatch):
    """Point the scorecard at a scratch database instead of the live research one.

    Four rows, only the first of which is a genuine forecast: the second was recorded
    on a different day from the date it claims (back-filled hindsight), the third carries
    no "model" field, and the fourth is a 6-month horizon the query does not ask for.
    """
    import database.db as d

    path = tmp_path / "scorecard.db"
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE recession_forecast_history (
        date TEXT, horizon TEXT, blended_prob REAL, recorded_at TEXT, metadata TEXT)""")
    conn.executemany(
        "INSERT INTO recession_forecast_history "
        "(date, horizon, blended_prob, recorded_at, metadata) VALUES (?, ?, ?, ?, ?)",
        [
            ("2024-01-01", "12M", 0.25, "2024-01-01T09:00:00", '{"model": "hmm"}'),
            ("2024-02-01", "12M", 0.30, "2023-01-05T09:00:00", '{"model": "hmm"}'),
            ("2024-03-01", "12M", 0.35, "2024-03-01T09:00:00", '{"legacy": true}'),
            ("2024-04-01", "6M", 0.40, "2024-04-01T09:00:00", '{"model": "hmm"}'),
        ],
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(d, "DB_PATH", path)
    return path


@pytest.fixture
def quiet_handler(monkeypatch):
    """Stub the two legs this test is not about, so it neither imports api.main nor
    reaches FRED. The recession leg's own scoring function is left real."""
    import api.handlers.macro_inputs as mi

    def boom(*a, **kw):
        raise RuntimeError("stubbed for test")

    monkeypatch.setattr(fund.regime_data, "_monthly_regime_frame", boom)
    monkeypatch.setattr(fund, "_m", boom)
    monkeypatch.setattr(mi, "_fred", lambda: SimpleNamespace(
        fetch_series=lambda *a, **kw: SimpleNamespace(data=[])))


def test_the_recession_queries_run_off_the_event_loop(scratch_db, quiet_handler, monkeypatch):
    loop_thread = threading.get_ident()
    connect_threads = []
    real_connect = sqlite3.connect

    def spy(path, *a, **kw):
        connect_threads.append(threading.get_ident())
        return real_connect(path, *a, **kw)

    monkeypatch.setattr(sqlite3, "connect", spy)

    asyncio.run(fund.model_scorecard())

    assert connect_threads, "the recession leg never reached the database"
    assert loop_thread not in connect_threads, (
        "sqlite3.connect ran on the event loop thread, blocking every other request "
        "for as long as the query took"
    )


def test_only_same_day_model_logged_forecasts_are_scored(scratch_db, quiet_handler):
    out = asyncio.run(fund.model_scorecard())
    recession = out["recession"]
    assert "available" not in recession, recession
    assert recession["logged_forecasts"] == 1
    assert recession["excluded_non_genuine"] == 2, "of three 12M rows, two are not genuine"


def test_a_failure_in_the_recession_leg_is_reported_not_swallowed(scratch_db, monkeypatch):
    """The leg's blanket except is the only thing that can surface a failure here, so
    confirm it reports one rather than presenting a score computed from nothing."""
    import api.handlers.macro_inputs as mi

    def boom(*a, **kw):
        raise RuntimeError("stubbed for test")

    monkeypatch.setattr(fund.regime_data, "_monthly_regime_frame", boom)
    monkeypatch.setattr(fund, "_m", boom)
    monkeypatch.setattr(mi, "_fred", boom)

    out = asyncio.run(fund.model_scorecard())
    assert out["recession"]["available"] is False
    assert "stubbed for test" in out["recession"]["reason"]
