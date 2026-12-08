"""Per-user isolation and permission enforcement through the real login, in a throwaway database.

Accounts get generated passwords; watchlists live in a scratch app database (never the user's). Sessions are
expired through the normal login with a shortened lifetime, and revoked through the normal sign-out; no token is
built by hand."""
import secrets

import pytest
from fastapi.testclient import TestClient

from api import portfolio_store


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    work = tmp_path_factory.mktemp("iso")
    mp = pytest.MonkeyPatch()
    db = str(work / "app.db")
    mp.setattr(portfolio_store, "_db_path", lambda: db)
    import api.core.auth as auth
    import api.core.app_db as app_db
    from api.marketdata import usertools
    mp.setattr(auth, "get_db_path", lambda: db)
    mp.setattr(app_db, "app_db_path", lambda: db)
    mp.setattr(usertools, "_ready", False)
    from api.core import accounts
    accounts.invalidate_cache()
    accounts.migrate()
    pw = {u: "Iso-" + secrets.token_urlsafe(16) for u in ("admin", "pm", "analyst")}
    for u, p in pw.items():
        accounts.set_password(u, p)
    from api.main import app
    with TestClient(app) as c:
        yield c, pw, mp, auth
    mp.undo()
    accounts.invalidate_cache()


def _h(c, user, pw):
    r = c.post("/api/auth/login", data={"username": user, "password": pw[user]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_watchlists_are_private_until_shared(env):
    c, pw, *_ = env
    pm, an = _h(c, "pm", pw), _h(c, "analyst", pw)
    w = c.post("/api/v1/mkt/watchlists", json={"name": "PM private", "symbols": ["SPY"]}, headers=pm).json()
    assert w["name"] == "PM private"
    seen = [x["name"] for x in c.get("/api/v1/mkt/watchlists", headers=an).json()["watchlists"]]
    assert "PM private" not in seen
    # another user can neither edit nor delete it, and the refusal does not reveal it exists
    assert c.put(f"/api/v1/mkt/watchlists/{w['id']}", json={"symbols": ["QQQ"]}, headers=an).status_code == 404
    assert c.delete(f"/api/v1/mkt/watchlists/{w['id']}", headers=an).status_code == 404
    # shared: visible read-only, still not editable by the colleague
    assert c.put(f"/api/v1/mkt/watchlists/{w['id']}", json={"shared": True}, headers=pm).status_code == 200
    mine = {x["name"]: x for x in c.get("/api/v1/mkt/watchlists", headers=an).json()["watchlists"]}
    assert mine["PM private"]["read_only"] is True and mine["PM private"]["shared_by"] == "pm"
    assert c.put(f"/api/v1/mkt/watchlists/{w['id']}", json={"symbols": ["QQQ"]}, headers=an).status_code == 404
    own = {x["name"]: x for x in c.get("/api/v1/mkt/watchlists", headers=pm).json()["watchlists"]}
    assert own["PM private"]["symbols"] == ["SPY"]


def test_anonymous_callers_get_401_for_personal_data(env):
    c, *_ = env
    assert c.get("/api/v1/mkt/watchlists").status_code == 401
    assert c.post("/api/v1/mkt/watchlists", json={"name": "x", "symbols": []}).status_code == 401


def test_admin_routes_refuse_non_admins_and_admit_admins(env):
    c, pw, *_ = env
    r = c.get("/api/admin/users", headers=_h(c, "pm", pw))
    assert r.status_code == 403 and "cannot do this" in r.json()["detail"]
    assert c.get("/api/admin/users", headers=_h(c, "admin", pw)).status_code == 200


def test_an_expired_session_is_refused_with_a_clear_401(env):
    c, pw, mp, auth = env
    with pytest.MonkeyPatch.context() as m:
        m.setattr(auth, "ACCESS_TOKEN_EXPIRE_MINUTES", -1)      # the normal login issues an already-expired session
        h = _h(c, "pm", pw)
    r = c.get("/api/v1/mkt/watchlists", headers=h)
    assert r.status_code == 401 and r.json()["detail"] == "Authentication required"
    assert c.get("/api/v1/mkt/watchlists", headers=_h(c, "pm", pw)).status_code == 200   # signing in again recovers


def test_a_signed_out_session_stays_refused(env):
    c, pw, *_ = env
    h = _h(c, "analyst", pw)
    assert c.get("/api/v1/mkt/watchlists", headers=h).status_code == 200
    assert c.post("/api/auth/logout", headers=h).status_code == 200
    assert c.get("/api/v1/mkt/watchlists", headers=h).status_code == 401
