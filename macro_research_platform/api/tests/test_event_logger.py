"""The event logger's status surface must describe what the module actually does.

get_logging_status used to return five hardcoded True values and nothing else, so it
could not report a problem, and get_system_health repeated it as healthy. The module
docstring meanwhile claimed it logs "to the database" using "existing repository
abstractions", which it does not: three bodies carry a TODO where the write belongs.
"""
import inspect

from api.services import event_logger as el

LOGGER_NAMES = {"forecast", "signal", "risk", "dashboard", "validation"}


def test_status_names_every_logger_and_admits_nothing_persists():
    status = el.get_logging_status()
    assert set(status["loggers_available"]) == LOGGER_NAMES
    assert status["persists_to_database"] is False
    assert status["destination"] == "python_logger"


def test_nothing_persists_is_pinned_to_the_module_not_to_a_literal():
    """If a write is ever added, this fails and the status flag must be flipped too."""
    src = inspect.getsource(el)
    assert "get_db" not in src, "event_logger reached the database; update persists_to_database"
    assert "INSERT INTO" not in src, "event_logger wrote a row; update persists_to_database"


def test_availability_follows_the_feature_flag(monkeypatch):
    """A disabled logger must not report itself available."""
    monkeypatch.setattr(el, "ENABLE_EVENT_LOGGING", False)
    off = el.get_logging_status()
    assert off["enabled"] is False
    assert off["loggers_available"] == dict.fromkeys(LOGGER_NAMES, False)

    monkeypatch.setattr(el, "ENABLE_EVENT_LOGGING", True)
    on = el.get_logging_status()
    assert on["enabled"] is True
    assert on["loggers_available"] == dict.fromkeys(LOGGER_NAMES, True)


def test_a_missing_logger_is_reported_not_assumed(monkeypatch):
    monkeypatch.setattr(el, "_LOGGERS", dict(el._LOGGERS, risk=None))
    available = el.get_logging_status()["loggers_available"]
    assert available["risk"] is False and available["signal"] is True


def test_runtime_status_carries_the_caveat_through():
    """get_system_health and get_full_diagnostics read this layer, which used to copy
    only `enabled` and `loggers_available` — so the caveat never reached a consumer."""
    from api.services.runtime_status import get_logging_status as runtime_status

    status = runtime_status()
    assert status["persists_to_database"] is False
    assert status["destination"] == "python_logger"
    assert set(status["loggers_available"]) == LOGGER_NAMES


def test_runtime_status_assumes_the_worse_case_when_unreported(monkeypatch):
    """A source that stops reporting durability must not be read as durable."""
    monkeypatch.setattr(el, "get_logging_status", lambda: {"enabled": True})
    from api.services.runtime_status import get_logging_status as runtime_status

    status = runtime_status()
    assert status["persists_to_database"] is False
    assert status["destination"] == "python_logger"
