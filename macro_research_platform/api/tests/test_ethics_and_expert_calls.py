"""Code-of-ethics reports (api/ethics.py) and the expert-call log (api/expert_calls.py)."""
from __future__ import annotations

from datetime import date

import pytest

from api import ethics as et
from api import expert_calls as ec
from api import personal_trading as pt
from api import restricted_list as rl
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds, team
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    for m in (et, ec, pt, rl, team):
        m._ready.clear()
    yield path
    for m in (et, ec, pt, rl, team):
        m._ready.clear()


def test_what_is_owed_and_when():
    q = et.last_quarter(date(2026, 11, 27))
    assert q[0] == "2026-Q3" and q[1] == date(2026, 10, 30)
    assert et.last_quarter(date(2027, 1, 15))[:2] == ("2026-Q4", date(2027, 1, 30))
    new = {o["kind"]: o for o in et.owed(date(2026, 11, 27), date(2026, 11, 20))}
    assert set(new) == {"initial_holdings"} and new["initial_holdings"]["due"] == "2026-11-30"   # joined after Q3 and the year
    old = {o["kind"]: o for o in et.owed(date(2027, 1, 10), date(2026, 1, 5))}
    assert old["annual_attestation"]["due"] == "2027-01-31" and old["annual_holdings"]["due"] == "2027-02-14"
    assert old["quarterly_transactions"]["period"] == "2026-Q4"


def test_filing_flags_and_review(fund_db):
    today = date(2026, 11, 27)
    et.first_seen("ana", date(2026, 1, 5))
    with pytest.raises(ValueError, match="every securities account"):
        et.file("ana", "initial_holdings", "initial", {}, today)
    rl.add("restricted", "XOM", "MNPI", "cco")
    h = et.file("ana", "initial_holdings", "initial", {"accounts": ["Broker 123"], "holdings": [{"symbol": "xom", "quantity": 10}]}, today)
    assert h["flags"] == ["holds XOM, which is on the restricted list"]
    # quarterly: a cleared and reported trade is fine; an unlisted one is flagged
    r = pt.request("ana", "MSFT", "BUY", 5, checks={"deny": None, "flags": [], "compliance_flags": []})
    pt.decide(r["id"], True, "", "cco", today=date(2026, 8, 3))
    pt.report(r["id"], "ana", 5, 400.0, "2026-08-04")
    pre = et.prefill_transactions("ana", "2026-Q3")
    assert pre == [{"date": "2026-08-04", "symbol": "MSFT", "side": "BUY", "quantity": 5.0, "price": 400.0, "preclearance_id": r["id"]}]
    tx = et.file("ana", "quarterly_transactions", "2026-Q3",
                 {"transactions": pre + [{"date": "2026-09-01", "symbol": "TSLA", "side": "SELL", "quantity": 2}]}, today)
    assert tx["flags"] == ["2026-09-01 SELL TSLA has no matching pre-clearance"]
    with pytest.raises(ValueError, match="no annual holdings report is owed"):
        et.file("ana", "annual_holdings", "2026", {"no_accounts": True}, today)
    st = {o["kind"]: o["state"] for o in et.status_for("ana", today)}
    assert st == {"initial_holdings": "filed", "quarterly_transactions": "filed"}
    with pytest.raises(PermissionError):
        et.review(tx["id"], "ana")
    with pytest.raises(ValueError, match="flags"):
        et.review(tx["id"], "cco")
    done = et.review(tx["id"], "cco", "TSLA sale was a gift transfer; cleared retroactively")
    assert done["reviewed_by"] == "cco"
    with pytest.raises(PermissionError, match="reviewed"):
        et.file("ana", "quarterly_transactions", "2026-Q3", {"no_transactions": True}, today)
    # attestation, a year later
    a = et.file("ana", "annual_attestation", "2026", {"affirm": True, "signature": "Ana Analyst"}, date(2027, 1, 10))
    assert a["body"]["statement"] == et.ATTESTATION and a["flags"] == []
    with pytest.raises(ValueError, match="sign"):
        et.file("ana", "annual_attestation", "2026", {"affirm": True}, date(2027, 1, 10))


