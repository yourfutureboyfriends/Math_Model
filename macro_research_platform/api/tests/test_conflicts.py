"""Conflicts register and gifts & hospitality log (api/conflicts.py): raise → compliance assesses (controls, owner,
review within a year, never their own) → reviewed or closed; gifts above the approval level, or past a counterparty's
yearly limit, need compliance approval; staff see their own entries."""
from datetime import date

import pytest

from api import conflicts as cf
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    cf._ready.clear()
    yield p
    cf._ready.clear()


def test_conflict_lifecycle(fund_db):
    with pytest.raises(ValueError, match="category"):
        cf.raise_conflict("pm1", "x", "vibes", "a", "b")
    k = cf.raise_conflict("pm1", "PM sits on an investee's board", "outside_interests", "PM, the fund", "Non-executive director of ABC plc")
    assert k["status"] == "open" and k["category_label"] == "Outside business or directorships"
    with pytest.raises(PermissionError):
        cf.assess(k["id"], "pm1", "x", "pm1", "2027-06-01", today=date(2026, 11, 30))
    with pytest.raises(ValueError, match="at least every 12 months"):
        cf.assess(k["id"], "cco", "ABC on the restricted list", "cco", "2028-06-01", today=date(2026, 11, 30))
    with pytest.raises(ValueError, match="in the future"):
        cf.assess(k["id"], "cco", "x", "cco", "2026-11-01", today=date(2026, 11, 30))
    k = cf.assess(k["id"], "cco", "ABC on the restricted list; PM recused from ABC decisions", "cco", "2027-06-01", today=date(2026, 11, 30))
    assert k["status"] == "managed" and k["next_review"] == "2027-06-01"
    assert cf.conflicts(today=date(2027, 7, 1))[0]["overdue"] is True                  # review missed
    assert cf.overview(today=date(2027, 7, 1))["summary"]["overdue"] == 1
    with pytest.raises(ValueError, match="reason"):
        cf.close_conflict(k["id"], "cco", " ")
    assert cf.close_conflict(k["id"], "cco", "PM resigned from the board")["status"] == "closed"
    with pytest.raises(ValueError, match="closed"):
        cf.assess(k["id"], "cco", "x", "cco", "2027-06-01", today=date(2026, 11, 30))


def test_gift_thresholds(fund_db):
    small = cf.log_gift("an1", "2026-11-10", "received", "hospitality", "Broker A", "Lunch", 60)
    assert small["status"] == "recorded"
    big = cf.log_gift("an1", "2026-11-12", "received", "gift", "Broker B", "Wine", 150)
    assert big["status"] == "pending" and "above 100" in big["reason"]
    over = cf.log_gift("an1", "2026-11-20", "received", "hospitality", "broker a", "Dinner", 95)   # 60 + 95 + … per year
    assert over["status"] == "recorded"
    third = cf.log_gift("an1", "2026-11-25", "received", "hospitality", "Broker A", "Concert", 99)
    assert third["status"] == "pending" and "2026 total with Broker A 254.00 above 250" in third["reason"]
    assert cf.log_gift("an1", "2027-01-05", "received", "hospitality", "Broker A", "Lunch", 60)["status"] == "recorded"   # a new year
    with pytest.raises(PermissionError):
        cf.decide_gift(big["id"], "an1", True)
    with pytest.raises(ValueError, match="say why"):
        cf.decide_gift(big["id"], "cco", False)
    assert cf.decide_gift(big["id"], "cco", False, "Return it: value too high from a broker we trade with")["status"] == "declined"
    assert cf.decide_gift(third["id"], "cco", True)["status"] == "approved"
    with pytest.raises(ValueError, match="nothing to decide"):
        cf.decide_gift(small["id"], "cco", True)
    assert [g["id"] for g in cf.gifts("an1")][:1] and cf.gifts("someone else") == []


def test_routes(env):                                                               # noqa: F811
    c, _ = env
    cf._ready.clear()
    k = c["analyst"].post("/api/v1/compliance/conflicts", json={"title": "Analyst's spouse at a covered company", "category": "personal_trading",
                                                                "parties": "analyst, XYZ Corp", "description": "Spouse is XYZ's CFO"}).json()
    assert c["pm"].post(f"/api/v1/compliance/conflicts/{k['id']}/assess", json={"controls": "x", "owner": "pm", "next_review": "2027-06-01"}).status_code == 403
    r = c["risk"].post(f"/api/v1/compliance/conflicts/{k['id']}/assess",
                       json={"controls": "XYZ restricted; analyst doesn't cover it", "owner": "risk", "next_review": "2027-06-01"})
    assert r.status_code == 200 and r.json()["status"] == "managed"
    g = c["pm"].post("/api/v1/compliance/gifts", json={"on_date": "2026-11-28", "direction": "received", "kind": "gift",
                                                       "counterparty": "Broker B", "description": "Watch", "value": 400}).json()
    assert g["status"] == "pending"
    assert c["pm"].post(f"/api/v1/compliance/gifts/{g['id']}/approve", json={"note": ""}).status_code == 403
    assert c["risk"].post(f"/api/v1/compliance/gifts/{g['id']}/decline", json={"note": "Return it"}).json()["status"] == "declined"
    mine = c["analyst"].get("/api/v1/compliance/conflicts").json()
    assert mine["compliance"] is False and [x["id"] for x in mine["conflicts"]] == [k["id"]] and mine["gifts"] == []
    everything = c["risk"].get("/api/v1/compliance/conflicts").json()
    assert everything["compliance"] is True and len(everything["gifts"]) == 1
