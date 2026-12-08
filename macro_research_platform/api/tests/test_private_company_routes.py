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


def test_worldwide_routes_distinguish_setup_unsupported_and_unknown(env):
    c, h, mp = env
    from api.pe.registry import companies_house as m
    mp.setattr(m, "api_key", lambda: None)
    r = c.get("/api/v1/pe/registry/providers/gb_companies_house/search?country=GB&name=acme", headers=h["pm"])
    assert r.status_code == 424 and r.json()["code"] == "missing_credentials"
    r = c.get("/api/v1/pe/registry/providers/cz_ares/search?country=FR&name=x", headers=h["pm"])
    assert r.status_code == 404 and "does not cover" in r.json()["detail"]
    assert c.get("/api/v1/pe/registry/providers/nope/search?country=FR&name=x", headers=h["pm"]).status_code == 404
    r = c.get("/api/v1/pe/registry/providers/ca_federal/search?country=CA&name=maple", headers=h["pm"])
    assert r.status_code == 400 and "no name search" in r.json()["detail"]
    assert c.get("/api/v1/pe/registry/providers/fr_recherche/search?country=FR&name=x").status_code == 401
    cov = c.get("/api/v1/pe/registry/coverage", headers=h["pm"]).json()
    assert any(x["id"] == "gleif" for x in cov["providers"]) and cov["adapters"]["GB"]["configured"] is False


def test_duplicate_decision_round_trip_over_http(env):
    c, h, _ = env
    base = {"kind": "company", "subtype": "growth", "currency": "EUR", "source_url": "https://www.handelsregister.de/"}
    a = c.post("/api/v1/pe/opportunities", json={**base, "name": "Muster GmbH", "identity": {"jurisdiction": "DE", "registry": "manual", "number": "HRB777"}}, headers=h["pm"])
    assert a.status_code == 200, a.text
    lei = {**base, "name": "MUSTER GMBH", "identity": {"jurisdiction": "DE", "registry": "gleif", "number": "5299000MUSTER0000001"},
           "registry_snapshot": {"identifiers": {"lei": "5299000MUSTER0000001", "local_registration_number": "HRB777"}}}
    r = c.post("/api/v1/pe/opportunities", json=lei, headers=h["pm"])
    assert r.status_code == 409 and r.json()["code"] == "possible_duplicate" and r.json()["suggestions"][0]["id"] == a.json()["id"]
    ok = c.post("/api/v1/pe/opportunities", json={**lei, "duplicate_resolution": {"decision": "separate", "other_id": a.json()["id"]}}, headers=h["pm"])
    assert ok.status_code == 200 and ok.json()["identity"]["registry"] == "gleif"


def test_save_reload_update_keeps_identity_currency_and_sourced_financials(env):
    """Isolated account + database: save a registry company with its captured financial evidence, reload it, update it,
    reload again — identity, currency, evidence periods/units and earlier captures survive; nothing is invented."""
    c, h, _ = env
    snap1 = {"retrieved_at": "2026-11-14T13:39:00+00:00", "identity": {"jurisdiction": "FR", "registry": "fr_sirene", "number": "019666820"},
             "classification": {"category": {"value": "private_evidence"}, "parent_relationship": {"value": "unknown"}},
             "financials": [{"metric": "revenue", "value": 8858, "currency": "EUR", "units": "currency units", "period": "FY 2017",
                             "kind": "filed_financial_statements", "source": "Recherche d'entreprises"}]}
    body = {"kind": "company", "name": "SOLAR", "subtype": "growth", "currency": "EUR", "country": "FR",
            "source_url": "https://annuaire-entreprises.data.gouv.fr/entreprise/019666820",
            "identity": {"jurisdiction": "FR", "registry": "fr_sirene", "number": "019666820"}, "registry_snapshot": snap1,
            "values": {"revenue": 12000.0}, "value_sources": {"revenue": {"basis": "analyst_assumption", "source": "management call"}},
            "request_id": "req-reload-0000001"}
    a = c.post("/api/v1/pe/opportunities", json=body, headers=h["pm"])
    assert a.status_code == 200, a.text
    listed = {r["id"]: r for r in c.get("/api/v1/pe/opportunities?kind=company", headers=h["pm"]).json()["opportunities"]}
    r = listed[a.json()["id"]]
    assert r["identity"]["number"] == "019666820" and r["currency"] == "EUR" and r["listing_class"] == "private_registry"
    assert r["registry_evidence"][0]["financials"][0] == snap1["financials"][0]
    assert r["values"]["revenue"] == 12000.0 and r["value_sources"]["revenue"]["basis"] == "analyst_assumption"
    assert r["values"].get("ebitda") is None and "ebitda" in r["analysis"]["missing"]                  # missing stays missing
    snap2 = {**snap1, "retrieved_at": "2026-11-15T09:00:00+00:00"}
    u = c.put(f"/api/v1/pe/opportunities/{r['id']}", json={**body, "request_id": None, "registry_snapshot": snap2, "expected_version": 1}, headers=h["pm"])
    assert u.status_code == 200 and u.json()["version"] == 2
    again = {x["id"]: x for x in c.get("/api/v1/pe/opportunities?kind=company", headers=h["pm"]).json()["opportunities"]}[r["id"]]
    assert [e["retrieved_at"] for e in again["registry_evidence"]] == ["2026-11-14T13:39:00+00:00", "2026-11-15T09:00:00+00:00"]
    assert "symbol" not in again and again["identity"]["key"] == "FR:fr_sirene:019666820"
