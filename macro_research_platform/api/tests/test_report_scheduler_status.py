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


def test_the_route_the_scheduler_calls_is_a_real_route():
    # _generate_report fetched /api/report/export, which no route ever served, so
    # every scheduled run 404'd into the log and archived nothing.
    from api.routers.research import router

    assert rs.REPORT_PATH in {r.path for r in router.routes}


def test_one_slot_is_scheduled_while_the_route_ignores_type():
    # The route renders the same brief whatever `type` it is given, so a second slot
    # would only archive a duplicate. Relax this deliberately, and only once the
    # route actually differentiates on type.
    assert len(rs.REPORT_TYPES) == 1
    assert set(rs.REPORT_TYPES) == set(rs.SCHEDULE)


def test_a_generated_report_is_archived_as_pdf_bytes(tmp_path, monkeypatch):
    class _Resp:
        content = b"%PDF-1.4 not really a pdf"
        text = content.decode()

        def raise_for_status(self):
            return None

    seen = {}

    def fake_get(url, params=None, timeout=None):
        seen["url"], seen["params"] = url, params
        return _Resp()

    monkeypatch.setattr(rs.requests, "get", fake_get)
    scheduler = rs.ReportScheduler()
    scheduler.reports_dir = tmp_path

    out = scheduler._generate_report("eod_summary")

    assert seen["url"].endswith(rs.REPORT_PATH)
    assert seen["params"]["format"] == "pdf"
    assert out is not None and out.suffix == ".pdf"
    # Writing response.text instead of response.content would decode the binary and
    # corrupt the archive, so assert the bytes survived the round trip.
    assert out.read_bytes() == _Resp.content
