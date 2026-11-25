"""Persisted operational summaries: observation windows chain, restarts stay visible, nothing sensitive is stored."""
import json

import pytest


@pytest.fixture
def ops(tmp_path, monkeypatch):
    import api.core.app_db as app_db
    from api import ops_summary as o
    monkeypatch.setattr(app_db, "app_db_path", lambda: str(tmp_path / "ops.db"))
    monkeypatch.setattr(o, "_window_from", "2026-11-14T10:00:00+00:00")
    monkeypatch.setattr(o, "_last_counts", {})
    # fresh process telemetry: a window keeps the 40 slowest routes, so routes left by earlier tests in the same
    # process could push this test's route out of it (the cause of the old intermittent failure in full runs)
    from api.workflows import telemetry
    monkeypatch.setattr(telemetry, "_ROUTES", {})
    return o


def test_windows_chain_and_a_restart_is_a_new_process_not_a_merged_window(ops, monkeypatch):
    from api.workflows import telemetry
    telemetry.count("provider.companies_house.missing_credentials")
    telemetry.observe("/api/v1/pe/registry/{jurisdiction}/search", "GET", 424, 0.01)
    a = ops.flush()
    b = ops.flush()
    h = ops.history()
    w = list(reversed(h["windows"]))
    assert w[0]["window_from"] == "2026-11-14T10:00:00+00:00" and w[1]["window_from"] == w[0]["window_to"] == a["window_to"]
    assert w[0]["data"]["providers"].get("companies_house.missing_credentials", 0) >= 1
    assert w[1]["data"]["providers"].get("companies_house.missing_credentials", 0) == 0          # per-window deltas
    monkeypatch.setattr(ops, "PROCESS_ID", "restarted01")
    monkeypatch.setattr(ops, "PROCESS_STARTED", "2026-11-14T12:00:00+00:00")
    ops.flush()
    h = ops.history()
    assert [p["process_id"] for p in h["restarts"]][-1] == "restarted01" and len(h["restarts"]) == 2


def test_route_keys_are_templates_and_no_query_strings_or_payloads_are_stored(ops):
    from api.workflows import telemetry
    telemetry.observe("/api/v1/pe/registry/{jurisdiction}/company/{number}", "GET", 200, 0.02)
    ops.flush()
    raw = json.dumps(ops.history()["windows"][0])
    assert "{number}" in raw and "?" not in raw and "COMPANIES_HOUSE_API_KEY" not in raw


def test_request_ids_are_returned_and_only_well_formed_client_ids_are_kept():
    from fastapi.testclient import TestClient
    from api.main import app
    with TestClient(app) as c:
        r = c.get("/api/health", headers={"X-Request-ID": "client-abc-12345"})
        assert r.headers["X-Request-ID"] == "client-abc-12345"
        r2 = c.get("/api/health", headers={"X-Request-ID": "bad id with spaces <script>"})
        assert r2.headers["X-Request-ID"] != "bad id with spaces <script>" and len(r2.headers["X-Request-ID"]) == 32
        assert c.get("/api/v1/ops/summary").status_code == 401
