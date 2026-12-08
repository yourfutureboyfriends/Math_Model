"""Trade-error log (api/trade_errors.py): report → compliance review (not the reporter) → reimbursement → close; gains stay
with the fund and are never netted; late and overdue errors are flagged."""
from datetime import date

import pytest

from api import trade_errors as te
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    te._ready.clear()
    yield p
    te._ready.clear()


def test_validation(fund_db):
    with pytest.raises(ValueError, match="kind"):
        te.report("pm1", "2026-11-20", "typo", "human", "x", 10)
    with pytest.raises(ValueError, match="cause"):
        te.report("pm1", "2026-11-20", "duplicate", "gremlins", "x", 10)
    with pytest.raises(ValueError, match="describe"):
        te.report("pm1", "2026-11-20", "duplicate", "human", "  ", 10)
    with pytest.raises(ValueError, match="future"):
        te.report("pm1", "2999-01-01", "duplicate", "human", "x", 10)
    with pytest.raises(ValueError, match="order #999"):
        te.report("pm1", "2026-11-20", "duplicate", "human", "x", 10, order_id=999)


def test_manager_loss_must_be_reimbursed_before_closing(fund_db):
    e = te.report("pm1", "2026-11-20", "wrong_side", "human", "Sold instead of bought 100 ISF.L", 412.5, symbol="isf.l",
                  correction="Bought back 200")
    assert e["status"] == "reported" and e["symbol"] == "ISF.L" and e["owed_to_fund"] is None
    with pytest.raises(PermissionError):
        te.review(e["id"], "pm1", "manager", "own error")                 # not the reporter
    with pytest.raises(ValueError, match="can't be left with the fund"):
        te.review(e["id"], "cco", "fund", "fund pays")
    with pytest.raises(ValueError, match="after compliance reviews"):
        te.close(e["id"], "cco")
    e = te.review(e["id"], "cco", "manager", "keying error by the PM", confirmed_cost=420.0)
    assert e["owed_to_fund"] == 420.0 and e["outstanding"] == 420.0
    with pytest.raises(ValueError, match="420.00 is still owed"):
        te.close(e["id"], "cco")
    te.reimburse(e["id"], "pm1", 400.0, "2026-11-25", "MGMT-0001")
    with pytest.raises(ValueError, match="20.00 is still owed"):
        te.close(e["id"], "cco")
    e = te.reimburse(e["id"], "pm1", 20.0, "2026-11-26", "MGMT-0002")
    assert e["reimbursed"] == 420.0 and e["outstanding"] == 0
    assert te.close(e["id"], "cco")["status"] == "closed"
    with pytest.raises(ValueError, match="already closed"):
        te.close(e["id"], "cco")


def test_gains_stay_with_the_fund_and_are_not_netted(fund_db):
    loss = te.report("pm1", "2026-11-20", "duplicate", "broker", "Broker filled twice", 300)
    gain = te.report("pm1", "2026-11-21", "wrong_quantity", "human", "Bought 50 more than intended", -120)
    te.review(loss["id"], "cco", "broker", "broker's duplicate fill")
    g = te.review(gain["id"], "cco", "manager", "the gain stays with the fund")
    assert g["owed_to_fund"] == 0 and g["outstanding"] == 0
    with pytest.raises(ValueError, match="nothing is owed"):
        te.reimburse(gain["id"], "pm1", 10, "2026-11-25", "x")
    assert te.close(gain["id"], "cco")["status"] == "closed"         # a gain closes with nothing owed
    s = te.overview(date(2026, 11, 29))["summary"]
    assert s["losses_ytd"] == 300 and s["gains_ytd"] == 120 and s["owed_to_fund"] == 300   # not 180: no netting
    assert s["by_cause"]["broker"] == 1 and s["open"] == 1


def test_late_and_overdue(fund_db, monkeypatch):
    e = te.report("pm1", "2026-11-20", "missed", "system", "Rebalance order not sent", 50)
    with te._conn() as c:
        c.execute("UPDATE trade_errors SET reported_at = '2026-11-25T09:00:00+00:00' WHERE id = ?", (e["id"],))
    row = te.overview(date(2026, 12, 30))["errors"][0]
    assert row["late"] is True and row["overdue"] is True and row["open_days"] == 35
    assert te.business_days_between(date(2026, 11, 20), date(2026, 11, 23)) == 1      # Friday → Monday
    assert te.overview(date(2026, 12, 30))["summary"]["overdue"] == 1


def test_routes(env):                                                              # noqa: F811
    c, _ = env
    te._ready.clear()
    # today, not a fixed date: "this year" counts would drop a 2026 error from January 2027 (§91)
    r = c["analyst"].post("/api/v1/trade-errors", json={"trade_date": date.today().isoformat(), "kind": "wrong_book", "cause": "human",
                                                        "description": "Booked to Macro instead of Trend", "cost": 0})
    assert r.status_code == 200
    eid = r.json()["id"]
    assert c["pm"].post(f"/api/v1/trade-errors/{eid}/review", json={"bearer": "manager", "note": "x"}).status_code == 403
    r = c["risk"].post(f"/api/v1/trade-errors/{eid}/review", json={"bearer": "manager", "note": "re-booked, no cost"})
    assert r.status_code == 200 and r.json()["status"] == "reviewed"
    assert c["risk"].post(f"/api/v1/trade-errors/{eid}/close").json()["status"] == "closed"
    o = c["pm"].get("/api/v1/trade-errors").json()
    assert o["errors"][0]["id"] == eid and o["summary"]["count_ytd"] >= 1 and "wrong_book" in o["kinds"]
    assert c["analyst"].post("/api/v1/trade-errors", json={"trade_date": "2026-11-20", "kind": "bad", "cause": "human",
                                                            "description": "x", "cost": 1}).status_code == 400