def test_reminders_once(fund_db, monkeypatch):
    from api import team
    monkeypatch.setattr(et, "people", lambda: ["bob"])
    et.first_seen("bob", date(2026, 11, 1))
    sent = et.remind(date(2026, 11, 27))                       # initial due 11 Nov: overdue
    assert len(sent) == 1 and "overdue" in sent[0]["text"] and et.remind(date(2026, 11, 27)) == []
    assert team.inbox("bob")["items"][0]["kind"] == "notice"


CALL = {"held_on": "2026-11-20", "network": "GLG", "expert_role": "Former VP supply chain", "expert_employer": "Acme Corp",
        "employer_status": "former", "symbols": ["acme"], "topic": "", "attendees": ["ana"], "reminder_given": True,
        "mnpi": "no", "notes": "Discussed industry lead times and capacity, nothing company-specific."}


def test_expert_calls(fund_db, monkeypatch):
    monkeypatch.setattr(ec, "_notify_compliance", lambda call: None)
    today = date(2026, 11, 27)
    with pytest.raises(ValueError, match="reminder"):
        ec.log("ana", {**CALL, "reminder_given": False}, today)
    with pytest.raises(ValueError, match="future"):
        ec.log("ana", {**CALL, "held_on": "2026-12-01"}, today)
    clean = ec.log("ana", CALL, today)
    assert clean["flags"] == [] and clean["restricted"] == [] and clean["symbols"] == ["ACME"]
    risky = ec.log("ana", {**CALL, "employer_status": "current", "symbols": ["ACME", "BETA"], "mnpi": "unsure"}, today)
    assert risky["restricted"] == ["ACME", "BETA"] and len(risky["flags"]) == 3                 # current employee, MNPI, no chaperone
    beta = next(e for e in rl.entries() if e["symbol"] == "BETA")
    assert beta["reason"].startswith(f"Possible MNPI from expert call #{risky['id']}") and beta["added_by"] == f"expert-call:{risky['id']}"
    assert {c["id"] for c in ec.listing(unreviewed=True)} == {risky["id"], clean["id"]}
    with pytest.raises(PermissionError):
        ec.review(risky["id"], "ana", "fine")
    with pytest.raises(ValueError, match="flags"):
        ec.review(risky["id"], "cco", "")
    assert ec.review(risky["id"], "cco", "Restriction kept until the results on 3 Dec")["reviewed_by"] == "cco"


def test_routes(env):                                         # noqa: F811
    c, _ = env
    for m in (et, ec):
        m._ready.clear()
    mine = c["analyst"].get("/api/v1/compliance/ethics/mine").json()
    assert mine["obligations"][0]["kind"] == "initial_holdings" and mine["attestation"].startswith("I have read")
    r = c["analyst"].post("/api/v1/compliance/ethics", json={"kind": "initial_holdings", "period": "initial",
                                                             "body": {"no_accounts": True}})
    assert r.status_code == 200, r.text
    assert c["analyst"].get("/api/v1/compliance/ethics/overview").status_code == 403
    ov = c["risk"].get("/api/v1/compliance/ethics/overview").json()
    assert ov["to_review"][0]["id"] == r.json()["id"]
    assert c["risk"].post(f"/api/v1/compliance/ethics/{r.json()['id']}/review", json={"note": ""}).status_code == 200
    call = c["analyst"].post("/api/v1/compliance/expert-calls", json={**CALL, "held_on": date.today().isoformat(), "mnpi": "yes",
                                                                     "symbols": ["ZZZA"]})
    assert call.status_code == 200, call.text
    assert "flags" not in call.json() and call.json()["restricted_count"] == 1          # the analyst isn't shown the flags
    assert c["analyst"].get("/api/v1/compliance/check?symbol=ZZZA").json()["restricted"] is True
    allc = c["risk"].get("/api/v1/compliance/expert-calls").json()
    assert allc["compliance"] and allc["calls"][0]["flags"]
    assert c["analyst"].get("/api/v1/compliance/expert-calls").json()["compliance"] is False
