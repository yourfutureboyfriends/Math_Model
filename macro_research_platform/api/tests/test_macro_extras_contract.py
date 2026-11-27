"""Contract for the routes in api/routers/macro_extras.py (Fed watch, margin debt, ops, the ML task screens) and the
macro workflow routes no other test reaches. Offline (MACRO_TEST_OFFLINE=1) every outside call fails at once, so this
checks what a user sees when a source is down:

  reads   answer with data or a clean error (4xx / 502 / 503 / 504) — never a 500 crash
  writes  refuse a signed-out caller (401) and roles that may not start them (403); the jobs themselves (retraining,
          autonomous runs) are never started here

Runs on a temporary database: nothing reaches the real one."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

READS = ["/api/v1/mkt/fedwatch", "/api/v1/mkt/cbwatch", "/api/v1/mkt/margin-debt", "/api/v1/ops/monitor",
         "/api/v1/models/recession/challenger", "/api/v1/ops/archive", "/api/v1/usage/summary", "/api/v1/ml/tasks",
         "/api/v1/ml/tasks/no-such-task", "/api/v1/ml/tasks/no-such-task/history", "/api/v1/ml/tasks/no-such-task/inputs",
         "/api/v1/ml/registry", "/api/v1/ml/lifecycle", "/api/v1/ml/factor-discovery", "/api/v1/ml/knowledge",
         "/api/v1/ml/features", "/api/v1/ml/workflow-opinion", "/api/v1/ml/desk-opinions", "/api/v1/ml/deep/status",
         "/api/v1/ml/tasks/no-such-task/visualizer", "/api/v1/ml/deep/live", "/api/v1/ml/online/status",
         "/api/v1/ml/research/graph", "/api/v1/ml/autonomous/status",
         "/api/v1/workflows/macro/conditions", "/api/v1/workflows/macro/revisions/CPIAUCSL",
         "/api/v1/workflows/macro/releases/events/no-such-event", "/api/v1/workflows/macro/releases/no-such-event/official"]
# write → the roles allowed (admin always is); everyone else is refused before anything runs
WRITES = {("POST", "/api/v1/ml/tasks/refresh"): {"pm", "quant"},
          ("POST", "/api/v1/ml/tasks/recession/promote"): {"pm", "risk"},
          ("DELETE", "/api/v1/ml/tasks/recession/promote"): {"pm", "risk"},
          ("POST", "/api/v1/ml/lifecycle/transition"): {"pm", "risk"},
          ("POST", "/api/v1/ml/factor-discovery"): {"pm", "quant"},
          ("POST", "/api/v1/ml/knowledge/CPIAUCSL/approve"): {"pm", "risk"},
          ("DELETE", "/api/v1/ml/knowledge/CPIAUCSL/approve"): {"pm", "risk"},
          ("POST", "/api/v1/ml/deep/retrain"): {"pm", "quant"},
          ("POST", "/api/v1/ml/deep/learn"): {"pm", "quant"},
          ("POST", "/api/v1/ml/deep/live/refresh"): {"pm", "quant"},
          ("POST", "/api/v1/ml/autonomous/run"): {"pm", "quant"}}
# a valid body where the route validates one first, so the role check is what answers
BODIES = {"/api/v1/ml/lifecycle/transition": {"identity": "recession:v1", "action": "promote", "note": "contract test"}}
CLEAN = {200, 204, 400, 401, 403, 404, 409, 422, 429, 502, 503, 504}


@pytest.fixture()
def clients(tmp_path, monkeypatch):
    import api.config as cfg
    import api.core.auth as auth
    from api import funds
    from api.core import accounts
    db = str(tmp_path / "main.db")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.setattr(cfg, "DATABASE_URL", f"sqlite:///{db}")
    monkeypatch.setattr(auth, "get_db_path", lambda: db)
    monkeypatch.setattr(funds, "FUNDS_DIR", tmp_path / "funds")
    accounts.invalidate_cache()
    accounts.migrate()
    for u in ("pm", "analyst", "risk", "quant"):
        accounts.set_password(u, f"Ctr-{u}-Pass-2026!x")
    from api.main import app

    def client(user=None):
        c = TestClient(app, raise_server_exceptions=False)
        if user:
            c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user(user))}"
        return c
    yield client
    accounts.invalidate_cache()


def test_reads_never_crash(clients):
    pm = clients("pm")
    crashed = {}
    for path in READS:
        r = pm.get(path)
        if r.status_code not in CLEAN:
            crashed[path] = f"{r.status_code} {r.text[:160]}"
    assert crashed == {}, crashed


def test_writes_refuse_signed_out_and_wrong_roles(clients):
    anon = clients()
    started = {}
    for (method, path), allowed in WRITES.items():
        body = BODIES.get(path, {})
        r = anon.request(method, path, json=body)
        assert r.status_code == 401, f"{method} {path} signed out → {r.status_code}"
        for role in ("analyst", "risk", "quant", "pm"):
            if role in allowed:
                continue
            r = clients(role).request(method, path, json=body)
            if r.status_code != 403:
                started[f"{method} {path} as {role}"] = r.status_code
    assert started == {}, started
