"""The event logger must persist what it claims to, and report it by measurement.

get_logging_status used to return five hardcoded True values, and the module docstring
claimed logging "to the database" while three bodies carried a TODO where the write
belonged. Both are now pinned: the write has to land in event_log, and the status has to
report a count read back from it rather than an assertion.

Written without pytest-asyncio: it is not installed in this environment, and an unawaited
`async def` test is reported as a failure that looks like a skip. `asyncio.run` keeps the
coroutine test honest.
"""
import asyncio

import pytest

LOGGER_NAMES = {"forecast", "signal", "risk", "dashboard", "validation"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Keep every write off the live database/macro_platform.db."""
    import database.db as d
    monkeypatch.setattr(d, "DB_PATH", tmp_path / "events.db")
    yield d


def _rows(db):
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM event_log ORDER BY id")]


def test_logging_an_event_persists_a_row(db):
    from api.services import event_logger as el

    el.log_forecast_event("recession", {"probability": 0.6}, metadata={"handler": "risk_handler"})

    rows = _rows(db)
    assert len(rows) == 1
    row = rows[0]
    assert row["event_type"] == "recession"
    assert row["source"] == "risk_handler"
    assert row["occurrences"] == 1
    assert row["first_seen"] == row["last_seen"]
    assert "probability" in row["payload"]


def test_repeated_events_collapse_to_one_row_per_day(db):
    """These fire on every request; appending each one is how 1,850 identical rows happened."""
    from api.services import event_logger as el

    for _ in range(5):
        el.log_dashboard_event({"regime": {"current": "Reflation"}}, metadata={"handler": "dashboard_handler"})

    rows = _rows(db)
    assert len(rows) == 1, "one row per (event_type, source, day)"
    assert rows[0]["occurrences"] == 5, "the repetitions are counted, not stored"


def test_distinct_sources_do_not_collide(db):
    from api.services import event_logger as el

    el.log_signal_event("signal_stack", {"signal": "BUY"}, metadata={"handler": "signal_handler"})
    el.log_validation_event("risk_handler.get_recession_data", type("R", (), {"valid": False, "issues": ["x"]})())

    rows = _rows(db)
    assert {(r["event_type"], r["source"]) for r in rows} == {
        ("signal_stack", "signal_handler"), ("validation", "risk_handler.get_recession_data")}


def test_write_from_a_running_loop_is_offloaded_and_still_lands(db):
    """The handlers are async, so the write must not block the loop -- and must not be lost."""
    from api.services import event_logger as el

    async def caller():
        assert el._is_async_context() is True
        el.log_risk_event("risk_metrics", {"level": "elevated"}, metadata={"handler": "risk_handler"})

    asyncio.run(caller())          # joins the default executor before returning
    rows = _rows(db)
    assert [(r["event_type"], r["source"], r["occurrences"]) for r in rows] == [
        ("risk_metrics", "risk_handler", 1)]


def test_disabled_logging_writes_nothing(db, monkeypatch):
    from api.services import event_logger as el

    monkeypatch.setattr(el, "ENABLE_EVENT_LOGGING", False)
    el.log_forecast_event("recession", {"probability": 0.6})
    assert _rows(db) == []


def test_status_reports_a_count_read_back_from_the_table(db):
    from api.services import event_logger as el

    before = el.get_logging_status()
    assert before["persists_to_database"] is True and before["events_persisted"] == 0
    assert before["destination"] == "event_log"
    assert set(before["loggers_available"]) == LOGGER_NAMES

    el.log_forecast_event("gdp_nowcast", {"growth": 1.2})
    after = el.get_logging_status()
    assert after["events_persisted"] == 1, "the status must move when a write lands"


def test_availability_follows_the_feature_flag(db, monkeypatch):
    """A disabled logger must not report itself available."""
    from api.services import event_logger as el

    monkeypatch.setattr(el, "ENABLE_EVENT_LOGGING", False)
    off = el.get_logging_status()
    assert off["enabled"] is False
    assert off["loggers_available"] == dict.fromkeys(LOGGER_NAMES, False)

    monkeypatch.setattr(el, "ENABLE_EVENT_LOGGING", True)
    assert all(el.get_logging_status()["loggers_available"].values())


def test_a_missing_logger_is_reported_not_assumed(db, monkeypatch):
    from api.services import event_logger as el

    monkeypatch.setattr(el, "_LOGGERS", dict(el._LOGGERS, risk=None))
    available = el.get_logging_status()["loggers_available"]
    assert available["risk"] is False and available["signal"] is True


def test_an_unreadable_table_reports_no_persistence(db, monkeypatch):
    """A broken write path must show up, not keep claiming success."""
    from api.services import event_logger as el

    def boom(*a, **k):
        raise RuntimeError("no such table: event_log")

    monkeypatch.setattr(el, "get_db", boom)
    status = el.get_logging_status()
    assert status["persists_to_database"] is False and status["events_persisted"] is None


def test_runtime_status_carries_the_fields_through(db):
    """get_system_health and get_full_diagnostics read this layer, which used to copy only
    `enabled` and `loggers_available`, so nothing else ever reached a consumer."""
    from api.services import event_logger as el
    from api.services.runtime_status import get_logging_status as runtime_status

    el.log_forecast_event("recession", {"probability": 0.6})
    status = runtime_status()
    assert status["persists_to_database"] is True
    assert status["destination"] == "event_log"
    assert status["events_persisted"] == 1
    assert set(status["loggers_available"]) == LOGGER_NAMES


def test_runtime_status_assumes_the_worse_case_when_unreported(db, monkeypatch):
    from api.services import event_logger as el
    from api.services.runtime_status import get_logging_status as runtime_status

    monkeypatch.setattr(el, "get_logging_status", lambda: {"enabled": True})
    status = runtime_status()
    assert status["persists_to_database"] is False
    assert status["destination"] == "python_logger"
    assert status["events_persisted"] is None
