"""The restricted list and watch list (api/restricted_list.py): matching by issuer (aliases, share classes, options),
expiry, version and change log, reasons kept from the desk, the pre-trade BLOCK on every order (even with no price
history), the silent watch-list review with a different reviewer, and the routes' access."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest

from api import restricted_list as rl
from api.tests.test_oms_http import env  # noqa: F401 — the order routes over HTTP with fake adapters


@pytest.fixture()
def fund_db(tmp_path, monkeypatch):
    from api import funds
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    rl._ready.clear()
    yield path
    rl._ready.clear()


def test_matching_by_issuer():
    assert rl.keys("BRK.B") >= {"BRK.B", "BRK-B", "BRK"}
    assert "AAPL" in rl.keys("AAPL  261218C00200000") and "AAPL" in rl.keys("AAPL261218P00150000")
    assert "SHEL" not in rl.keys("SHEL.L")                        # another listing is matched only through an alias


def test_add_check_expire_remove_and_version(fund_db):
    assert rl.check("NVDA") == {"symbol": "NVDA", "version": 0, "restricted": None, "watch": None}
    e = rl.add("restricted", "googl", "wall-crossed on a bond deal", "cco", aliases=["GOOG"])
    assert e["symbol"] == "GOOGL" and e["version"] == 1
    assert rl.check("GOOG")["restricted"]["id"] == e["id"]
    assert rl.check("GOOGL  270115C00200000")["restricted"]                # options on it too
    with pytest.raises(ValueError, match="already"):
        rl.add("restricted", "GOOG", "again", "cco")
    with pytest.raises(ValueError, match="reason"):
        rl.add("watch", "MSFT", "  ", "cco")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    rl.add("watch", "BRK.B", "unusual flow", "cco", expires_on=tomorrow)
    assert rl.check("BRK-A")["watch"] and not rl.check("BRK-A")["restricted"]
    assert rl.check("BRK-A", today=tomorrow)["watch"] is None             # expired entries stop matching
    with pytest.raises(ValueError, match="future"):
        rl.add("watch", "IBM", "x", "cco", expires_on=date.today().isoformat())
    pub = rl.public_view()
    assert [r["symbol"] for r in pub["restricted"]] == ["GOOGL"] and "reason" not in pub["restricted"][0]
    assert "BRK.B" not in str(pub)                                         # the watch list is not public
    out = rl.remove(e["id"], "deal closed and announced", "cco")
    assert out["removed_by"] == "cco" and rl.check("GOOG")["restricted"] is None
    h = rl.history()
    assert [x["action"] for x in h] == ["removed", "added", "added"] and h[0]["version"] == rl.version() == 3
    with pytest.raises(ValueError, match="why"):
        rl.remove(2, "", "cco")


def test_watch_review_needs_another_person(fund_db):
    rl.add("watch", "TSLA", "rumour", "cco")
    hid = rl.flag_watch("TSLA", 7, "created", "analyst", 10)
    assert hid and rl.flag_watch("TSLA", 7, "created", "analyst", 10) is None   # once per order and stage
    assert rl.flag_watch("AAPL", 8, "created", "analyst", 10) is None
    items = rl.watch_hits()
    assert len(items) == 1 and items[0]["reason"] == "rumour" and items[0]["list_version"] == 1
    with pytest.raises(PermissionError):
        rl.review(hid, "fine", "analyst")
    rl.review(hid, "Checked against the news; no concern", "cco")
    assert rl.watch_hits() == [] and rl.watch_hits(open_only=False)[0]["reviewed_by"] == "cco"


def test_pretrade_blocks_a_restricted_name(fund_db, monkeypatch):
    from api import fund_store, portfolio_store
    from api.handlers import market_handler
    from api.routers import fund as fr
    rl.add("restricted", "XOM", "MNPI", "cco")

    async def closes(sym):
        return [] if sym in ("ZZZQ", "QQQZ") else [100.0, 101.0]

    async def state(raw, settings, include_liquidity=False):
        return {"nav": 1e6, "metrics": {}, "positions": []}
    monkeypatch.setattr(market_handler, "_fetch_closes_literal", closes)
    monkeypatch.setattr(fr, "_book_state", state)
    monkeypatch.setattr(fund_store, "get_settings", lambda: {})
    monkeypatch.setattr(fund_store, "get_book_limits", lambda: {})
    monkeypatch.setattr(fund_store, "get_limit_overrides", lambda: {})
    monkeypatch.setattr(portfolio_store, "list_positions", lambda b=None: [])
    monkeypatch.setattr(fr, "_pretrade_result", lambda *a: {"decision": "PASS", "checks": [], "reasons": []})
    r = asyncio.run(fr._run_pretrade("xom", -10, "Macro"))                 # selling is blocked too
    assert r["decision"] == "BLOCK" and r["reasons"][0].startswith("restricted list: XOM") and "MNPI" not in str(r)
    assert r["restricted_list"] == {"version": 1, "restricted": True}
    assert asyncio.run(fr._run_pretrade("AAPL", 10, "Macro"))["decision"] == "PASS"
    rl.add("restricted", "ZZZQ", "x", "cco")
    assert asyncio.run(fr._run_pretrade("ZZZQ", 10, "Macro"))["decision"] == "BLOCK"   # no prices still blocks
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        asyncio.run(fr._run_pretrade("QQQZ", 10, "Macro"))


def test_routes_access_and_silent_watch_flags(env):                     # noqa: F811
    from api.oms import modes
    from api.tests.test_oms import FakeBroker
    c, _ = env
    rl._ready.clear()
    assert c["analyst"].post("/api/v1/compliance/lists", json={"list": "watch", "symbol": "AAPL", "reason": "x"}).status_code == 403
    w = c["risk"].post("/api/v1/compliance/lists", json={"list": "watch", "symbol": "AAPL", "reason": "unusual options flow"})
    assert w.status_code == 200, w.text
    r = c["risk"].post("/api/v1/compliance/lists", json={"list": "restricted", "symbol": "XOM", "reason": "wall-crossed"}).json()
    assert r["held"] == 0
    pub = c["analyst"].get("/api/v1/compliance/lists").json()
    assert pub["compliance"] is False and [x["symbol"] for x in pub["restricted"]] == ["XOM"] and "AAPL" not in str(pub)
    assert c["analyst"].get("/api/v1/compliance/check?symbol=AAPL").json() == {"symbol": "AAPL", "version": 2, "restricted": False}
    assert c["risk"].get("/api/v1/compliance/check?symbol=AAPL").json()["watch"] is True
    assert c["analyst"].get("/api/v1/compliance/lists/history").status_code == 403
    assert c["risk"].get("/api/v1/compliance/lists").json()["entries"][0]["reason"] == "wall-crossed"
    modes.set_adapter_factory(lambda m: FakeBroker())
    o = c["analyst"].post("/api/v1/orders", json={"symbol": "AAPL", "side": "BUY", "quantity": 10, "book": "Macro"})
    assert o.status_code == 200 and "watch" not in o.text.lower()        # nothing tells the trader
    oid = o.json()["order"]["id"]
    blank = c["risk"].post(f"/api/v1/orders/{oid}/approve", json={"note": ""})
    assert blank.status_code == 409 and "approval note" in blank.text and "watch" not in blank.text.lower()   # stays confidential
    assert c["risk"].post(f"/api/v1/orders/{oid}/approve", json={"note": "sized small, thesis predates the flow"}).status_code == 200
    assert c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"}).status_code == 200
    items = c["risk"].get("/api/v1/compliance/watch-reviews").json()["items"]
    assert sorted(i["stage"] for i in items) == ["approved", "created", "submitted"] and {i["order_id"] for i in items} == {oid}
    assert next(i for i in items if i["stage"] == "approved")["note"] == "sized small, thesis predates the flow"
    assert c["analyst"].get("/api/v1/compliance/watch-reviews").status_code == 403
    created = next(i for i in items if i["stage"] == "created")
    assert c["risk"].post(f"/api/v1/compliance/watch-reviews/{created['id']}", json={"note": "reviewed"}).status_code == 200
    assert c["risk"].post(f"/api/v1/compliance/lists/{r['id']}/remove", json={"note": "deal public"}).status_code == 200
    assert c["analyst"].get("/api/v1/compliance/lists").json()["restricted"] == []


def test_unknown_limits_block_the_order():
    """Fund policy (2026-11-27): an order is blocked while a limit it affects can't be calculated; drawdown (not changed
    by a trade) doesn't count. Days to liquidate does since 2026-11-29: it is computed for the traded name."""
    from api.calculations.limits import merge_limits
    from api.routers import fund as fr
    lim = merge_limits({})
    full = {k: 0.01 for k in lim}
    before = {"nav": 1e6, "metrics": dict(full)}
    ok = fr._pretrade_result("AAPL", 10, 100.0, before, {"nav": 1e6, "metrics": {**full, "drawdown": None}}, lim)
    assert ok["decision"] == "PASS" and "unknown_limits" not in ok
    no_volume = fr._pretrade_result("AAPL", 10, 100.0, before, {"nav": 1e6, "metrics": {**full, "liquidity_days": None}}, lim)
    assert no_volume["decision"] == "BLOCK" and no_volume["unknown_limits"] == ["liquidity_days"]
    bad = fr._pretrade_result("AAPL", 10, 100.0, before, {"nav": 1e6, "metrics": {**full, "var95_1d": None}}, lim)
    assert bad["decision"] == "BLOCK" and bad["unknown_limits"] == ["var95_1d"]
    assert bad["reasons"][0].startswith("VaR 95% 1-day: can't be calculated")
    book_lim = {**lim, "book:Macro:single_name": lim["single_name"], "book:Macro:drawdown": lim["drawdown"]}
    assert fr.unknown_limits({**full, "book:Macro:single_name": None, "book:Macro:drawdown": None}, book_lim) == ["book:Macro:single_name"]
