"""Team discussion (api/team.py, api/routers/team.py): kept inside each fund; threads, @mentions limited to the fund's
members, inbox, edit history, soft delete, resolve — and the old flat notes API on top. HTTP checks go through the
real login with generated passwords and the X-Fund header the fund switcher sends."""
import secrets

import pytest
from fastapi.testclient import TestClient

from api import funds, team


@pytest.fixture()
def fundset(tmp_path, monkeypatch):
    """A fresh app database (accounts, fund registry, the main fund's notes) and fund folder for each test."""
    db = str(tmp_path / "app.db")
    import api.core.app_db as app_db
    import api.core.auth as auth
    from api.core import accounts
    monkeypatch.setattr(app_db, "app_db_path", lambda: db)
    monkeypatch.setattr(auth, "get_db_path", lambda: db)
    monkeypatch.setattr(funds, "FUNDS_DIR", tmp_path / "funds")
    team._ready.clear()
    accounts.invalidate_cache()
    accounts.migrate()
    funds.create("tbifs", "Test BIFS", "admin", members=["pm"])
    yield
    team._ready.clear()
    accounts.invalidate_cache()


def in_fund(fid):
    class _Ctx:
        def __enter__(self):
            self.tok = funds.CURRENT.set(fid)

        def __exit__(self, *a):
            funds.CURRENT.reset(self.tok)
    return _Ctx()


def test_notes_never_cross_funds(fundset):
    with in_fund("main"):
        team.post("analyst", "AAPL", "Main fund view: services margin is the story.")
    with in_fund("tbifs"):
        team.post("pm", "AAPL", "BIFS view: hardware cycle peaking.")
        texts = [t["text"] for t in team.thread_list("AAPL")]
        assert texts == ["BIFS view: hardware cycle peaking."]
        assert all("Main fund" not in n["text"] for n in team.feed())
    with in_fund("main"):
        assert [t["text"] for t in team.thread_list("AAPL")] == ["Main fund view: services margin is the story."]
        assert funds.db_path() != funds.db_path("tbifs")


def test_threads_mentions_inbox_and_resolve(fundset):
    with in_fund("main"):
        root = team.post("analyst", "mkt:BRV", "The 2036 old bond looks 25 bp rich — @pm can you check a quote? @nobody @analyst")
        assert root["notified"] == ["pm"]                                  # unknown users and yourself are not notified
        rep = team.post("pm", "mkt:BRV", "Dealer run shows 18 bp rich, so mostly real.", parent_id=root["id"])
        deeper = team.post("risk", "mkt:BRV", "Noted.", parent_id=rep["id"])
        assert deeper["parent_id"] == root["id"]                           # replies stay one level deep
        th = team.thread_list("mkt:BRV", me="pm")
        assert len(th) == 1 and [r["author"] for r in th[0]["replies"]] == ["pm", "risk"] and th[0]["replies"][0]["mine"]
        ib = team.inbox("analyst")
        assert ib["unread"] == 2 and {i["kind"] for i in ib["items"]} == {"reply"}
        assert team.inbox("pm")["items"][0]["kind"] == "mention"
        assert team.mark_read("analyst") == 2 and team.inbox("analyst")["unread"] == 0
        assert team.resolve("pm", root["id"])["resolved"] and team.thread_list("mkt:BRV")[0]["resolved_by"] == "pm"
        with pytest.raises(ValueError):
            team.resolve("pm", rep["id"])
        with pytest.raises(LookupError):
            team.post("pm", "AAPL", "wrong page", parent_id=root["id"])     # a reply must be on the thread's target


def test_mentions_are_limited_to_the_funds_members(fundset):
    with in_fund("tbifs"):
        assert "analyst" not in team.members() and "pm" in team.members()
        n = team.post("pm", "TSLA", "@analyst is not in this fund; @admin is")
        assert n["notified"] == ["admin"]


