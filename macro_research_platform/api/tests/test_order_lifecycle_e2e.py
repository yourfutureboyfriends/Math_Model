"""End-to-end order lifecycle over HTTP, following each order through every place it lands: the ticket's state and
history, four-eyes approval, who may execute, the broker-side order (events and executions), the blotter, the
position and its average cost, realised P&L on the close, the audit trail in order, and the dead ends — a rejected
ticket, an executed one, a working limit cancelled and released."""
from __future__ import annotations

import pytest

from api.tests.test_oms_http import env  # noqa: F401 — pm / risk / analyst clients, PASS pre-trade, closes 99 → 100


def _set_close(monkeypatch, px):
    from api.handlers import market_handler

    async def closes(sym):
        return [px * 0.99, px]
    monkeypatch.setattr(market_handler, "_fetch_closes_literal", closes)


def _audit(c, oid):
    rows = c["pm"].get("/api/v1/audit/decisions?limit=500").json()["decisions"]
    return [r["action"] for r in reversed(rows) if r.get("target") == f"order:{oid}"]


def _position(c, symbol):
    rows = c["pm"].get("/api/v1/portfolio/positions").json()["positions"]
    return next((p for p in rows if p["symbol"] == symbol), None)


def test_buy_then_close_out_through_every_ledger(env, monkeypatch):  # noqa: F811
    c, _ = env
    _set_close(monkeypatch, 100.0)
    # 1. the analyst writes the ticket
    r = c["analyst"].post("/api/v1/orders", json={"symbol": "AAPL", "side": "BUY", "quantity": 100, "book": "Macro",
                                                  "thesis": "lifecycle check"})
    assert r.status_code == 200, r.text
    o = r.json()["order"]
    oid = o["id"]
    assert o["state"] == "Proposed" and o["created_by"] == "analyst" and o["order_type"] == "market"
    # 2. four-eyes: not the author; then the risk desk approves
    assert c["analyst"].post(f"/api/v1/orders/{oid}/approve", json={"note": "mine"}).status_code == 403
    a = c["risk"].post(f"/api/v1/orders/{oid}/approve", json={"note": "within limits"})
    assert a.status_code == 200, a.text
    # 3. only the execution desk (PM) sends it
    assert c["analyst"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "local_simulation"}).status_code == 403
    x = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "local_simulation"})
    assert x.status_code == 200, x.text
    j = x.json()
    fill = j["oms"]["avg_fill_price"]
    assert j["oms"]["state"] == "filled" and j["oms"]["filled_qty"] == 100 and fill == pytest.approx(100.02)
    assert j["order"]["state"] == "Executed" and j["order"]["approved_by"] == "risk"
    # 4. the trade is on the blotter, tied to the ticket, and the position carries it
    t = j["trade"]
    assert t["symbol"] == "AAPL" and t["side"] == "BUY" and t["quantity"] == 100 and t["idea_id"] == oid
    assert t["position_after"] == 100 and t["price"] == pytest.approx(fill)
    blot = c["pm"].get("/api/v1/blotter").json()
    rows = blot.get("trades") or blot.get("rows") or []
    assert [b["id"] for b in rows if b.get("idea_id") == oid] == [t["id"]]
    p = _position(c, "AAPL")
    assert p and p["quantity"] == 100 and p["avg_cost"] == pytest.approx(t["avg_cost_after"])
    # 5. the broker-side record: one attempt, events in order, one execution matching the trade
    d = c["pm"].get(f"/api/v1/oms/orders/{j['oms']['id']}").json()
    kinds = [e["kind"] for e in d["events"]]
    assert kinds[:3] == ["created", "validated", "claimed"] and d["order"]["state"] == "filled"
    assert len(d["executions"]) == 1 and d["executions"][0]["quantity"] == 100
    assert d["executions"][0]["trade_id"] == t["id"]
    # 6. dead ends once executed: no second send, no edit, no rejection, no second approval
    assert c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "local_simulation"}).status_code == 409
    assert c["analyst"].patch(f"/api/v1/orders/{oid}", json={"quantity": 50}).status_code == 409
    assert c["risk"].post(f"/api/v1/orders/{oid}/reject", json={"note": "too late"}).status_code == 409
    assert c["risk"].post(f"/api/v1/orders/{oid}/approve", json={"note": "again"}).status_code == 409
    # 7. the audit trail, in order
    assert _audit(c, oid) == ["order_created", "order_approved", "order_submitted"]

    # 8. close it out at a higher price: flat, realised P&L booked on the closing trade
    _set_close(monkeypatch, 110.0)
    s = c["analyst"].post("/api/v1/orders", json={"symbol": "AAPL", "side": "SELL", "quantity": 100, "book": "Macro"}).json()["order"]
    assert c["risk"].post(f"/api/v1/orders/{s['id']}/approve", json={"note": "take profit"}).status_code == 200
    y = c["pm"].post(f"/api/v1/orders/{s['id']}/execute", json={"mode": "local_simulation"}).json()
    sell = y["oms"]["avg_fill_price"]
    assert sell == pytest.approx(110 * (1 - 0.0002))
    assert y["trade"]["position_after"] == 0
    assert y["trade"]["realized_pnl"] == pytest.approx((sell - fill) * 100, abs=0.01)
    assert _position(c, "AAPL") is None
    assert [o["state"] for o in c["pm"].get("/api/v1/orders").json()["orders"] if o["symbol"] == "AAPL"].count("Executed") == 2


