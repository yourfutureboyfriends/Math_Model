"""Research follow-ups: the analyst is told when a pitch closes and reminded once when its post-mortem is overdue;
earnings calls are scored automatically once the company has reported (the author is told); and earlier lessons on the
same issuer are found for a new pitch."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from api import earnings_preview as ep
from api import post_mortems as pm
from api.tests.test_oms_http import env  # noqa: F401 — signed-in pm / risk / analyst clients
from api.tests.test_post_mortems import BODY, GOOD, WIN


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds, team
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    for m in (pm, ep, team):
        m._ready.clear()
    yield path
    for m in (pm, ep, team):
        m._ready.clear()


def _closed(symbol="XYZ", analyst="ana", closed_days_ago=0):
    import sqlite3
    from api import funds, pitches
    p = pitches.create(symbol, f"{symbol} long", analyst, BODY)
    pitches.transition(p["id"], analyst, "submitted")
    pitches.transition(p["id"], "boss", "approved", "", 100.0, None)
    p = pitches.transition(p["id"], "boss", "closed", "", 120.0)
    if closed_days_ago:
        when = (date.today() - timedelta(days=closed_days_ago)).isoformat() + "T12:00:00+00:00"
        with sqlite3.connect(funds.db_path()) as c:
            c.execute("UPDATE pitches SET closed_at = ? WHERE id = ?", (when, p["id"]))
        p = pitches.get(p["id"])
    return p


def test_close_notice_and_one_overdue_reminder(fund_db):
    from api import team
    fresh, old = _closed("AAA"), _closed("BBB", closed_days_ago=45)
    assert pm.notify_closed(fresh)["to"] == "ana" and pm.notify_closed(fresh) is None          # once
    box = team.inbox("ana")
    assert box["unread"] == 1 and box["items"][0]["kind"] == "notice" and "AAA" in box["items"][0]["text"]
    assert box["items"][0]["author"] == "platform"
    rows = {d["symbol"]: d for d in pm.due([fresh, old])}
    assert rows["BBB"]["overdue"] and not rows["AAA"]["overdue"]
    sent = pm.remind_overdue([fresh, old])
    assert len(sent) == 1 and "BBB" in sent[0]["text"] and "45 days ago, not started" in sent[0]["text"]
    assert pm.remind_overdue([fresh, old]) == []                                               # not again
    # a signed-off post-mortem is no longer owed, so never overdue
    m = pm.save(old, "ana", "analyst", GOOD, pm.facts_from(WIN, old))
    pm.submit(m["id"], "ana", "analyst"); pm.review(m["id"], "boss", True)
    assert [d["symbol"] for d in pm.due([fresh, old])] == ["AAA"]


def test_earnings_calls_scored_automatically(fund_db):
    from api import team
    cons = ep.consensus({"eps": [{"period": "0q", "avg": 2.0}]})
    reported = (date.today() - timedelta(days=2)).isoformat()
    a = ep.save("AAA", reported, "ana", "above", "hold", cons, our_eps=2.2, today=date.today() - timedelta(days=10))
    ep.save("BBB", reported, "bob", "below", "trim", cons, our_eps=1.8, today=date.today() - timedelta(days=10))
    hist = {"AAA": [{"date": reported, "eps_estimate": 2.0, "eps_reported": 2.3, "surprise_pct": 15.0}],
            "BBB": [{"date": "2020-01-01", "eps_estimate": 1, "eps_reported": 1, "surprise_pct": 0}]}     # not reported yet
    out = ep.auto_score(lambda s: {"history": hist[s]}, lambda s: [])
    assert out == {"scored": 1, "waiting": ["BBB"], "failed": []}
    assert ep.get(a["id"])["call_right"] is True and ep.get(a["id"])["outcome_note"] == "scored automatically"
    note = team.inbox("ana")["items"][0]["text"]
    assert "AAA" in note and "right" in note and "+15.0%" in note
    assert ep.auto_score(lambda s: {"history": hist[s]}, lambda s: [])["scored"] == 0              # already scored
    def broken(s):
        raise RuntimeError("Yahoo down")
    assert ep.auto_score(broken, lambda s: [])["failed"][0]["symbol"] == "BBB"


def test_lessons_for_the_same_issuer(fund_db):
    p = _closed("BRK.B")
    m = pm.save(p, "ana", "analyst", {**GOOD, "lessons": ["Insurance float cycles matter more than buybacks"]}, pm.facts_from(WIN, p))
    pm.submit(m["id"], "ana", "analyst")
    assert pm.lessons_for("BRK-A")["post_mortems"] == []                                       # not signed off yet
    pm.review(m["id"], "boss", True)
    got = pm.lessons_for("BRK-A")["post_mortems"]
    assert len(got) == 1 and got[0]["lessons"] == ["Insurance float cycles matter more than buybacks"]
    assert got[0]["signed_excess"] == WIN["signed_excess"]
    assert pm.lessons_for("AAPL")["post_mortems"] == []


def test_routes(env):                                                     # noqa: F811
    from api import pitches, team
    for m in (pm, team):
        m._ready.clear()
    c, _ = env
    p = pitches.create("XYZ", "XYZ long", "analyst", BODY)
    pitches.transition(p["id"], "analyst", "submitted")
    pitches.transition(p["id"], "pm", "approved", "", 100.0, None)
    assert c["pm"].post(f"/api/v1/pitches/{p['id']}/close").status_code == 200
    box = c["analyst"].get("/api/v1/team/inbox").json()
    assert box["unread"] >= 1 and any("post-mortem is due" in i["text"] for i in box["items"])
    assert c["analyst"].get("/api/v1/post-mortems/lessons?symbol=XYZ").json() == {"symbol": "XYZ", "post_mortems": []}
    assert c["analyst"].get("/api/v1/post-mortems/lessons?symbol=bad sym").status_code == 400
