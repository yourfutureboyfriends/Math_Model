"""Data layer (api/data_layer.py): ordered fallbacks, degraded-with-reason, never a substituted value, telemetry."""
from __future__ import annotations

from datetime import date

import pytest

from api import data_layer as dl


@pytest.fixture(autouse=True)
def _clean():
    dl.reset_telemetry()
    yield
    dl.reset_telemetry()


def _boom():
    raise ConnectionError("HTTP 503")


def _c(*sources, rng=(-5.0, 25.0), fresh=75):
    return dl.SeriesContract("t", "Test", "percent", "monthly", 14, rng, fresh, list(sources))


TODAY = date(2026, 11, 23)


def test_first_source_wins_ok_with_provenance():
    r = dl.resolve(_c(dl.Source("fred", "X", lambda: ("2026-10", 3.0)), dl.Source("bls", "Y", _boom)), TODAY)
    assert r["status"] == "ok" and r["value"] == 3.0 and r["reasons"] == []
    assert r["provenance"]["source"] == "fred" and r["provenance"]["as_of"] == "2026-10"
    assert r["provenance"]["fetched_at"] and r["provenance"]["vintage"] == "latest"


def test_fallback_is_degraded_and_names_the_failure():
    r = dl.resolve(_c(dl.Source("fred", "X", _boom), dl.Source("bls", "Y", lambda: ("2026-10", 3.1))), TODAY)
    assert r["status"] == "degraded" and r["value"] == 3.1 and r["provenance"]["source"] == "bls"
    assert "fred — HTTP 503" in r["reasons"][0]


def test_out_of_range_value_is_skipped_not_clipped():
    r = dl.resolve(_c(dl.Source("fred", "X", lambda: ("2026-10", 0.0 - 99)), dl.Source("bis", "Z", lambda: ("2026-10", 2.9))),
                   TODAY)
    assert r["value"] == 2.9 and r["provenance"]["source"] == "bis"
    assert "outside the expected range" in r["attempts"][0]["error"]


def test_stale_observation_is_degraded():
    r = dl.resolve(_c(dl.Source("fred", "X", lambda: ("2026-06", 3.0))), TODAY)
    assert r["status"] == "degraded" and r["value"] == 3.0 and "stale" in r["reasons"][0]


def test_all_sources_failed_is_none_never_zero():
    r = dl.resolve(_c(dl.Source("fred", "X", _boom), dl.Source("bls", "Y", lambda: None)), TODAY)
    assert r["status"] == "unavailable" and r["value"] is None and r["provenance"] is None
    assert "fred — HTTP 503" in r["reasons"][0] and "bls — no observation" in r["reasons"][0]


def test_telemetry_counts_errors_latency_and_cache_hits():
    dl.resolve(_c(dl.Source("fred", "X", _boom), dl.Source("bls", "Y", lambda: ("2026-10", 3.0))), TODAY)
    dl.record("fred", True, cache_hit=True)
    t = {r["source"]: r for r in dl.telemetry()}
    assert t["fred"]["calls"] == 2 and t["fred"]["errors"] == 1 and t["fred"]["cache_hits"] == 1
    assert t["fred"]["error_rate"] == 1.0 and t["fred"]["cache_hit_rate"] == 0.5
    assert "HTTP 503" in t["fred"]["last_error"] and t["bls"]["last_success"] and t["bls"]["latency_p50_ms"] is not None


def test_yoy_from_index_skips_months_without_a_year_ago():
    assert dl._yoy({"2025-09": 100.0, "2026-09": 103.0, "2026-10": 104.0}) == ("2026-09", 3.0)


def test_bls_parser(monkeypatch):
    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"data": [
                {"year": "2026", "period": "M10", "value": "324.0"}, {"year": "2026", "period": "M13", "value": "1"},
                {"year": "2025", "period": "M10", "value": "315.0"}]}]}}
    monkeypatch.setattr(dl.requests, "post", lambda *a, **k: R())
    m, v = dl.bls_cpi_yoy()
    assert m == "2026-10" and v == pytest.approx(2.86, abs=0.01)


def test_cpi_contract_has_three_free_sources_in_order():
    assert [s.name for s in dl.CONTRACTS["cpi_yoy"].sources] == ["fred", "bls", "bis"]


def test_health_route_reads_without_fetching(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    called = []
    monkeypatch.setattr(dl, "resolve", lambda *a, **k: called.append(1))
    r = TestClient(app).get("/api/v1/data/health")
    assert r.status_code in (200, 401)
    if r.status_code == 200:
        assert {s["id"] for s in r.json()["series"]} >= {"cpi_yoy"} and not called


def test_ready_reports_each_check():
    from fastapi.testclient import TestClient
    from api.main import app
    r = TestClient(app).get("/api/ready")
    assert r.status_code in (200, 503)
    body = r.json()
    assert set(body["checks"]) == {"database", "macro_dataset", "disk"} and body["ready"] == (r.status_code == 200)


def test_log_lines_carry_the_request_id(caplog):
    import logging
    from api.logging_config import JsonFormatter, RequestIdFilter, request_id_var
    tok = request_id_var.set("abc12345")
    try:
        rec = logging.LogRecord("api.x", logging.INFO, __file__, 1, "hello", None, None)
        RequestIdFilter().filter(rec)
        import json
        assert json.loads(JsonFormatter().format(rec))["request_id"] == "abc12345"
    finally:
        request_id_var.reset(tok)