def test_edit_keeps_history_and_notifies_only_new_mentions(fundset):
    with in_fund("main"):
        n = team.post("analyst", "MSFT", "First take @pm")
        with pytest.raises(LookupError):
            team.edit("pm", n["id"], "not mine to edit")
        team.edit("analyst", n["id"], "Second take @pm @risk")
        assert [e["text"] for e in team.history(n["id"])] == ["First take @pm"]
        assert [i["kind"] for i in team.inbox("pm")["items"]] == ["mention"]          # not mentioned twice
        assert team.inbox("risk")["unread"] == 1
        assert team.thread_list("MSFT")[0]["edits"] == 1 and team.thread_list("MSFT")[0]["edited_at"]


def test_delete_hides_text_keeps_record_and_thread(fundset):
    with in_fund("main"):
        a = team.post("analyst", "NVDA", "Capex thesis @pm")
        team.post("pm", "NVDA", "Agree", parent_id=a["id"])
        with pytest.raises(LookupError):
            team.delete("pm", a["id"])
        team.delete("analyst", a["id"])
        th = team.thread_list("NVDA")
        assert th[0]["deleted"] and th[0]["text"] == "" and th[0]["replies"][0]["text"] == "Agree"   # placeholder kept
        assert team.inbox("pm")["unread"] == 0                                                        # mention withdrawn
        b = team.post("risk", "NVDA", "stray")
        team.delete("admin", b["id"], is_admin=True)
        assert len(team.thread_list("NVDA")) == 1                                                     # no replies: gone


def test_old_flat_notes_api_is_fund_scoped(fundset):
    from api.marketdata import usertools as ut
    with in_fund("main"):
        n = ut.add_note("alice_c", "AAPL", "Supply chain check.")
        assert ut.list_notes("AAPL")[0]["text"] == "Supply chain check."
    with in_fund("tbifs"):
        assert ut.list_notes("AAPL") == []
    with in_fund("main"):
        ut.delete_note("alice_c", n["id"])
        assert ut.list_notes("AAPL") == []


@pytest.fixture()
def http(fundset):
    from api.core import accounts
    pw = {u: "Team-" + secrets.token_urlsafe(16) for u in ("pm", "analyst")}
    for u, p in pw.items():
        accounts.set_password(u, p)
    accounts.invalidate_cache()
    from api.main import app
    with TestClient(app) as c:
        yield c, pw


def _h(c, user, pw, fund=None):
    r = c.post("/api/auth/login", data={"username": user, "password": pw[user]})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return h | ({"X-Fund": fund} if fund else {})


def test_http_fund_isolation_permissions_and_inbox(http):
    c, pw = http
    assert c.get("/api/v1/team/notes?target=AAPL").status_code == 401                       # never anonymous
    pm_b, pm_m, an_m = _h(c, "pm", pw, "tbifs"), _h(c, "pm", pw), _h(c, "analyst", pw)
    assert c.post("/api/v1/team/notes", json={"target": "AAPL", "text": "BIFS only"}, headers=pm_b).status_code == 200
    assert c.get("/api/v1/team/notes?target=AAPL", headers=_h(c, "analyst", pw, "tbifs")).status_code == 403   # not a member
    assert c.get("/api/v1/team/notes?target=AAPL", headers=an_m).json()["threads"] == []                      # main fund
    r = c.post("/api/v1/team/notes", json={"target": "AAPL", "text": "Main view @pm"}, headers=an_m).json()
    assert r["notified"] == ["pm"]
    ib = c.get("/api/v1/team/inbox", headers=pm_m).json()
    assert ib["unread"] == 1 and ib["items"][0]["text"] == "Main view @pm"
    assert c.get("/api/v1/team/inbox", headers=pm_b).json()["unread"] == 0                    # inbox is per fund too
    assert c.post("/api/v1/team/inbox/read", json={}, headers=pm_m).json()["marked"] == 1
    assert c.put(f"/api/v1/team/notes/{r['id']}", json={"text": "hijack"}, headers=pm_m).status_code == 404
    assert c.post("/api/v1/team/notes", json={"target": "AAPL", "text": "x" * 2001}, headers=an_m).status_code == 422
    assert "pm" in c.get("/api/v1/team/members", headers=an_m).json()["members"]
    assert c.get("/api/v1/team/feed", headers=an_m).json()["notes"][0]["text"] == "Main view @pm"
