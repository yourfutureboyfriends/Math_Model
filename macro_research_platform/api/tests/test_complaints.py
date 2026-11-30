"""Investor complaints (api/complaints.py): record → compliance acknowledges (5 business days) → closes with the final
response, outcome, redress and root cause (8 weeks); overdue flags; in the compliance calendar and the annual report."""
from datetime import date

import pytest

from api import complaints as cp
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import capital_accounts, funds
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    for m in (cp, capital_accounts):
        m._ready.clear()
    yield p
    for m in (cp, capital_accounts):
        m._ready.clear()


def test_lifecycle_and_deadlines(fund_db):
    from api import capital_accounts as ca
    inv = ca.add_investor("Seed LP", "pm1")
    with pytest.raises(ValueError, match="channel"):
        cp.record("pm1", "2026-11-02", "Seed LP", "fax", "fees", "x")
    with pytest.raises(ValueError, match="no such investor"):
        cp.record("pm1", "2026-11-02", "Seed LP", "email", "fees", "x", investor_id=999)
    k = cp.record("pm1", "2026-11-02", "Seed LP (CFO)", "email", "statements", "October statement shows the wrong fee", investor_id=inv["id"])
    assert k["ack_due"] == "2026-11-09" and k["final_due"] == "2026-12-28"            # 5 business days; 8 weeks
    assert cp.get(k["id"], today=date(2026, 11, 10))["flags"] == ["acknowledgement overdue (due 2026-11-09)"]
    with pytest.raises(ValueError, match="acknowledge the complaint first"):
        cp.close(k["id"], "cco", "2026-11-20", "upheld", "x", "y")
    with pytest.raises(ValueError, match="before it was received"):
        cp.acknowledge(k["id"], "cco", "2026-11-01", "cco")
    cp.acknowledge(k["id"], "cco", "2026-11-04", "cco")
    assert cp.get(k["id"], today=date(2027, 1, 5))["flags"] == ["final response overdue (due 2026-12-28)"]
    with pytest.raises(ValueError, match="pays no redress"):
        cp.close(k["id"], "cco", "2026-11-20", "rejected", "x", "y", redress=10)
    k = cp.close(k["id"], "cco", "2026-11-20", "upheld", "Fee recalculated and statement reissued", "Fee rate keyed wrongly", redress=125.5)
    assert k["status"] == "closed" and k["flags"] == []
    s = cp.overview(date(2026, 12, 1))["summary"]
    assert s["count_ytd"] == 1 and s["upheld_ytd"] == 1 and s["redress_ytd"] == 125.5 and s["open"] == 0


def test_in_calendar_and_report(fund_db, monkeypatch):
    from api import compliance_calendar as cc, compliance_report as cr
    k = cp.record("pm1", "2026-09-01", "LP Two", "letter", "dealing", "Redemption paid late")
    items = cc._complaints(date(2026, 9, 10))
    assert items[0]["status"] == "overdue" and items[0]["key"] == "complaints:acknowledge"      # ack due 2026-09-08
    cp.acknowledge(k["id"], "cco", "2026-09-03", "cco")
    items = cc._complaints(date(2026, 9, 10))
    assert items[0]["status"] == "due" and items[0]["due"] == "2026-10-27"
    assert cc._complaints(date(2026, 10, 28))[0]["status"] == "overdue"                         # final response late
    cp.close(k["id"], "cco", "2026-11-02", "partly_upheld", "Interest paid on the delay", "Late administrator instruction", redress=40)
    assert cc._complaints(date(2026, 11, 3))[0]["status"] == "ok"
    sec = cr._complaints("2026")
    assert sec["count"] == 1 and sec["by_outcome"] == {"partly_upheld": 1} and sec["redress"] == 40 and sec["answered_late"] == 1


def test_routes(env):                                                                   # noqa: F811
    c, _ = env
    cp._ready.clear()
    assert c["analyst"].get("/api/v1/compliance/complaints").status_code == 403         # complaints name investors
    k = c["pm"].post("/api/v1/compliance/complaints", json={"received_on": "2026-11-27", "complainant": "Seed LP", "channel": "email",
                                                            "category": "service", "summary": "Slow replies"}).json()
    assert c["pm"].post(f"/api/v1/compliance/complaints/{k['id']}/acknowledge", json={"acknowledged_on": "2026-11-28", "handler": "pm"}).status_code == 403
    assert c["risk"].post(f"/api/v1/compliance/complaints/{k['id']}/acknowledge", json={"acknowledged_on": "2026-11-28", "handler": "risk"}).json()["status"] == "acknowledged"
    r = c["risk"].post(f"/api/v1/compliance/complaints/{k['id']}/close", json={"final_response_on": "2026-11-29", "outcome": "rejected",
                                                                              "response": "Replies within policy", "root_cause": "Expectation"})
    assert r.json()["status"] == "closed"
