"""Compliance calendar (api/compliance_calendar.py): each register's outstanding items as overdue / due / ok, sorted
most urgent first, a failing source shown as an error line, nothing owed for periods before the fund started."""
from datetime import date

import pytest

from api import compliance_calendar as cc
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import annex_iv, best_execution, breaches, conflicts, funds, liquidity_stress, trade_errors
    p = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: p)
    for m in (annex_iv, best_execution, breaches, conflicts, liquidity_stress, trade_errors):
        m._ready.clear()
    yield p
    for m in (annex_iv, best_execution, breaches, conflicts, liquidity_stress, trade_errors):
        m._ready.clear()


def test_items_and_order(fund_db, monkeypatch):
    from api import breaches, conflicts, liquidity_stress, trade_errors
    monkeypatch.setattr(cc, "_fund_start", lambda: date(2026, 1, 15))
    today = date(2026, 11, 30)
    breaches.record("pm1", "regulatory", "Late report", "Filed late", "2026-11-02", "2026-11-03")
    with breaches._conn() as c:                                                   # recorded long ago: assessment overdue
        c.execute("UPDATE breaches SET recorded_at = '2026-11-03T09:00:00+00:00'")
    conflicts.raise_conflict("an1", "Spouse at XYZ", "personal_trading", "an1, XYZ", "Spouse is the CFO")
    trade_errors.report("pm1", "2026-11-20", "duplicate", "broker", "Filled twice", 50)
    liquidity_stress.record({"overall": "OK"}, "cco", "Fine")
    with liquidity_stress._conn() as c:
        c.execute("UPDATE liquidity_stress_runs SET run_at = '2025-12-20T10:00:00+00:00'")       # anniversary in 20 days
    src = [s for s in cc.SOURCES if s[1] in ("breaches", "conflicts", "trade-errors", "best-execution", "liquidity-stress", "regulatory-return")]
    r = cc.calendar(today, src)
    by = {(i["area"], i["status"]): i for i in r["items"]}
    assert ("Breaches", "overdue") in by and by[("Breaches", "overdue")]["count"] == 1
    assert by[("Conflicts & gifts", "due")]["title"] == "1 conflict(s) awaiting assessment"
    assert ("Trade errors", "due") in by
    assert by[("Best execution", "overdue")]["title"] == "2026-Q3 review to prepare and sign off"      # due 2026-10-30
    assert by[("Liquidity stress test", "due")]["due"] == "2026-12-20"
    assert by[("Regulatory return", "ok")]["title"].startswith("No Annex IV return owed yet")                     # 2025 ended before the start
    statuses = [i["status"] for i in r["items"]]
    assert statuses == sorted(statuses, key=cc.ORDER.get)                          # most urgent first


def test_nothing_owed_before_the_fund_started(fund_db, monkeypatch):
    monkeypatch.setattr(cc, "_fund_start", lambda: date(2026, 10, 26))
    today = date(2026, 11, 30)
    ax = cc._annex_iv(today)[0]
    assert ax["status"] == "ok" and "first covers 2026" in ax["title"] and ax["due"] == "2027-01-30"
    assert cc._best_execution(today)[0]["status"] == "ok"                          # Q3 ended before the fund started
    monkeypatch.setattr(cc, "_fund_start", lambda: date(2025, 3, 1))
    assert cc._annex_iv(date(2026, 3, 1))[0]["status"] == "overdue"                # 2025 return due 2026-01-30
    assert cc._annex_iv(date(2026, 1, 20))[0]["status"] == "due"


def test_a_failing_source_is_shown_not_hidden():
    def boom(today):
        raise RuntimeError("database locked")
    r = cc.calendar(date(2026, 11, 30), [("Pricing", "pricing-exceptions", boom)])
    assert r["items"][0]["status"] == "error" and "database locked" in r["items"][0]["detail"] and r["counts"]["error"] == 1


def test_route(env, monkeypatch):                                                     # noqa: F811
    c, _ = env
    monkeypatch.setattr(cc, "calendar", lambda today=None, sources=None: {"items": [], "counts": {}, "paper": True, "as_of": "x"})
    assert c["analyst"].get("/api/v1/compliance/calendar").status_code == 403
    assert c["pm"].get("/api/v1/compliance/calendar").json()["paper"] is True
    assert c["risk"].get("/api/v1/compliance/calendar").status_code == 200


def test_reminders_once_per_stage_and_weekly_when_overdue(fund_db, monkeypatch):
    from api import team
    sent = []
    monkeypatch.setattr(cc, "recipients", lambda: ["cco", "pm1"])
    monkeypatch.setattr(team, "notice", lambda u, target, text: sent.append((u, text)) or {"to": u})
    cal = lambda status: {"items": [
        {"area": "Best execution", "title": "2026-Q3 review to prepare and sign off", "status": status, "panel": "best-execution",
         "detail": "", "due": "2026-10-30", "count": None, "key": "best-execution:2026-Q3"},
        {"area": "Breaches", "title": "No breach needs action", "status": "ok", "panel": "breaches", "detail": "", "due": None, "count": None,
         "key": "breaches:ok"}]}
    assert len(cc.remind(date(2026, 10, 20), cal("due"))) == 2                       # both recipients, the ok item skipped
    assert "Due — Best execution: 2026-Q3 review to prepare and sign off (by 2026-10-30)" in sent[0][1]
    assert cc.remind(date(2026, 10, 25), cal("due")) == []                           # once while due
    assert len(cc.remind(date(2026, 11, 2), cal("overdue"))) == 2                    # once when it becomes overdue
    assert cc.remind(date(2026, 11, 5), cal("overdue")) == []
    assert len(cc.remind(date(2026, 11, 9), cal("overdue"))) == 2                    # again a week later
    monkeypatch.setattr(cc, "recipients", lambda: [])
    assert cc.remind(date(2026, 11, 20), cal("overdue")) == []                       # nobody to tell


def test_items_have_stable_keys(fund_db, monkeypatch):
    from api import trade_errors
    monkeypatch.setattr(cc, "_fund_start", lambda: date(2026, 1, 1))
    trade_errors.report("pm1", "2026-11-20", "duplicate", "broker", "Filled twice", 50)
    a = cc._trade_errors(date(2026, 11, 30))[0]["key"]
    trade_errors.report("pm1", "2026-11-21", "duplicate", "broker", "Filled twice again", 50)
    b = cc._trade_errors(date(2026, 11, 30))[0]
    assert b["title"].startswith("2 trade error") and b["key"] == a == "trade-errors:review"    # count changed, key didn't
    assert cc._best_execution(date(2026, 11, 30))[0]["key"] == "best-execution:2026-Q3"
