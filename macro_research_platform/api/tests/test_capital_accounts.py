"""Investor capital accounts (api/capital_accounts.py): the monthly roll-forward with management and performance fees
on each account's own high-water mark, dealing conventions, redemptions and December crystallisation, four-eyes
approval, statements and the routes."""
from __future__ import annotations

import pytest

from api import capital_accounts as ca
from api.tests.test_oms_http import env  # noqa: F401

T = {"management": 0.012, "performance": 0.20, "hurdle": 0.0}
INV = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]


def flow(i, kind, month, amount=None):
    return {"investor_id": i, "kind": kind, "month": month, "amount": amount}


def rows(res, i):
    return {r["month"]: r for r in res["accounts"][i]["rows"]}


def test_roll_fees_and_late_investor():
    res = ca.roll(INV, [flow(1, "subscription", "2026-01", 1_000_000), flow(2, "subscription", "2026-02", 500_000)],
                  {"2026-01": 0.02, "2026-02": -0.01}, T)
    a, b = rows(res, 1), rows(res, 2)
    jan = a["2026-01"]
    assert (jan["management_fee"], jan["gross_pnl"], jan["performance_fee"], jan["closing"]) == (1000.0, 20000.0, 3800.0, 1015200.0)
    assert jan["net_return"] == pytest.approx(0.0152)
    feb = a["2026-02"]
    assert feb["performance_fee"] == pytest.approx(-2241.8) and feb["closing"] == pytest.approx(1006232.8)   # accrual falls back
    assert "2026-01" not in b and b["2026-02"]["closing"] == 494500.0 and b["2026-02"]["performance_fee"] == 0   # own HWM: no fee on A's gains
    assert res["through"] == "2026-02" and res["stopped"] is None


def test_redemption_and_december_crystallise():
    g = {f"2026-{m:02d}": 0.01 for m in range(10, 13)} | {"2027-01": 0.01}
    res = ca.roll(INV, [flow(1, "subscription", "2026-10", 100_000), flow(2, "subscription", "2026-10", 100_000),
                        flow(2, "redemption", "2026-11", 50_000), flow(1, "redemption", "2027-01")], g, T)
    a, b = rows(res, 1), rows(res, 2)
    nov = b["2026-11"]
    assert nov["redemption"] == 50000 and nov["crystallised"] > 0                  # the redeemed part's fee is paid
    dec = a["2026-12"]
    assert dec["crystallised"] > 0 and dec["closing"] == pytest.approx(dec["opening"] + dec["gross_pnl"] - dec["management_fee"] - dec["performance_fee"])
    jan = a["2027-01"]
    assert jan["redemption"] == pytest.approx(jan["opening"] + jan["gross_pnl"] - jan["management_fee"] - jan["performance_fee"], abs=0.02)
    assert jan["closing"] == 0                                                     # redeemed in full
    hw = ca.roll([INV[0]], [flow(1, "subscription", "2026-12", 100), flow(1, "redemption", "2027-01", 500)],
                 {"2026-12": 0.0, "2027-01": 0.0}, T)
    assert hw["problems"] and "more than the account" in hw["problems"][0]


def test_stops_where_returns_stop():
    res = ca.roll(INV, [flow(1, "subscription", "2026-01", 100), flow(1, "subscription", "2026-04", 100)],
                  {"2026-01": 0.0, "2026-03": 0.0}, None)
    assert res["through"] == "2026-01" and "no fund return for 2026-02" in res["stopped"]
    res = ca.roll(INV, [flow(1, "subscription", "2026-01", 100), flow(1, "subscription", "2026-02", 100)], {"2026-01": 0.0}, None)
    assert "2026-02 isn't complete yet" in res["stopped"]
    assert res["accounts"][1]["rows"][0]["management_fee"] == 0                 # no terms: no fees


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    ca._ready.clear()
    yield p
    ca._ready.clear()


def test_register_and_four_eyes(fund_db):
    i = ca.add_investor("Family Office One", "pm1", reference="LP-001", management=0.01)
    with pytest.raises(ValueError, match="already"):
        ca.add_investor("family office one", "pm1")
    with pytest.raises(ValueError, match="between"):
        ca.add_investor("X Ltd", "pm1", performance=20)
    with pytest.raises(ValueError, match="needs an amount"):
        ca.record_flow(i["id"], "subscription", "2026-10", None, "pm1")
    f = ca.record_flow(i["id"], "subscription", "2026-10", 250_000, "pm1")
    with pytest.raises(PermissionError):
        ca.decide_flow(f["id"], "pm1", True)
    assert ca.decide_flow(f["id"], "cco", True)["status"] == "approved"
    with pytest.raises(ValueError, match="already approved"):
        ca.decide_flow(f["id"], "cco", False)
    assert [x["investor"] for x in ca.flows("approved")] == ["Family Office One"]