def test_rejected_ticket_is_a_dead_end(env):  # noqa: F811
    c, _ = env
    o = c["analyst"].post("/api/v1/orders", json={"symbol": "MSFT", "side": "BUY", "quantity": 50, "book": "Macro"}).json()["order"]
    assert c["risk"].post(f"/api/v1/orders/{o['id']}/reject", json={"note": ""}).status_code == 400       # a reason is required
    assert c["risk"].post(f"/api/v1/orders/{o['id']}/reject", json={"note": "sector limit"}).status_code == 200
    assert c["risk"].post(f"/api/v1/orders/{o['id']}/approve", json={"note": "changed my mind"}).status_code == 409
    assert c["pm"].post(f"/api/v1/orders/{o['id']}/execute", json={"mode": "local_simulation"}).status_code == 409
    row = next(x for x in c["pm"].get("/api/v1/orders").json()["orders"] if x["id"] == o["id"])
    assert row["state"] == "Rejected"                     # its own end state, with the reason in the history
    assert "Rejected: sector limit" in str(row["state_history"])
    assert c["risk"].post(f"/api/v1/orders/{o['id']}/reject", json={"note": "again"}).status_code == 409
    # the general state-change route can't bypass the reject route, nor reopen a finished order
    t = lambda oid, st: c["pm"].post(f"/api/v1/portfolio/trade-ideas/{oid}/transition", json={"state": st}).status_code
    assert t(o["id"], "Proposed") == 409
    o2 = c["analyst"].post("/api/v1/orders", json={"symbol": "MSFT", "side": "BUY", "quantity": 5, "book": "Macro"}).json()["order"]
    assert t(o2["id"], "Rejected") == 409
    assert _audit(c, o["id"]) == ["order_created", "order_rejected"]
    assert _position(c, "MSFT") is None and not [t for t in (c["pm"].get("/api/v1/blotter").json().get("trades") or [])
                                                 if t.get("idea_id") == o["id"]]


def test_working_limit_is_cancelled_and_releases_its_reservation(env, monkeypatch):  # noqa: F811
    c, _ = env
    _set_close(monkeypatch, 100.0)
    o = c["analyst"].post("/api/v1/orders", json={"symbol": "NVDA", "side": "BUY", "quantity": 10, "book": "Macro",
                                                  "order_type": "limit", "limit_price": 98.0, "tif": "gtc"}).json()["order"]
    assert c["risk"].post(f"/api/v1/orders/{o['id']}/approve", json={"note": "ok"}).status_code == 200
    x = c["pm"].post(f"/api/v1/orders/{o['id']}/execute", json={"mode": "local_simulation"})
    assert x.status_code == 200, x.text
    oms_id = x.json()["oms"]["id"]
    assert x.json()["oms"]["state"] == "acknowledged" and x.json()["oms"]["filled_qty"] == 0     # a limit below the market waits
    from api.oms import service as oms
    assert oms.reservations("NVDA", "Macro") == 10
    k = c["pm"].post(f"/api/v1/oms/orders/{oms_id}/cancel")
    assert k.status_code == 200, k.text
    st = c["pm"].get(f"/api/v1/oms/orders/{oms_id}").json()["order"]["state"]
    ticket = next(x for x in c["pm"].get("/api/v1/orders").json()["orders"] if x["id"] == o["id"])
    assert st == "cancelled" and oms.reservations("NVDA", "Macro") == 0
    assert ticket["state"] == "Closed"                    # nothing filled: the ticket closes with its attempt
    assert c["pm"].post(f"/api/v1/orders/{o['id']}/execute", json={"mode": "local_simulation"}).status_code == 409
    assert _position(c, "NVDA") is None


def test_earlier_rejections_are_relabelled(tmp_path, monkeypatch):
    """Tickets rejected before the Rejected state existed were stored as Closed with a "Rejected: …" note: they take the
    new state; a ticket closed for another reason stays Closed."""
    import json
    import sqlite3
    from api import funds, portfolio_store
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    portfolio_store._relabelled.clear()
    portfolio_store.init_ideas_db()
    hist = lambda note: json.dumps([{"state": "Proposed", "at": "t", "by": "a", "note": None},
                                    {"state": "Closed", "at": "t", "by": "risk", "note": note}])
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO pm_trade_ideas (symbol, state, state_history) VALUES ('AAA', 'Closed', ?)", (hist("Rejected: limit"),))
        c.execute("INSERT INTO pm_trade_ideas (symbol, state, state_history) VALUES ('BBB', 'Closed', ?)", (hist("order cancelled with no fill"),))
    portfolio_store._relabelled.clear()
    portfolio_store.init_ideas_db()
    got = {r["symbol"]: r["state"] for r in portfolio_store.list_trade_ideas()}
    assert got == {"AAA": "Rejected", "BBB": "Closed"}
    portfolio_store._relabelled.clear()
