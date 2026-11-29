"""Share classes (api/capital_accounts.py): each class's fees apply unless an investor has its own (a side letter);
minimum first and later subscriptions; closed classes take no new investors; terms and an investor's class are fixed
once money is invested."""
import pytest

from api import capital_accounts as ca
from api.tests.test_capital_accounts import fund_db  # noqa: F401
from api.tests.test_oms_http import env  # noqa: F401


def test_terms_precedence_side_letter_class_fund(fund_db, monkeypatch):            # noqa: F811
    founders = ca.add_class("Founders", "pm1", management=0.01, performance=0.10, min_initial=250_000, min_additional=50_000)
    a = ca.add_investor("Seed LP", "pm1", class_id=founders["id"])
    b = ca.add_investor("Side Letter LP", "pm1", class_id=founders["id"], performance=0.05)
    c = ca.add_investor("Plain LP", "pm1")
    inv = {i["id"]: i for i in ca.investors()}
    assert (inv[a["id"]]["management"], inv[a["id"]]["performance"], inv[a["id"]]["class_name"]) == (0.01, 0.10, "Founders")
    assert inv[b["id"]]["performance"] == 0.05 and inv[b["id"]]["management"] == 0.01 and inv[b["id"]]["side_letter"]
    assert inv[c["id"]]["management"] is None                                   # the fund's terms apply in the roll
    res = ca.roll(ca.investors(), [{"investor_id": a["id"], "kind": "subscription", "month": "2026-01", "amount": 1_000_000},
                                   {"investor_id": c["id"], "kind": "subscription", "month": "2026-01", "amount": 1_000_000}],
                  {"2026-01": 0.02}, {"management": 0.015, "performance": 0.20, "hurdle": 0.0})
    ra, rc = res["accounts"][a["id"]]["rows"][0], res["accounts"][c["id"]]["rows"][0]
    assert ra["management_fee"] == pytest.approx(1_000_000 * 0.01 / 12, abs=0.01) and rc["management_fee"] == pytest.approx(1_000_000 * 0.015 / 12, abs=0.01)
    assert ra["performance_fee"] < rc["performance_fee"]                       # 10% versus the fund's 20%


def test_minimums_closing_and_locks(fund_db):                                      # noqa: F811
    k = ca.add_class("A", "pm1", min_initial=100_000, min_additional=10_000)
    with pytest.raises(ValueError, match="already a class"):
        ca.add_class("a", "pm1")
    i = ca.add_investor("LP One", "pm1", class_id=k["id"])
    with pytest.raises(ValueError, match="first subscription of at least 100,000"):
        ca.record_flow(i["id"], "subscription", "2026-10", 50_000, "pm1")
    f = ca.record_flow(i["id"], "subscription", "2026-10", 100_000, "pm1")
    with pytest.raises(ValueError, match="later subscription of at least 10,000"):
        ca.record_flow(i["id"], "subscription", "2026-11", 5_000, "pm1")
    ca.record_flow(i["id"], "redemption", "2026-11", 5_000, "pm1")             # minimums are for subscriptions
    assert ca.update_class_terms(k["id"], 0.02, 0.2, 0.0)["management"] == 0.02   # nothing invested yet: allowed
    ca.decide_flow(f["id"], "cco", True)
    with pytest.raises(ValueError, match="terms can't change"):
        ca.update_class_terms(k["id"], 0.01, 0.2, 0.0)
    b = ca.add_class("B", "pm1")
    with pytest.raises(ValueError, match="already invested"):
        ca.assign_class(i["id"], b["id"])
    ca.set_class_open(k["id"], False)
    with pytest.raises(ValueError, match="closed to new investors"):
        ca.add_investor("Late LP", "pm1", class_id=k["id"])
    j = ca.add_investor("Late LP", "pm1")
    assert ca.assign_class(j["id"], b["id"])["class_name"] == "B"
    assert ca.assign_class(j["id"], None)["class_name"] is None
    assert {x["name"]: x["in_use"] for x in ca.classes()} == {"A": True, "B": False}


def test_routes_and_statement(env, monkeypatch):                                   # noqa: F811
    c, _ = env
    ca._ready.clear()
    monkeypatch.setattr(ca, "monthly_gross", lambda today=None: {"2026-09": 0.01})
    assert c["analyst"].post("/api/v1/capital/classes", json={"name": "X"}).status_code == 403
    k = c["pm"].post("/api/v1/capital/classes", json={"name": "Institutional", "management": 0.0075, "min_initial": 1_000_000}).json()
    i = c["pm"].post("/api/v1/capital/investors", json={"name": "Pension Fund", "class_id": k["id"]}).json()
    r = c["pm"].post("/api/v1/capital/flows", json={"investor_id": i["id"], "kind": "subscription", "month": "2026-09", "amount": 500_000})
    assert r.status_code == 400 and "at least 1,000,000" in r.json()["detail"]
    f = c["pm"].post("/api/v1/capital/flows", json={"investor_id": i["id"], "kind": "subscription", "month": "2026-09", "amount": 2_000_000}).json()
    c["risk"].post(f"/api/v1/capital/flows/{f['id']}/approve")
    o = c["pm"].get("/api/v1/capital").json()
    cls = next(x for x in o["classes"] if x["name"] == "Institutional")
    assert cls["investors"] == 1 and cls["balance"] > 2_000_000 and cls["in_use"]
    assert c["pm"].put(f"/api/v1/capital/classes/{k['id']}/terms", json={"management": 0.01}).status_code == 400
    assert c["pm"].post(f"/api/v1/capital/classes/{k['id']}/close").json()["open"] is False
    s = c["pm"].get(f"/api/v1/capital/investors/{i['id']}/statement?month=2026-09").json()
    assert s["investor"]["class"] == "Institutional" and s["terms"]["management"] == 0.0075
    page = c["pm"].get(f"/api/v1/capital/investors/{i['id']}/statement/page?month=2026-09").text
    assert "Institutional class" in page