def test_routes_and_statement(env, monkeypatch):                               # noqa: F811
    c, _ = env
    ca._ready.clear()
    monkeypatch.setattr(ca, "monthly_gross", lambda today=None: {"2026-09": 0.01, "2026-10": 0.02})
    assert c["analyst"].get("/api/v1/capital").status_code == 403              # investor identities are confidential
    i = c["pm"].post("/api/v1/capital/investors", json={"name": "Seed LP", "reference": "S-1"}).json()
    f = c["pm"].post("/api/v1/capital/flows", json={"investor_id": i["id"], "kind": "subscription", "month": "2026-09", "amount": 1_000_000}).json()
    assert c["pm"].post(f"/api/v1/capital/flows/{f['id']}/approve").status_code == 403
    assert c["risk"].post(f"/api/v1/capital/flows/{f['id']}/approve").json()["status"] == "approved"
    o = c["pm"].get("/api/v1/capital").json()
    assert o["through"] == "2026-10" and o["investors"][0]["balance"] > 1_000_000 and o["paper"] is True
    s = c["pm"].get(f"/api/v1/capital/investors/{i['id']}/statement?month=2026-10").json()
    assert s["itd"]["subscriptions"] == 1_000_000 and s["month_figures"]["opening"] > 1_000_000
    page = c["risk"].get(f"/api/v1/capital/investors/{i['id']}/statement/page")
    assert page.status_code == 200 and "capital statement" in page.text and "Seed LP" in page.text
    assert c["pm"].get(f"/api/v1/capital/investors/{i['id']}/statement?month=2026-12").status_code == 400
    assert c["pm"].get("/api/v1/capital/investors/999/statement").status_code == 404


def test_issue_freezes_and_closes_the_month(fund_db, monkeypatch):
    from api import pricing_checks
    gross = {"2026-08": 0.01, "2026-09": 0.02, "2026-10": -0.01}
    monkeypatch.setattr(ca, "monthly_gross", lambda today=None: dict(gross))
    held = []
    monkeypatch.setattr(pricing_checks, "open_on_or_before", lambda day: list(held))
    i = ca.add_investor("Seed LP", "pm1")
    f = ca.record_flow(i["id"], "subscription", "2026-08", 100_000, "pm1")
    with pytest.raises(ValueError, match="wait for compliance"):
        ca.issue("2026-08", "cco")
    ca.decide_flow(f["id"], "cco", True)
    with pytest.raises(ValueError, match="2026-08 comes first"):
        ca.issue("2026-09", "cco")
    held.append({"symbol": "DDD"})
    with pytest.raises(ValueError, match="pricing exception"):
        ca.issue("2026-08", "cco")
    held.clear()
    assert ca.issue("2026-08", "cco")["statements"] == 1
    before = ca.statement(i["id"], "2026-08")
    assert before["status"] == "issued" and before["issued_by"] == "cco"
    gross["2026-08"] = 0.05                                                   # a later NAV correction
    assert ca.statement(i["id"], "2026-08")["itd"]["closing"] == before["itd"]["closing"]   # the issued one stands
    assert ca.statement(i["id"], "2026-09")["status"] == "draft"
    with pytest.raises(ValueError, match="issued to 2026-08"):
        ca.record_flow(i["id"], "subscription", "2026-08", 5, "pm1")
    late = ca.record_flow(i["id"], "subscription", "2026-09", 5, "pm1")
    with pytest.raises(ValueError, match="already issued"):
        ca.issue("2026-08", "cco")
    ca.decide_flow(late["id"], "cco", True)
    with pytest.raises(ValueError, match="can't be issued yet"):
        ca.issue("2026-11", "cco")
    assert ca.issue("2026-09", "cco")["month"] == "2026-09"
    with pytest.raises(ValueError, match="issued to 2026-09"):            # a flow recorded earlier can't be approved into it
        p = ca.record_flow(i["id"], "redemption", "2026-10", None, "pm1")
        with ca._conn() as c:
            c.execute("UPDATE capital_flows SET month = '2026-09' WHERE id = ?", (p["id"],))
        ca.decide_flow(p["id"], "cco", True)
    o = ca.overview()
    assert [m["month"] for m in o["issued"]] == ["2026-08", "2026-09"] and o["next_to_issue"] == "2026-10"
    assert "Draft" in ca.render_statement(ca.statement(i["id"], "2026-10")) and "Issued" in ca.render_statement(ca.statement(i["id"], "2026-09"))


def test_issue_route_is_compliance_only(env, monkeypatch):                     # noqa: F811
    c, _ = env
    ca._ready.clear()
    monkeypatch.setattr(ca, "monthly_gross", lambda today=None: {"2026-09": 0.01})
    i = c["pm"].post("/api/v1/capital/investors", json={"name": "Route LP"}).json()
    f = c["pm"].post("/api/v1/capital/flows", json={"investor_id": i["id"], "kind": "subscription", "month": "2026-09", "amount": 10}).json()
    c["risk"].post(f"/api/v1/capital/flows/{f['id']}/approve")
    assert c["pm"].post("/api/v1/capital/issue", json={"month": "2026-09"}).status_code == 403
    r = c["risk"].post("/api/v1/capital/issue", json={"month": "2026-09"})
    assert r.status_code == 200 and r.json()["statements"] == 1
    assert c["pm"].get(f"/api/v1/capital/investors/{i['id']}/statement?month=2026-09").json()["status"] == "issued"
