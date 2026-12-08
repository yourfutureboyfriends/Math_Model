"""Pricing exceptions behind the daily NAV (api/pricing_checks.py): missing, stale and implausible prices; accepting
a price; a four-eyes override that corrects that day's NAV; the factsheet held while the month-end NAV has open ones."""
from __future__ import annotations

from datetime import date

import pytest

from api import pricing_checks as pc
from api.tests.test_oms_http import env  # noqa: F401


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    pc._ready.clear()
    yield path
    pc._ready.clear()


CALM = [100 * (1 + (0.01 if i % 2 else -0.01)) for i in range(30)]          # ±1% a day


def test_checks():
    today = date(2026, 11, 27)                                                # a Friday
    assert pc.business_days_between(date(2026, 11, 20), today) == 5
    pos = [{"symbol": "AAA", "quantity": 10, "current_price": 100.0, "market_value": 1000.0},
           {"symbol": "BBB", "quantity": 5, "current_price": None, "market_value": 0.0},
           {"symbol": "CCC", "quantity": 5, "current_price": 50.0, "market_value": 250.0},
           {"symbol": "DDD", "quantity": 5, "current_price": 130.0, "market_value": 650.0},
           {"symbol": "DDD", "quantity": 5, "current_price": 130.0, "market_value": 650.0, "book": "Other"},
           {"symbol": "EEE", "quantity": 0, "current_price": None}]                   # closed: not checked
    closes = {"AAA": CALM, "CCC": CALM, "DDD": CALM[:-1] + [CALM[-2] * 1.3]}
    last = {"AAA": "2026-11-27", "CCC": "2026-11-20", "DDD": "2026-11-27"}
    found = {(e["symbol"], e["kind"]): e for e in pc.check(pos, lambda s: closes.get(s, []), lambda s: last.get(s), today)}
    assert set(found) == {("BBB", "missing"), ("CCC", "stale"), ("DDD", "jump")}
    assert "5 business days old" in found[("CCC", "stale")]["detail"]
    assert "+30.0% in a day" in found[("DDD", "jump")]["detail"] and found[("DDD", "jump")]["market_value"] == 1300.0   # both books


def test_accept_override_and_nav_correction(fund_db):
    from api import fund_store
    fund_store.record_nav({"date": "2026-11-27", "nav": 100_000.0, "currency": "USD"})
    fund_store.record_positions("2026-11-27", [{"symbol": "DDD", "book": "Macro", "quantity": 5, "market_value": 650.0, "current_price": 130.0},
                                               {"symbol": "DDD", "book": "Other", "quantity": 5, "market_value": 650.0, "current_price": 130.0}], "USD")
    rows = pc.record("2026-11-27", [{"symbol": "DDD", "kind": "jump", "detail": "+30%", "price_used": 130.0, "market_value": 1300.0},
                                    {"symbol": "AAA", "kind": "jump", "detail": "+12%", "price_used": 112.0, "market_value": 1120.0}])
    ddd, aaa = (next(r for r in rows if r["symbol"] == s) for s in ("DDD", "AAA"))
    assert len(pc.record("2026-11-27", [{"symbol": "DDD", "kind": "jump", "detail": "again", "price_used": 1, "market_value": 1}])) == 2
    with pytest.raises(ValueError, match="why"):
        pc.accept(aaa["id"], "cco", "")
    assert pc.accept(aaa["id"], "cco", "earnings beat, confirmed on the exchange")["status"] == "accepted"
    with pytest.raises(ValueError, match="source"):
        pc.propose(ddd["id"], 100.0, "", "bad print", "pm1")
    pc.propose(ddd["id"], 100.0, "exchange official close", "the vendor applied a split late", "pm1")
    with pytest.raises(PermissionError):
        pc.approve(ddd["id"], "pm1")
    done = pc.approve(ddd["id"], "cco")
    adj = 1300.0 * (100.0 / 130.0 - 1)
    assert done["status"] == "overridden" and done["nav_adjustment"] == pytest.approx(round(adj, 2))
    assert fund_store.nav_history()[-1]["nav"] == pytest.approx(100_000.0 + adj)
    assert sum(r["market_value"] for r in fund_store.position_snapshot("2026-11-27")["rows"]) == pytest.approx(1000.0)
    a = pc.adjustments("2026-11-27")[0]
    assert a["nav_before"] == 100_000.0 and a["by"] == "cco"
    assert pc.listing("2026-11-27", open_only=True) == []
    with pytest.raises(ValueError):
        pc.accept(ddd["id"], "cco", "too late now")


def test_factsheet_held_while_month_end_has_open_exceptions(fund_db):
    from api import factsheet as fs, fund_store
    fs._ready.clear()
    fund_store.record_nav({"date": "2026-10-30", "nav": 100_000.0, "currency": "USD"})
    pc.record("2026-10-30", [{"symbol": "CCC", "kind": "stale", "detail": "old", "price_used": 50.0, "market_value": 250.0}])
    fs.write_commentary("2026-10", "October: the book was flat; a stale price is being looked into before issue.", "ana")
    with pytest.raises(ValueError, match="open pricing exception"):
        fs.approve_and_issue("2026-10", "cco", {"month_complete": True, "month_end": "2026-10-31", "performance": {}})
    pc.accept(pc.listing("2026-10-30")[0]["id"], "cco", "halted line, last price is right")
    assert fs.approve_and_issue("2026-10", "cco", {"month_complete": True, "month_end": "2026-10-31", "performance": {"month": {}}})["status"] == "issued"
    fs._ready.clear()


def test_routes(env):                                                          # noqa: F811
    c, _ = env
    pc._ready.clear()
    rows = pc.record("2026-11-27", [{"symbol": "DDD", "kind": "jump", "detail": "+30%", "price_used": 130.0, "market_value": 1300.0}])
    eid = rows[0]["id"]
    got = c["analyst"].get("/api/v1/fund/pricing?open_only=true").json()
    assert got["exceptions"][0]["symbol"] == "DDD" and got["rules"]["jump_floor"] == 0.10
    assert c["analyst"].post(f"/api/v1/fund/pricing/{eid}/accept", json={"note": "fine really"}).status_code == 403
    assert c["pm"].post(f"/api/v1/fund/pricing/{eid}/propose", json={"price": 100, "source": "exchange close", "reason": "late split"}).status_code == 200
    assert c["pm"].post(f"/api/v1/fund/pricing/{eid}/approve").status_code == 403                       # risk approves
    r = c["risk"].post(f"/api/v1/fund/pricing/{eid}/approve")
    assert r.status_code == 200 and r.json()["status"] == "overridden"


def test_snapshot_step_records_what_it_finds(fund_db, monkeypatch):
    """The NAV snapshot's price-check step (fund._pricing_check): looks up closes and last dates, stores the day's
    exceptions and returns the open ones."""
    import asyncio
    from api.handlers import market_handler
    from api.routers import fund as fr

    async def closes(sym):
        return CALM[:-1] + [CALM[-2] * 1.5] if sym == "JMP" else CALM
    monkeypatch.setattr(market_handler, "_fetch_closes_literal", closes)
    monkeypatch.setattr(fr, "_last_bar_date", lambda s: date.today().isoformat())
    pos = [{"symbol": "JMP", "quantity": 1, "current_price": 150.0, "market_value": 150.0},
           {"symbol": "OK", "quantity": 1, "current_price": 100.0, "market_value": 100.0}]
    found = asyncio.run(fr._pricing_check(pos, date.today().isoformat()))
    assert [(e["symbol"], e["kind"]) for e in found] == [("JMP", "jump")]
