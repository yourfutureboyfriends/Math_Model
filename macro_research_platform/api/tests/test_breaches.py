"""Compliance breaches register (api/breaches.py): record (optionally from a hard-limit event, once) → compliance
assesses severity, reportability and remediation (never the recorder) → a reportable breach is notified before it can
close; unrecorded hard-limit breaches are suggested; late assessment, overdue remediation and un-notified reportable
breaches are flagged."""
from datetime import date, timedelta

import pytest

from api import breaches as br
from api import limit_monitor
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    br._ready.clear()
    limit_monitor._ready.clear()
    yield p
    br._ready.clear()
    limit_monitor._ready.clear()


def _breach_event():
    ev = limit_monitor.observe({"limits": [{"metric": "single_name", "label": "Largest single name", "status": "BREACH",
                                           "value": 0.17, "soft": 0.10, "hard": 0.15, "unit": "% NAV"}]}, 1e6, "test")
    return ev[0]["id"]


def test_record_validation_and_limit_events(fund_db):
    with pytest.raises(ValueError, match="kind"):
        br.record("pm1", "oops", "t", "d", "2026-11-01", "2026-11-02")
    with pytest.raises(ValueError, match="found before it happened"):
        br.record("pm1", "regulatory", "t", "d", "2026-11-05", "2026-11-02")
    eid = _breach_event()
    assert [s["id"] for s in br.suggestions()] == [eid]
    b = br.record("pm1", "investment_limit", "Single name over 15%", "MSFT reached 17% of NAV after the rally", "2026-11-20", "2026-11-20",
                  impact="Concentration above the hard limit for a day", limit_event_id=eid)
    assert b["status"] == "recorded" and br.suggestions() == []                      # recorded: no longer suggested
    with pytest.raises(ValueError, match="already recorded"):
        br.record("pm1", "investment_limit", "again", "d", "2026-11-20", "2026-11-20", limit_event_id=eid)
    with pytest.raises(ValueError, match="isn't a hard-limit breach"):
        br.record("pm1", "investment_limit", "x", "d", "2026-11-20", "2026-11-20", limit_event_id=9999)


def test_assess_notify_close(fund_db):
    b = br.record("pm1", "fund_documents", "Bought an unapproved instrument", "Bought a leveraged ETF outside the offering terms",
                  "2026-11-10", "2026-11-12", cost=1200.0, cause="Instrument list not checked")
    with pytest.raises(PermissionError):
        br.assess(b["id"], "pm1", "material", False, "x", "x", "2026-12-15")
    with pytest.raises(ValueError, match="after compliance assesses"):
        br.close(b["id"], "cco", "done")
    b = br.assess(b["id"], "cco", "significant", True, "Breach of the fund's investment restrictions affecting investors (SUP 15.3)",
                  "Sell the position; add the instrument check to pre-trade", "2026-12-15")
    assert br.get(b["id"], today=date(2026, 11, 20))["flags"] == ["reportable: notify the regulator"]   # a fixed day, not the clock
    with pytest.raises(ValueError, match="record the notification"):
        br.close(b["id"], "cco", "sold")
    with pytest.raises(ValueError, match="before the breach was found"):
        br.notify(b["id"], "cco", "2026-11-11", "FCA-123")
    b = br.notify(b["id"], "cco", "2026-11-13", "FCA Connect ref 123")
    assert br.get(b["id"], today=date(2026, 11, 20))["flags"] == [] and b["notified_on"] == "2026-11-13"
    assert br.get(b["id"], today=date(2026, 12, 20))["flags"] == ["remediation overdue (due 2026-12-15)"]
    assert br.close(b["id"], "cco", "Sold 14 Nov; pre-trade now checks the approved list")["status"] == "closed"
    minor = br.record("pm1", "internal_policy", "Late attestation", "Annual attestation filed 3 days late", "2026-02-03", "2026-02-03")
    # two weeks after it was recorded (recorded now), not a fixed day that the recording date overtakes
    assert br.get(minor["id"], today=date.today() + timedelta(days=14))["flags"] == ["not assessed within 5 business days"]
    br.assess(minor["id"], "cco", "minor", False, "Internal policy only; no client impact", "Reminder set", "2026-12-31")
    assert br.close(minor["id"], "cco", "Reminder in place")["status"] == "closed"         # not reportable: no notification needed
    s = br.overview(today=date(2026, 12, 20))["summary"]
    assert s["count_ytd"] == 2 and s["reportable_ytd"] == 1 and s["open"] == 0


def test_routes(env):                                                               # noqa: F811
    c, _ = env
    br._ready.clear()
    b = c["analyst"].post("/api/v1/compliance/breaches", json={"kind": "regulatory", "title": "Late transaction report",
                                                               "description": "A trade was reported a day late", "occurred_on": "2026-11-25",
                                                               "discovered_on": "2026-11-26"}).json()
    assert c["pm"].post(f"/api/v1/compliance/breaches/{b['id']}/assess", json={"severity": "minor", "reportable": False, "basis": "x",
                                                                              "remediation": "x", "remediation_due": "2026-12-31"}).status_code == 403
    r = c["risk"].post(f"/api/v1/compliance/breaches/{b['id']}/assess", json={"severity": "minor", "reportable": False,
                                                                             "basis": "Isolated, corrected next day", "remediation": "Check the reporting queue daily",
                                                                             "remediation_due": "2026-12-31"})
    assert r.status_code == 200 and r.json()["status"] == "assessed"
    o = c["analyst"].get("/api/v1/compliance/breaches").json()
    assert o["compliance"] is False and o["breaches"][0]["id"] == b["id"]
    assert c["risk"].post(f"/api/v1/compliance/breaches/{b['id']}/close", json={"note": "Daily check in place"}).json()["status"] == "closed"


def test_reassessment(fund_db):
    b = br.record("pm1", "regulatory", "Late report", "Filed late", "2026-11-02", "2026-11-03")
    br.assess(b["id"], "cco", "significant", False, "Thought minor", "Check queue", "2026-12-31")
    b = br.assess(b["id"], "cco", "minor", True, "On review: reportable under the reporting rules", "Check queue", "2026-12-31")
    assert b["severity"] == "minor" and b["reportable"] is True                      # re-assessed while open
    br.notify(b["id"], "cco", "2026-11-04", "FCA-1")
    with pytest.raises(ValueError, match="stays reportable"):
        br.assess(b["id"], "cco", "minor", False, "x", "x", "2026-12-31")
