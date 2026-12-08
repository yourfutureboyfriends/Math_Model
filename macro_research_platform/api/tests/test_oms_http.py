"""The order routes over HTTP with the OMS: simultaneous execute, no silent simulation fallback, stale quotes, risk
re-checked at submission, unsupported terms, approval invalidated by an edit, cancel requests. Fake adapters only."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from api.tests.test_oms import FakeBroker


@pytest.fixture()
def env(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.core.auth as auth
    from api import funds
    from api.core import accounts
    path = str(tmp_path / "d.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    monkeypatch.setattr(auth, "get_db_path", lambda: path)
    accounts.invalidate_cache()
    accounts.migrate()
    for u in ("pm", "risk", "analyst"):
        accounts.set_password(u, f"Ops-{u}-Pass-2026!x")
    from api import execution
    from api.calculations import fx_accounting
    from api.handlers import market_handler
    from api.oms import quotes
    from api.routers import fund as fund_router
    state = {"decision": "PASS", "quote": {"price": 100.0, "quote_time": None, "delay_minutes": 0}}

    async def pretrade(*a, **k):
        return {"decision": state["decision"], "reasons": ["limit x"] if state["decision"] == "BLOCK" else []}

    async def closes(sym):
        return [99.0, 100.0]
    monkeypatch.setattr(fund_router, "_run_pretrade", pretrade)
    monkeypatch.setattr(fund_router, "_last_bar_date", lambda s: None)
    monkeypatch.setattr(market_handler, "_fetch_closes_literal", closes)
    monkeypatch.setattr(execution, "modelled_cost_bps", lambda s, q: {"half_spread_bps": 2.0, "impact_bps": 0.0,
                                                                     "tax_buy_bps": 0.0, "tax_sell_bps": 0.0})
    monkeypatch.setattr(fx_accounting, "fill_rates", lambda s, b: ("USD", 1.0, 1.0))
    import time as _time

    def live(sym):
        q = dict(state["quote"])
        if q.get("quote_time") is None:
            q["quote_time"] = _time.time() - 2
        return quotes.classify_quote(q)
    monkeypatch.setattr(quotes, "live_quote", live)
    from api.main import app
    c = {}
    for u in ("pm", "risk", "analyst"):
        c[u] = TestClient(app)
        c[u].headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user(u))}"
    yield c, state
    from api.oms import modes
    modes.set_adapter_factory(None)
    accounts.invalidate_cache()


def _approved(c, **ticket):
    o = c["analyst"].post("/api/v1/orders", json={"symbol": "AAPL", "side": "BUY", "quantity": 10, "book": "Macro",
                                                  **ticket})
    assert o.status_code == 200, o.text
    oid = o.json()["order"]["id"]
    assert c["risk"].post(f"/api/v1/orders/{oid}/approve", json={"note": "ok"}).status_code == 200
    return oid


def test_simultaneous_execute_requests_submit_once(env, monkeypatch):
    from api.oms import modes
    c, _ = env
    b = FakeBroker(submit_delay=0.3)
    modes.set_adapter_factory(lambda m: b)
    oid = _approved(c)
    with ThreadPoolExecutor(4) as ex:
        rs = list(ex.map(lambda _: c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"}), range(4)))
    codes = sorted(r.status_code for r in rs)
    assert codes == [200, 409, 409, 409] and b.submits == 1
    ok = next(r for r in rs if r.status_code == 200).json()
    assert ok["oms"]["state"] == "acknowledged" and ok["execution_mode"] == "broker_paper"   # pending is not an error
    assert ok["oms"]["account"] == "PAPER-1" and ok["arrival_quote"]["status"] == "live"


def test_missing_credentials_never_fall_back_to_simulation(env, monkeypatch):
    c, _ = env
    monkeypatch.delenv("ALPACA_API_KEY", raising=False)
    monkeypatch.delenv("ALPACA_SECRET_KEY", raising=False)
    oid = _approved(c)
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 503 and "not simulated" in r.json()["detail"]["message"]
    assert c["pm"].get("/api/v1/oms/orders").json()["orders"] == []
    assert c["pm"].get("/api/v1/blotter").json()["trades"] == []
    assert c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "live"}).status_code == 409


def test_local_simulation_fills_and_is_labelled(env):
    c, _ = env
    oid = _approved(c)
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "local_simulation"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["oms"]["state"] == "filled" and j["oms"]["execution_mode"] == "local_simulation"
    assert j["trade"]["source"] == "simulated" and j["trade"]["price"] == pytest.approx(100.02)
    assert j["arrival_quote"]["status"] == "snapshot" and j["arrival_quote"]["bid"] is None
    detail = c["pm"].get(f"/api/v1/oms/orders/{j['oms']['id']}").json()
    assert [e["kind"] for e in detail["events"]][:3] == ["created", "validated", "claimed"]
    assert detail["executions"][0]["fee_source"] == "modelled"
    assert c["pm"].post(f"/api/v1/orders/{oid}/execute").status_code == 409            # already executed


def test_stale_quote_and_changed_risk_block_submission(env):
    from api.oms import modes
    c, state = env
    b = FakeBroker()
    modes.set_adapter_factory(lambda m: b)
    oid = _approved(c)
    state["quote"] = {"price": 100.0, "quote_time": 1_000_000_000, "delay_minutes": 0}       # years old
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 409 and "stale" in str(r.json())
    state["quote"] = {"price": 100.0, "quote_time": None, "delay_minutes": 0}
    state["decision"] = "BLOCK"                                                              # risk changed since approval
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 409 and "risk state changed" in r.json()["detail"]["message"] and b.submits == 0


def test_unsupported_terms_are_refused_not_downgraded(env):
    from api.oms import modes
    c, _ = env
    r = c["analyst"].post("/api/v1/orders", json={"symbol": "AAPL", "side": "BUY", "quantity": 1,
                                                  "order_type": "trailing_stop"})
    assert r.status_code == 400
    assert c["analyst"].post("/api/v1/orders", json={"symbol": "AAPL", "side": "HOLD", "quantity": 1}).status_code == 400
    b = FakeBroker()
    modes.set_adapter_factory(lambda m: b)
    oid = _approved(c, take_profit=110.0, stop_loss=95.0)
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 409 and "brackets are not available" in str(r.json()) and b.submits == 0
    oid = _approved(c, order_type="limit", limit_price=150.0)                                  # +50% vs reference
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 409 and "collar" in str(r.json())
    oid = _approved(c, symbol="ES=F")
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 409 and "research" in str(r.json())


def test_editing_material_terms_invalidates_approval(env):
    c, _ = env
    oid = _approved(c)
    r = c["analyst"].patch(f"/api/v1/orders/{oid}", json={"order_type": "limit", "limit_price": 99.5})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["approval_invalidated"] and j["order"]["state"] == "Proposed" and j["order"]["approved_by"] is None
    assert j["changes"]["order_type"] == ["market", "limit"]
    assert c["pm"].post(f"/api/v1/orders/{oid}/execute").status_code == 409
    assert c["analyst"].patch(f"/api/v1/orders/{oid}", json={"order_type": "stop"}).status_code == 400   # no stop price


def test_working_limit_order_cancel_request(env):
    c, _ = env
    oid = _approved(c, order_type="limit", limit_price=95.0)
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "local_simulation"})
    assert r.status_code == 200 and r.json()["oms"]["state"] == "acknowledged" and r.json()["trade"] is None
    oms_id = r.json()["oms"]["id"]
    assert c["pm"].get("/api/v1/oms/orders?view=working").json()["orders"][0]["id"] == oms_id
    r = c["pm"].post(f"/api/v1/oms/orders/{oms_id}/cancel")
    assert r.status_code == 200 and r.json()["order"]["state"] == "cancelled"
    st = c["pm"].get("/api/v1/oms/status").json()
    assert st["live_execution"] == "disabled" and st["modes"]["local_simulation"]["available"]
    flat = c["pm"].post("/api/v1/oms/flatten/stage", json={"book": "Macro"}).json()
    assert flat["staged"] == [] and "nothing was executed" in flat["note"]


def test_broker_fill_outside_the_price_band_is_booked_with_an_incident(env, monkeypatch):
    """Economic reality: the broker filled at 150 against a 100 close in a governed fund with a 5% band. The fill is
    booked (it happened) and an incident is opened — the earlier route refused to book such a fill."""
    from api import governance as gov
    from api.oms import modes
    from api.oms.adapters import BrokerReport, ExecReport
    from api.oms import states as S
    c, _ = env
    oid = _approved(c)
    incidents = []
    monkeypatch.setattr(gov, "settings", lambda: {"enabled": True, "stage": "paper", "risk_policy": {"price_band": 0.05}})
    monkeypatch.setattr(gov, "active_halt", lambda: None)
    monkeypatch.setattr(gov, "model_for_order", lambda mid: (None, None))
    monkeypatch.setattr(gov, "open_incident", lambda kind, desc, user="system", severity="high": incidents.append((kind, desc)) or 1)
    b = FakeBroker()

    def submit(o):
        b.submits += 1
        return BrokerReport("filled", S.FILLED, "B1", executions=[ExecReport("F1", o["quantity"], 150.0, "t", fee_source="broker")])
    b.submit = submit
    modes.set_adapter_factory(lambda m: b)
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 200, r.text
    assert r.json()["oms"]["state"] == "filled" and r.json()["trade"]["price"] == 150.0
    assert incidents and incidents[0][0] == "price_band" and "booked" in incidents[0][1]


def test_missing_increment_metadata_refuses_broker_submission(env):
    from api.oms import modes
    c, _ = env
    b = FakeBroker()
    b.rules = {"available": False, "reason": "Alpaca asset lookup failed: ConnectTimeout"}
    modes.set_adapter_factory(lambda m: b)
    oid = _approved(c)
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert r.status_code == 409 and "increments unavailable" in str(r.json()) and b.submits == 0
    modes.set_adapter_factory(None)
    oid = _approved(c, order_type="limit", limit_price=99.995)                  # sub-penny at ≥ $1 in simulation
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "local_simulation"})
    assert r.status_code == 409 and "increment" in str(r.json())


def test_fixture_broker_exists_only_when_enabled_and_drives_the_lifecycle(env, monkeypatch):
    """The test fixture broker is refused unless OMS_FIXTURE_BROKER=1; when enabled it is its own labelled mode whose
    book survives in the database: lost response → uncertain → reconcile; partial fill; cancel request → confirmed."""
    c, _ = env
    monkeypatch.delenv("OMS_FIXTURE_BROKER", raising=False)
    oid = _approved(c)
    assert c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "fixture_broker"}).status_code == 409
    assert c["pm"].get("/api/v1/oms/fixture").status_code == 404
    monkeypatch.setenv("OMS_FIXTURE_BROKER", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert "fixture_broker" not in c["pm"].get("/api/v1/oms/status").json()["modes"]     # flag alone: still off
    monkeypatch.setenv("DATABASE_URL", "sqlite:////tmp/macro_terminal.db")
    assert c["pm"].get("/api/v1/oms/fixture").status_code == 404                           # the main database name: off
    monkeypatch.setenv("DATABASE_URL", "sqlite:////tmp/oms-acceptance-scratch.db")
    assert "fixture_broker" in c["pm"].get("/api/v1/oms/status").json()["modes"]
    assert c["analyst"].post("/api/v1/oms/fixture/control", json={"lose_next_response": True}).status_code == 403
    from fastapi.testclient import TestClient
    from api.main import app
    assert TestClient(app).get("/api/v1/oms/fixture").status_code == 401
    c["pm"].post("/api/v1/oms/fixture/control", json={"lose_next_response": True})
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "fixture_broker"}).json()
    assert r["oms"]["state"] == "submission_unknown" and r["oms"]["account"] == "FIXTURE-1"
    from api.oms import service
    from api.portfolio_store import _conn
    with _conn() as cn:                                                      # as if the claim were older than the grace
        cn.execute("UPDATE oms_orders SET claimed_at = '2000-01-01T00:00:00+00:00'"); cn.commit()
    rec = c["pm"].post(f"/api/v1/oms/reconcile?oms_id={r['oms']['id']}").json()["order"]
    assert rec["state"] == "acknowledged"
    coid = rec["client_order_id"]
    c["pm"].post(f"/api/v1/oms/fixture/orders/{coid}", json={"quantity": 4, "price": 100.0})
    o = c["pm"].post(f"/api/v1/oms/reconcile?oms_id={rec['id']}").json()["order"]
    assert o["state"] == "partially_filled" and o["filled_qty"] == 4
    o = c["pm"].post(f"/api/v1/oms/orders/{o['id']}/cancel").json()["order"]
    assert o["state"] == "cancel_pending"
    c["pm"].post(f"/api/v1/oms/fixture/orders/{coid}", json={"quantity": 2, "price": 101.0})          # fill races the cancel
    c["pm"].post(f"/api/v1/oms/fixture/orders/{coid}", json={"status": "canceled"})
    o = c["pm"].post(f"/api/v1/oms/reconcile?oms_id={o['id']}").json()["order"]
    assert o["state"] == "cancelled" and o["filled_qty"] == 6 and len(service.executions(o["id"])) == 2


def test_approvals_and_amendments_around_attempts(env):
    """Amending is refused while an attempt is unsettled or working; allowed after a rejected attempt with no fill (and
    then needs approval again); refused once the order has executed. A stale approval can never submit."""
    from api.oms import modes
    c, _ = env
    b = FakeBroker()
    modes.set_adapter_factory(lambda m: b)
    oid = _approved(c)
    b.lose_response = True
    r = c["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"}).json()
    assert r["oms"]["state"] == "submission_unknown"
    assert c["analyst"].patch(f"/api/v1/orders/{oid}", json={"quantity": 5}).status_code == 409        # unsettled
    b.lose_response = False
    oid2 = _approved(c)
    b.refuse = True
    assert c["pm"].post(f"/api/v1/orders/{oid2}/execute", json={"mode": "broker_paper"}).status_code == 409   # rejected
    b.refuse = False
    a = c["analyst"].patch(f"/api/v1/orders/{oid2}", json={"quantity": 5}).json()
    assert a["approval_invalidated"] and a["order"]["state"] == "Proposed"
    assert c["pm"].post(f"/api/v1/orders/{oid2}/execute", json={"mode": "broker_paper"}).status_code == 409   # stale approval
    assert c["risk"].post(f"/api/v1/orders/{oid2}/approve", json={"note": "re-approved at 5"}).status_code == 200
    ok = c["pm"].post(f"/api/v1/orders/{oid2}/execute", json={"mode": "broker_paper"}).json()
    assert ok["oms"]["quantity"] == 5 and ok["oms"]["attempt"] == 2 and b.submits == 3
    from api.oms import service
    assert service.reservations("AAPL") == 10 + 5            # the unknown attempt keeps its 10; the new one reserves 5
    b.fill(ok["oms"]["client_order_id"], 5, 100.0)
    service.reconcile(ok["oms"]["id"], b)
    assert service.reservations("AAPL") == 10
    assert c["analyst"].patch(f"/api/v1/orders/{oid2}", json={"quantity": 9}).status_code == 409      # executed


def test_execution_log_filters_and_cursor(env):
    clients, _ = env
    for symbol in ("AAPL", "MSFT", "AAPL"):
        oid = _approved(clients, symbol=symbol)
        response = clients["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "local_simulation"})
        assert response.status_code == 200, response.text
    url = "/api/v1/oms/executions"
    params = {"symbol": "aapl", "side": "BUY", "limit": 1}
    newest = clients["pm"].get(url, params=params).json()
    older = clients["pm"].get(url, params={**params, "before": newest["next_before"]}).json()
    assert newest["executions"][0]["symbol"] == older["executions"][0]["symbol"] == "AAPL"
    assert newest["executions"][0]["id"] > older["executions"][0]["id"]
    assert older["next_before"] is None
    assert clients["pm"].get(url, params={"side": "SELL"}).json()["executions"] == []
    assert clients["pm"].get(url, params={"end": "2000-01-01"}).json()["executions"] == []
    assert clients["pm"].get(url, params={"start": "2020-01-02", "end": "2020-01-01"}).status_code == 422


def test_vwap_approved_parent_reaches_paper_endpoint_once(env, monkeypatch):
    from api.oms import modes
    from api.oms.adapters import AlpacaPaperAdapter
    from api.tests.test_oms import _S, _R

    c, _ = env
    session = _S(POST=_R(200, {"id": "paper-algo", "status": "accepted", "filled_qty": "0"}))
    adapter = AlpacaPaperAdapter(session=session, key="fixture", secret="fixture")
    monkeypatch.setattr(adapter, "verify", FakeBroker().verify)
    monkeypatch.setattr(adapter, "asset_rules", FakeBroker().asset_rules)
    modes.set_adapter_factory(lambda mode: adapter)
    oid = _approved(c, order_type="vwap", limit_price=100, tif="day")
    route = f"/api/v1/orders/{oid}/execute"
    response = c["pm"].post(route, json={"mode": "broker_paper"})
    assert response.status_code == 200, response.text
    assert response.json()["oms"]["state"] == "acknowledged"
    assert c["pm"].post(route, json={"mode": "broker_paper"}).status_code == 409
    assert [call[2]["advanced_instructions"] for call in session.calls] == [{"algorithm": "VWAP"}]


def test_active_halt_blocks_submission_with_governance_disabled(env, monkeypatch):
    from api import governance
    from api.oms import modes

    clients, _ = env
    broker = FakeBroker()
    modes.set_adapter_factory(lambda mode: broker)
    order_id = _approved(clients)
    monkeypatch.setattr(governance, "settings", lambda: {"enabled": False})
    monkeypatch.setattr(governance, "active_halt", lambda: {"kind": "manual", "reason": "risk review"})
    response = clients["pm"].post(f"/api/v1/orders/{order_id}/execute", json={"mode": "broker_paper"})
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "execution halted"
    assert broker.submits == 0


def test_halt_requests_cancellation_of_working_paper_order(env):
    from api import governance, audit_store
    from api.oms import modes, service
    clients, _ = env
    broker = FakeBroker()
    modes.set_adapter_factory(lambda mode: broker)
    oid = _approved(clients)
    response = clients["pm"].post(f"/api/v1/orders/{oid}/execute", json={"mode": "broker_paper"})
    assert response.status_code == 200, response.text
    order_id = response.json()["oms"]["id"]
    governance.start_halt("manual", "control test", "risk", test=True)
    assert service.get(order_id)["state"] in ("cancelled", "cancel_pending")
    log = next(r for r in audit_store.list_decisions() if r["action"] == "cancel_all_requested")
    assert log["after_state"][0]["id"] == order_id
