"""Investor portal (api/investor_portal.py): an investor login reaches only its own issued statements — every other API
path is refused by the middleware, drafts and other investors' statements are never served, and only investor
logins can be linked."""
import pytest

from api import capital_accounts as ca
from api import investor_portal as ip
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def portal(env, tmp_path, monkeypatch):                                         # noqa: F811
    from fastapi.testclient import TestClient
    from api.core import accounts, app_db
    from api.main import app
    c, _ = env
    monkeypatch.setattr(app_db, "app_db_path", lambda: str(tmp_path / "app.db"))
    ip._ready.clear()
    ca._ready.clear()
    monkeypatch.setattr(ca, "monthly_gross", lambda today=None: {"2026-09": 0.01, "2026-10": 0.02})
    for u in ("lp1", "lp2"):
        if not accounts.get_user(u):
            accounts.create_user(u, "investor", u.upper())
        accounts.set_password(u, f"Lp-{u}-Pass-2026!x")
        c[u] = TestClient(app)
        c[u].headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user(u))}"
    a = c["pm"].post("/api/v1/capital/investors", json={"name": "Seed LP"}).json()
    b = c["pm"].post("/api/v1/capital/investors", json={"name": "Family Office"}).json()
    for i, amt in ((a, 1_000_000), (b, 500_000)):
        f = c["pm"].post("/api/v1/capital/flows", json={"investor_id": i["id"], "kind": "subscription", "month": "2026-09", "amount": amt}).json()
        c["risk"].post(f"/api/v1/capital/flows/{f['id']}/approve")
    yield c, a, b
    ip._ready.clear()


def test_investor_logins_are_locked_to_the_portal(portal):
    c, a, _ = portal
    for path in ("/api/v1/capital", "/api/v1/fund/overview", "/api/v1/trade-errors", "/api/v1/portfolio/rebalance",
                 "/api/health", "/api/v1/funds"):
        r = c["lp1"].get(path)
        assert r.status_code == 403 and r.json()["code"] == "investor_only", path
    r = c["lp1"].post("/api/v1/capital/flows", json={"investor_id": a["id"], "kind": "subscription", "month": "2026-10", "amount": 1})
    assert r.status_code == 403 and r.json()["code"] == "investor_only"
    assert c["lp1"].get("/api/v1/capital", headers={"X-Fund": "bifs"}).status_code == 403
    assert c["lp1"].get("/api/auth/me").status_code == 200                     # its own account still works
    assert c["lp1"].get("/api/v1/investor/me").status_code == 403              # not linked yet
    assert c["pm"].get("/api/v1/investor/me").status_code == 403               # the portal is for investors only
    from fastapi.testclient import TestClient
    from api.main import app
    assert TestClient(app).get("/api/v1/investor/me").status_code == 401      # anonymous


def test_linking_rules(portal):
    c, a, b = portal
    r = c["pm"].post(f"/api/v1/capital/investors/{a['id']}/login", json={"username": "analyst"})
    assert r.status_code == 400 and "isn't an investor login" in r.json()["detail"]
    assert c["pm"].post(f"/api/v1/capital/investors/{a['id']}/login", json={"username": "nobody"}).status_code == 400
    assert c["analyst"].post(f"/api/v1/capital/investors/{a['id']}/login", json={"username": "lp1"}).status_code == 403
    assert c["pm"].post(f"/api/v1/capital/investors/{a['id']}/login", json={"username": "lp1"}).status_code == 200
    assert "already linked" in c["pm"].post(f"/api/v1/capital/investors/{b['id']}/login", json={"username": "lp1"}).json()["detail"]
    assert "already has a login" in c["pm"].post(f"/api/v1/capital/investors/{a['id']}/login", json={"username": "lp2"}).json()["detail"]
    assert next(i for i in c["pm"].get("/api/v1/capital").json()["investors"] if i["id"] == a["id"])["login"] == "lp1"
    assert c["pm"].delete(f"/api/v1/capital/investors/{a['id']}/login").status_code == 200
    assert c["lp1"].get("/api/v1/investor/me").status_code == 403              # access removed


def test_only_its_own_issued_statements(portal):
    c, a, b = portal
    c["pm"].post(f"/api/v1/capital/investors/{a['id']}/login", json={"username": "lp1"})
    c["pm"].post(f"/api/v1/capital/investors/{b['id']}/login", json={"username": "lp2"})
    me = c["lp1"].get("/api/v1/investor/me").json()
    assert me["investor"] == "Seed LP" and me["months"] == [] and me["latest"] is None      # nothing issued yet
    assert c["lp1"].get("/api/v1/investor/statement?month=2026-09").status_code == 404      # a draft is never served
    assert c["risk"].post("/api/v1/capital/issue", json={"month": "2026-09"}).status_code == 200
    me = c["lp1"].get("/api/v1/investor/me").json()
    assert [m["month"] for m in me["months"]] == ["2026-09"] and me["latest"]["itd"]["subscriptions"] == 1_000_000
    s = c["lp1"].get("/api/v1/investor/statement?month=2026-09").json()
    assert s["status"] == "issued" and s["investor"]["name"] == "Seed LP"
    s2 = c["lp2"].get("/api/v1/investor/statement?month=2026-09").json()
    assert s2["investor"]["name"] == "Family Office"                           # each login sees only its own
    assert c["lp1"].get("/api/v1/investor/statement?month=2026-10").status_code == 404      # not issued: no draft
    page = c["lp1"].get("/api/v1/investor/statement/page?month=2026-09")
    assert page.status_code == 200 and "Seed LP" in page.text and "Family Office" not in page.text


def test_investor_logins_are_not_team_members(portal):
    from api import team
    assert "lp1" not in team.members() and "pm" in team.members()
    c, _, _ = portal
    from api.core import accounts
    from api.main import app
    from fastapi.testclient import TestClient
    if not accounts.get_user("boss"):
        accounts.create_user("boss", "admin", "Boss")
    admin = TestClient(app)
    admin.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user('boss'))}"
    people = admin.get("/api/v1/positions/people")
    if people.status_code == 200:
        assert "lp1" not in {p["username"] for p in people.json()["people"]}
