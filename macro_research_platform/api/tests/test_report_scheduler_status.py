"""Scheduler status must describe the real scheduler, never a success-shaped guess."""
from api import report_scheduler as rs
from api.services import runtime_status as rt


def test_runtime_status_imports_a_name_that_actually_exists():
    # get_scheduler_status() does `from api.report_scheduler import get_scheduler_info`.
    # That name did not exist, the ImportError was swallowed, and the handler returned
    # valid=True next to status="unavailable" -- so nothing downstream could tell that
    # the scheduler subsystem had never been reachable.
    assert hasattr(rs, "get_scheduler_info")


def test_status_describes_the_scheduler_rather_than_the_fallback(monkeypatch):
    monkeypatch.setattr(rs, "_scheduler", None)
    out = rt.get_scheduler_status()
    assert out["valid"] is True
    assert out["scheduler"].get("status") != "unavailable"
    assert out["scheduler"]["started"] is False
    assert out["scheduler"]["running"] is False


def test_reading_status_does_not_construct_the_scheduler_it_reports_on(monkeypatch):
    monkeypatch.setattr(rs, "_scheduler", None)
    rt.get_scheduler_status()
    assert rs._scheduler is None


def test_a_started_scheduler_is_described_from_its_own_status(monkeypatch):
    scheduler = rs.ReportScheduler()
    monkeypatch.setattr(rs, "_scheduler", scheduler)
    info = rs.get_scheduler_info()
    own = scheduler.get_status()
    assert info["started"] is True
    # The two views must agree on exactly which reports exist, and on whether the
    # thread is running -- not merely be non-empty.
    assert info["reports"], "a started scheduler with no reports makes the tie-out vacuous"
    assert set(info["reports"]) == set(own["reports"])
    assert info["running"] == own["running"] == scheduler.running
    assert info["archiveCount"] == own["archiveCount"]


def test_a_failure_to_read_status_is_not_reported_as_valid(monkeypatch):
    def boom():
        raise RuntimeError("scheduler info unreachable")

    monkeypatch.setattr(rs, "get_scheduler_info", boom)
    out = rt.get_scheduler_status()
    assert out["valid"] is False
    assert "scheduler info unreachable" in out["scheduler"]["error"]


def test_system_health_carries_the_scheduler_component(monkeypatch):
    monkeypatch.setattr(rs, "_scheduler", None)
    health = rt.get_system_health()
    assert "scheduler" in health["components"]
    assert health["components"]["scheduler"]["valid"] is True
