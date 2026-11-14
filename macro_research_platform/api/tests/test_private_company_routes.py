"""Registry and shortlist routes through the real login, in a throwaway database (generated passwords)."""
import secrets
import uuid

import pytest
from fastapi.testclient import TestClient

from api import portfolio_store


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    work = tmp_path_factory.mktemp("pe_routes")
    mp = pytest.MonkeyPatch()
    db = str(work / "app.db")
    mp.setattr(portfolio_store, "_db_path", lambda: db)
    import api.core.auth as auth
    import api.core.app_db as app_db
    from api import funds
    mp.setattr(auth, "get_db_path", lambda: db)
    mp.setattr(app_db, "app_db_path", lambda: db)
    mp.setattr(funds, "db_path", lambda *a, **k: str(work / "fund.db"))
    from api.core import accounts
    accounts.invalidate_cache(); accounts.migrate()
    pw = {u: "Iso-" + secrets.token_urlsafe(16) for u in ("pm", "risk")}
    for u, p in pw.items():
        accounts.set_password(u, p)
    from api.main import app
    with TestClient(app) as c:
        h = {u: {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": u, "password": p}).json()["access_token"]} for u, p in pw.items()}
        yield c, h, mp
    mp.undo(); accounts.invalidate_cache()


def test_search_without_a_key_is_a_precise_setup_state_not_stock_results(env):
    c, h, mp = env
    from api.pe.registry import companies_house as m
    mp.setattr(m, "api_key", lambda: None)
    m._cache.clear()
    r = c.get("/api/v1/pe/registry/GB/search?name=acme", headers=h["pm"])
    assert r.status_code == 424 and r.json()["code"] == "missing_credentials"
    assert "COMPANIES_HOUSE_API_KEY" in r.json()["detail"]
    cov = c.get("/api/v1/pe/registry/coverage", headers=h["pm"]).json()
    assert cov["adapters"]["GB"]["configured"] is False and cov["adapters"]["GB"]["financial_filters"] is False


def test_unsupported_jurisdiction_and_anonymous_calls_are_refused(env):
    c, h, _ = env
    r = c.get("/api/v1/pe/registry/DE/search?name=x", headers=h["pm"])
    assert r.status_code == 404 and "manual company record" in r.json()["detail"]
    assert c.get("/api/v1/pe/registry/GB/search?name=x").status_code == 401


def test_save_conflict_and_uncertain_save_reconciliation_over_http(env):
    c, h, _ = env
    rid = "req-" + uuid.uuid4().hex[:12]
    body = {"kind": "company", "name": "EXAMPLE ENGINEERING LIMITED", "subtype": "growth", "currency": "GBP",
            "identity": {"jurisdiction": "GB", "registry": "companies_house", "number": "09999901"},
            "registry_snapshot": {"retrieved_at": "2026-11-14T10:00:00+00:00"}, "request_id": rid}
    a = c.post("/api/v1/pe/opportunities", json=body, headers=h["pm"])
    assert a.status_code == 200, a.text
    assert c.get(f"/api/v1/pe/opportunities/by-request/{rid}", headers=h["pm"]).json()["id"] == a.json()["id"]
    dup = c.post("/api/v1/pe/opportunities", json={**body, "request_id": None}, headers=h["pm"])
    assert dup.status_code == 409 and dup.json()["existing_id"] == a.json()["id"]
    stale = c.put(f"/api/v1/pe/opportunities/{a.json()['id']}", json={**body, "request_id": None, "expected_version": 1}, headers=h["pm"])
    assert stale.status_code == 200 and stale.json()["version"] == 2
    again = c.put(f"/api/v1/pe/opportunities/{a.json()['id']}", json={**body, "request_id": None, "expected_version": 1}, headers=h["pm"])
    assert again.status_code == 409 and again.json()["current_version"] == 2
    assert c.post("/api/v1/pe/opportunities", json=body, headers=h["risk"]).status_code == 403      # read-only role
