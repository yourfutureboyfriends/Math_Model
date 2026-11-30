"""Annual compliance report (api/compliance_report.py): a year's activity from every register; compliance prepares with
its conclusions, the PM acknowledges (not the preparer, only after the year), the report is frozen and printable."""
import pytest

from api import compliance_report as cr
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import breaches, compliance_calendar, conflicts, funds, trade_errors
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    monkeypatch.setattr(compliance_calendar, "calendar", lambda today=None, sources=None: {"items": [
        {"area": "Liquidity stress test", "title": "No run recorded yet", "status": "overdue", "due": None}], "counts": {}})
    for m in (breaches, conflicts, trade_errors, cr):
        m._ready.clear()
    yield p
    for m in (breaches, conflicts, trade_errors, cr):
        m._ready.clear()


def test_compiles_the_year(fund_db):
    from api import breaches, conflicts, trade_errors
    b = breaches.record("pm1", "regulatory", "Late report", "Filed late", "2025-06-02", "2025-06-03")
    breaches.assess(b["id"], "cco", "material", True, "Reporting rules", "Daily check", "2025-07-01")
    breaches.record("pm1", "internal_policy", "Other year", "x", "2024-01-02", "2024-01-03")          # not in 2025
    trade_errors.report("pm1", "2025-03-04", "wrong_side", "human", "Sold instead of bought", 400)
    trade_errors.report("pm1", "2025-05-04", "wrong_quantity", "human", "Bought too many", -50)
    conflicts.raise_conflict("an1", "Spouse at XYZ", "personal_trading", "an1, XYZ", "Spouse is CFO")
    with conflicts._conn() as c:
        c.execute("UPDATE conflicts SET raised_at = '2025-02-01T09:00:00+00:00'")
    conflicts.log_gift("an1", "2025-04-01", "received", "hospitality", "Broker A", "Dinner", 80)
    big = conflicts.log_gift("an1", "2025-04-02", "received", "gift", "Broker B", "Watch", 400)
    conflicts.decide_gift(big["id"], "cco", False, "Returned")
    d = cr.compile_year(2025)
    s = d["sections"]
    assert s["breaches"]["count"] == 1 and s["breaches"]["reportable"] == 1 and s["breaches"]["notified"] == 0
    assert s["trade_errors"]["count"] == 2 and s["trade_errors"]["losses"] == 400 and s["trade_errors"]["gains_kept_by_fund"] == 50
    assert s["conflicts"]["raised"] == 1 and s["conflicts"]["gifts"]["value_received"] == 80          # the declined watch isn't counted
    assert s["conflicts"]["gifts"]["by_status"] == {"recorded": 1, "declined": 1}
    assert s["personal_trading"]["requests"] == 0 and s["best_execution"]["reviews"] == []        # registers never used: empty
    assert s["open_now"]["items"][0]["title"] == "No run recorded yet" and d["partial"] is False
    with pytest.raises(ValueError):
        cr.compile_year(2999)


def test_prepare_acknowledge_and_page(fund_db):
    with pytest.raises(ValueError, match="conclusions"):
        cr.prepare(2025, "cco", " ")
    r = cr.prepare(2025, "cco", "Arrangements worked; one reportable breach, fixed. Add an ETF check.")
    assert r["status"] == "draft"
    with pytest.raises(PermissionError):
        cr.acknowledge(2025, "cco", "")
    r = cr.acknowledge(2025, "pm1", "Reviewed with the board")
    assert r["status"] == "acknowledged" and r["acknowledged_by"] == "pm1"
    with pytest.raises(ValueError, match="already acknowledged"):
        cr.prepare(2025, "cco", "again")
    page = cr.render(r, "Moriah")
    assert "Moriah — annual compliance report 2025" in page and "Acknowledged by pm1" in page and "Add an ETF check" in page
    from datetime import date
    cur = date.today().year
    cr.prepare(cur, "cco", "To date")
    with pytest.raises(ValueError, match="hasn't ended"):
        cr.acknowledge(cur, "pm1", "")
    assert "figures are to date" in cr.render(cr.get(cur), "Moriah")


def test_routes(env, monkeypatch):                                                    # noqa: F811
    c, _ = env
    cr._ready.clear()
    monkeypatch.setattr(cr, "compile_year", lambda y: {"year": y, "compiled_at": "x", "partial": False, "sections": {}})
    assert c["analyst"].get("/api/v1/compliance/annual-report").status_code == 403
    assert c["pm"].post("/api/v1/compliance/annual-report/2025/prepare", json={"conclusions": "x"}).status_code == 403
    assert c["risk"].post("/api/v1/compliance/annual-report/2025/prepare", json={"conclusions": "Worked well"}).json()["status"] == "draft"
    assert c["risk"].post("/api/v1/compliance/annual-report/2025/acknowledge", json={"note": ""}).status_code == 403
    assert c["pm"].post("/api/v1/compliance/annual-report/2025/acknowledge", json={"note": "Noted"}).json()["status"] == "acknowledged"
    page = c["pm"].get("/api/v1/compliance/annual-report/2025/page")
    assert page.status_code == 200 and "annual compliance report 2025" in page.text
    assert c["pm"].get("/api/v1/compliance/annual-report/2019").status_code == 404
