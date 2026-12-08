"""Order management system (api/oms): durable intents, atomic claim, uncertain submissions, reconciliation,
idempotent executions, cancels, brackets, busts. Deterministic fake broker + an isolated database per test —
nothing is sent to any broker."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from api.oms import states as S
from api.oms.adapters import BrokerReport, ExecReport, LocalSimulator, Refused, Uncertain, Unavailable


class FakeBroker:
    """A broker that keeps orders by client order id and reports every execution it made (so duplicates recur)."""
    name, mode, paper = "fake_paper", "broker_paper", True

    def __init__(self, account="PAPER-1", submit_delay=0.0):
        self.orders, self.submits, self.account, self.submit_delay = {}, 0, account, submit_delay
        self.lose_response = False
        self.refuse = False
        self.lock = threading.Lock()

    def capabilities(self):
        return {"adapter": self.name, "mode": self.mode, "order_types": ["market", "limit", "stop", "stop_limit"],
                "time_in_force": ["day", "gtc"], "sessions": ["regular"], "bracket": None,
                "bracket_reason": "fake broker: no brackets"}

    def verify(self):
        return {"ok": True, "account": self.account, "paper": True}

    rules = {"available": True, "source": "fake provider", "tradable": True, "quantity_increment": 1.0, "min_quantity": 1.0,
             "tick_rule": "rule_612", "price_increment": None}

    def asset_rules(self, rec):
        return dict(self.rules)

    def submit(self, o):
        time.sleep(self.submit_delay)
        with self.lock:
            self.submits += 1
            if self.refuse:
                raise Refused("HTTP 403: insufficient buying power")
            self.orders[o["client_order_id"]] = {"id": f"B{len(self.orders) + 1}", "status": "new", "execs": [],
                                                 "qty": o["quantity"]}
        if self.lose_response:
            raise Uncertain("ReadTimeout after sending")
        return self._rep(o["client_order_id"])

    def lookup(self, o):
        b = self.orders.get(o["client_order_id"])
        return self._rep(o["client_order_id"]) if b else None

    def cancel(self, o):
        b = self.orders[o["client_order_id"]]
        b["status"] = "pending_cancel"
        return self._rep(o["client_order_id"])

    # test controls
    def fill(self, coid, qty, price, exec_id=None):
        b = self.orders[coid]
        b["execs"].append(ExecReport(exec_id or f"{b['id']}-X{len(b['execs']) + 1}", qty, price,
                                     datetime.now(timezone.utc).isoformat(), fees=1.0, fee_source="broker"))
        done = sum(e.quantity for e in b["execs"])
        if b["status"] not in ("pending_cancel", "canceled"):
            b["status"] = "filled" if done >= b["qty"] - 1e-9 else "partially_filled"

    def set_status(self, coid, st):
        self.orders[coid]["status"] = st

    def _rep(self, coid):
        b = self.orders[coid]
        st = b["status"]
        return BrokerReport(st, S.from_alpaca(st), b["id"], executions=list(b["execs"]))


@pytest.fixture()
def fund(tmp_path, monkeypatch):
    from api import funds, portfolio_store
    path = str(tmp_path / "f.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    portfolio_store.init_db()
    portfolio_store.init_ideas_db()
    from api.oms import service
    service.init_db()
    return path


CTX = {"currency": "USD", "usd_per_unit": 1.0, "base_currency": "USD", "base_per_usd": 1.0}


def _approved_idea(symbol="AAPL", side="BUY", qty=100, **terms):
    from api import blotter_store, portfolio_store
    i = portfolio_store.add_trade_idea({"symbol": symbol, "direction": "LONG", "thesis": "t", "book": "Macro",
                                        "allow_duplicate": True}, "analyst")
    blotter_store.set_order_fields(i["id"], side=side, quantity=qty, **terms)
    portfolio_store.transition_trade_idea(i["id"], "Approved", "risk", "ok")
    return i["id"]


def _claim(idea, broker, side="BUY", qty=100, **terms):
    from api.oms import instruments, service
    return service.claim(idea, {"side": side, "quantity": qty, "order_type": "market", **terms}, "broker_paper",
                         broker.name, "pm", "PAPER-1", instruments.identify("AAPL"))


def _pos(symbol="AAPL"):
    from api import portfolio_store
    return sum(float(p["quantity"]) for p in portfolio_store.list_positions(None) if p["symbol"] == symbol)


def _trades():
    from api import blotter_store
    return blotter_store.list_trades()


def _age(oid, seconds):
    from api.portfolio_store import _conn
    old = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()
    with _conn() as c:
        c.execute("UPDATE oms_orders SET claimed_at = ?, submitted_at = CASE WHEN submitted_at IS NULL THEN NULL ELSE ? END WHERE id = ?",
                  (old, old, oid))
        c.commit()


# ── states ───────────────────────────────────────────────────────────────────
def test_state_resolution_is_monotone():
    assert S.resolve(S.PARTIAL, S.ACK, 40, 100) == S.PARTIAL               # late "new" report
    assert S.resolve(S.FILLED, S.PARTIAL, 100, 100) == S.FILLED            # terminal stays
    assert S.resolve(S.CANCEL_PENDING, S.PARTIAL, 50, 100) == S.CANCEL_PENDING
    assert S.resolve(S.ACK, S.FILLED, 0, 100) == S.ACK                     # a label without executions is no fill
    assert S.resolve(S.UNKNOWN, S.ACK, 0, 100) == S.ACK
    assert not S.can_move(S.CANCELLED, S.ACK)


# ── claim + submission ───────────────────────────────────────────────────────
def test_two_simultaneous_claims_submit_once(fund):
    from api.oms import service
    b = FakeBroker(submit_delay=0.2)
    idea = _approved_idea()
    results, errors = [], []

    def go():
        try:
            o = _claim(idea, b)
            results.append(service.submit(o["id"], b, "pm", CTX))
        except service.ClaimRefused as e:
            errors.append(str(e))
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert b.submits == 1 and len(results) == 1 and len(errors) == 3
    assert results[0]["state"] == S.ACK and results[0]["client_order_id"].endswith(f"-{idea}-1")


def test_lost_response_is_uncertain_then_reconciled_without_resubmitting(fund):
    from api.oms import service
    b = FakeBroker()
    b.lose_response = True
    idea = _approved_idea()
    o = service.submit(_claim(idea, b)["id"], b, "pm", CTX)
    assert o["state"] == S.UNKNOWN
    with pytest.raises(service.ClaimRefused, match="reconciled"):
        _claim(idea, b)                                       # no second submission while uncertain
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.ACK and o["broker_order_id"] == "B1"
    b.fill(o["client_order_id"], 100, 190.0)
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.FILLED and b.submits == 1 and _pos() == 100


def test_restart_during_submission_recovers_by_client_id(fund):
    from api.oms import service
    b = FakeBroker()
    idea = _approved_idea()
    # crash 1: the broker received it, the process died before recording
    o = _claim(idea, b)
    b.orders[o["client_order_id"]] = {"id": "B9", "status": "new", "execs": [], "qty": 100}
    assert service.reconcile(o["id"], b)["state"] == S.SUBMITTING          # fresh claim: a live request owns it
    _age(o["id"], 60)
    assert service.reconcile_all(lambda m: b)["changed"] == 1
    assert service.get(o["id"])["state"] == S.ACK


def test_restart_before_send_is_released_after_grace(fund):
    from api.oms import service
    b = FakeBroker()
    idea = _approved_idea()
    o = _claim(idea, b)                                       # crashed before the broker call
    _age(o["id"], 60)
    assert service.reconcile(o["id"], b)["state"] == S.SUBMITTING          # not found, still inside the grace window
    _age(o["id"], service.NOT_FOUND_GRACE_S + 5)
    r = service.reconcile(o["id"], b)
    assert r["state"] == S.REJECTED and "never received" in r["reason"]
    o2 = _claim(idea, b)                                      # a new attempt is now allowed
    assert o2["attempt"] == 2 and o2["client_order_id"] != o["client_order_id"]


def test_database_failure_after_broker_acceptance(fund, monkeypatch):
    from api.oms import service
    b = FakeBroker()
    idea = _approved_idea()
    o = _claim(idea, b)
    b_submit = b.submit

    def accept_and_fill(order):
        r = b_submit(order)
        b.fill(order["client_order_id"], 100, 50.0)
        return b._rep(order["client_order_id"])
    b.submit = accept_and_fill
    real = service._apply_report_in
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("disk I/O error")
        return real(*a, **k)
    monkeypatch.setattr(service, "_apply_report_in", flaky)
    with pytest.raises(RuntimeError):
        service.submit(o["id"], b, "pm", CTX)
    assert service.get(o["id"])["state"] == S.SUBMITTING and _pos() == 0   # nothing half-booked
    _age(o["id"], 60)
    r = service.reconcile(o["id"], b)
    assert r["state"] == S.FILLED and _pos() == 100 and len(_trades()) == 1 and b.submits == 1


def test_broker_refusal_is_terminal_and_allows_a_new_attempt(fund):
    from api import blotter_store
    from api.oms import service
    b = FakeBroker()
    b.refuse = True
    idea = _approved_idea()
    o = service.submit(_claim(idea, b)["id"], b, "pm", CTX)
    assert o["state"] == S.REJECTED and "buying power" in o["reason"]
    assert blotter_store.get_idea(idea)["state"] == "Approved"
    b.refuse = False
    assert _claim(idea, b)["attempt"] == 2


# ── fills, duplicates, ordering ──────────────────────────────────────────────
def test_partial_fills_are_incremental_and_duplicates_ignored(fund):
    from api import blotter_store
    from api.oms import service
    b = FakeBroker()
    idea = _approved_idea()
    o = service.submit(_claim(idea, b)["id"], b, "pm", CTX)
    coid = o["client_order_id"]
    b.fill(coid, 30, 10.0)
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.PARTIAL and o["filled_qty"] == 30 and _pos() == 30
    o = service.reconcile(o["id"], b)                         # same executions reported again
    assert o["filled_qty"] == 30 and len(_trades()) == 1
    service.apply_report(o["id"], BrokerReport("new", S.ACK, "B1"), "t", CTX)   # stale, out-of-order report
    assert service.get(o["id"])["state"] == S.PARTIAL
    b.fill(coid, 70, 11.0)
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.FILLED and o["filled_qty"] == 100 and o["avg_fill_price"] == pytest.approx(10.7)
    assert len(_trades()) == 2 and o["fees"] == pytest.approx(2.0)
    service.apply_report(o["id"], BrokerReport("partially_filled", S.PARTIAL, "B1"), "t", CTX)
    assert service.get(o["id"])["state"] == S.FILLED
    assert blotter_store.get_idea(idea)["state"] == "Executed"
    kinds = [e["kind"] for e in service.events(o["id"])]
    assert "duplicate_execution" in kinds and "report_ignored" in kinds


def test_out_of_order_executions_book_each_once(fund):
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    late = ExecReport("X2", 60, 12.0, "2026-11-14T10:00:02Z", fee_source="broker")
    early = ExecReport("X1", 40, 11.0, "2026-11-14T10:00:01Z", fee_source="broker")
    service.apply_report(o["id"], BrokerReport("partially_filled", S.PARTIAL, "B1", executions=[late]), "t", CTX)
    service.apply_report(o["id"], BrokerReport("filled", S.FILLED, "B1", executions=[early, late]), "t", CTX)
    r = service.get(o["id"])
    assert r["state"] == S.FILLED and r["filled_qty"] == 100 and len(_trades()) == 2


def test_cumulative_only_reports_derive_increments(fund):
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    service.apply_report(o["id"], BrokerReport("partially_filled", S.PARTIAL, "B1", cum_qty=40, avg_price=10.0), "t", CTX)
    service.apply_report(o["id"], BrokerReport("partially_filled", S.PARTIAL, "B1", cum_qty=40, avg_price=10.0), "t", CTX)
    service.apply_report(o["id"], BrokerReport("filled", S.FILLED, "B1", cum_qty=100, avg_price=10.6), "t", CTX)
    ex = sorted(service.executions(o["id"]), key=lambda e: e["id"])
    assert [e["quantity"] for e in ex] == [40, 60] and ex[1]["price"] == pytest.approx(11.0)
    assert all(e["fee_source"] == "not_reported" for e in ex)


# ── cancels ──────────────────────────────────────────────────────────────────
def test_partial_fill_then_cancel(fund):
    from api import blotter_store
    from api.oms import service
    b = FakeBroker()
    idea = _approved_idea()
    o = service.submit(_claim(idea, b)["id"], b, "pm", CTX)
    b.fill(o["client_order_id"], 40, 10.0)
    service.reconcile(o["id"], b)
    o = service.request_cancel(o["id"], b, "pm")
    assert o["state"] == S.CANCEL_PENDING                     # requested, not confirmed
    b.set_status(o["client_order_id"], "canceled")
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.CANCELLED and o["filled_qty"] == 40 and _pos() == 40
    idea_row = blotter_store.get_idea(idea)
    assert idea_row["state"] == "Executed" and "40 of 100" in idea_row["state_history"][-1]["note"]


def test_fill_while_cancel_pending_is_booked(fund):
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    o = service.request_cancel(o["id"], b, "pm")
    b.fill(o["client_order_id"], 30, 10.0)                    # the fill raced the cancel
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.CANCEL_PENDING and o["filled_qty"] == 30 and _pos() == 30
    b.set_status(o["client_order_id"], "canceled")
    assert service.reconcile(o["id"], b)["state"] == S.CANCELLED


def test_cancel_rejected_while_uncertain(fund):
    from api.oms import service
    b = FakeBroker()
    b.lose_response = True
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    with pytest.raises(ValueError, match="reconcile"):
        service.request_cancel(o["id"], b, "pm")


# ── corrections ──────────────────────────────────────────────────────────────
def test_bust_and_correction_are_explicit_entries(fund):
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    b.fill(o["client_order_id"], 100, 10.0, "X1")
    service.reconcile(o["id"], b)
    o = service.bust(o["id"], "X1", "risk", "broker corrected price", corrected_price=10.5, ctx=CTX)
    ex = service.executions(o["id"])
    assert {e["kind"] for e in ex} == {"fill", "bust"} and len(ex) == 3
    assert o["filled_qty"] == 100 and o["avg_fill_price"] == pytest.approx(10.5) and _pos() == 100
    assert len(_trades()) == 3                                # original, reversal, corrected — history kept
    with pytest.raises(ValueError, match="already"):
        service.bust(o["id"], "X1", "risk", "again", ctx=CTX)


# ── simulator ────────────────────────────────────────────────────────────────
def _sim(close, bar="2026-11-13", cost=5.0):
    return LocalSimulator(price_fn=lambda s: (close, bar), cost_fn=lambda s, q: {"half_spread_bps": cost, "impact_bps": 0,
                                                                                 "tax_buy_bps": 0, "tax_sell_bps": 0},
                          commission_bps=0.0)


def _sim_claim(idea, **terms):
    from api.oms import instruments, service
    return service.claim(idea, {"side": terms.pop("side", "BUY"), "quantity": terms.pop("quantity", 100),
                                "order_type": "market", **terms}, "local_simulation", "local_simulator", "pm",
                         "LOCAL-SIM", instruments.identify("AAPL"))


def test_simulator_never_fills_a_limit_as_market(fund):
    from api.oms import service
    idea = _approved_idea()
    o = service.submit(_sim_claim(idea, order_type="limit", limit_price=99.0)["id"], _sim(100.0), "pm", CTX)
    assert o["state"] == S.ACK and o["filled_qty"] == 0 and "not marketable" in o["reason"]
    o = service.reconcile(o["id"], _sim(98.0, "2026-11-14"))   # next session's close: marketable incl. cost
    assert o["state"] == S.FILLED and o["avg_fill_price"] == pytest.approx(98.0 * 1.0005)
    assert o["avg_fill_price"] <= 99.0                          # never worse than the limit


def test_simulator_stop_triggers_without_guaranteeing_the_stop_price(fund):
    from api.oms import service
    o = service.submit(_sim_claim(_approved_idea(), side="SELL", order_type="stop", stop_price=95.0)["id"],
                       _sim(100.0), "pm", CTX)
    assert o["state"] == S.ACK
    o = service.reconcile(o["id"], _sim(90.0, "2026-11-14"))   # gapped through the stop
    assert o["state"] == S.FILLED and o["avg_fill_price"] < 95.0


def test_simulator_day_order_expires_after_its_session(fund):
    from api import blotter_store
    from api.oms import service
    idea = _approved_idea()
    o = service.submit(_sim_claim(idea, order_type="limit", limit_price=90.0)["id"], _sim(100.0), "pm", CTX)
    assert service.reconcile(o["id"], _sim(99.0, "2026-11-14"))["state"] == S.ACK
    assert service.reconcile(o["id"], _sim(99.0, "2026-11-17"))["state"] == S.EXPIRED
    assert blotter_store.get_idea(idea)["state"] == "Closed"


def test_bracket_children_follow_partial_parent_fills_and_oco(fund):
    from api.oms import service
    b = FakeBroker()
    idea = _approved_idea()
    o = _claim(idea, b, take_profit=120.0, stop_loss=90.0)
    o = service.submit(o["id"], b, "pm", CTX)
    b.fill(o["client_order_id"], 40, 100.0)
    service.reconcile(o["id"], b)
    kids = {k["role"]: k for k in service.list_orders() if k["parent_id"] == o["id"]}
    assert kids["take_profit"]["quantity"] == 40 and kids["stop_loss"]["quantity"] == 40
    assert kids["take_profit"]["protection"] == "application" and kids["take_profit"]["side"] == "SELL"
    b.fill(o["client_order_id"], 60, 100.0)
    service.reconcile(o["id"], b)
    kids = {k["role"]: k for k in service.list_orders() if k["parent_id"] == o["id"]}
    assert kids["take_profit"]["quantity"] == 100 and kids["stop_loss"]["quantity"] == 100
    service.reconcile(kids["take_profit"]["id"], _sim(121.0, cost=0.0))   # target hit in the simulator
    kids = {k["role"]: k for k in service.list_orders() if k["parent_id"] == o["id"]}
    assert kids["take_profit"]["state"] == S.FILLED and kids["stop_loss"]["state"] == S.CANCELLED
    assert _pos() == 0


def test_reservations_count_working_orders(fund):
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    b.fill(o["client_order_id"], 30, 10.0)
    service.reconcile(o["id"], b)
    assert service.reservations("AAPL") == 70


# ── ticket / instruments / quotes / adapters ─────────────────────────────────
def test_ticket_refuses_unsupported_terms():
    from api.oms import ticket
    assert ticket.errors({"side": "HOLD", "quantity": 1})
    assert ticket.errors({"side": "BUY", "quantity": 1, "order_type": "trailing_stop"})
    assert ticket.errors({"side": "BUY", "quantity": 1, "order_type": "limit"})           # no limit price
    assert ticket.errors({"side": "BUY", "quantity": 1, "order_type": "market", "limit_price": 5})
    assert ticket.errors({"side": "BUY", "quantity": 1, "take_profit": 90, "stop_loss": 95})
    caps = {"adapter": "x", "order_types": ["market"], "time_in_force": ["day"], "bracket": None}
    assert any("does not support limit" in e for e in ticket.errors(
        {"side": "BUY", "quantity": 1, "order_type": "limit", "limit_price": 5}, caps))
    assert any("brackets" in e for e in ticket.errors({"side": "BUY", "quantity": 1, "take_profit": 9}, caps))
    assert ticket.collar_errors({"side": "BUY", "quantity": 1, "order_type": "limit", "limit_price": 150}, 100.0)
    assert ticket.diff({"side": "BUY", "quantity": 1}, {"quantity": 2}) == {"quantity": [1.0, 2.0]}


def test_instrument_support_and_increments():
    from api.oms import instruments
    eq = instruments.identify("AAPL")
    assert eq["asset_class"] == "equity" and eq["quantity_increment"] == 1.0 and eq["tick_size"] is None
    assert instruments.execution_support(eq, "broker_paper") is None
    fut = instruments.identify("ES=F")
    assert "research" in instruments.execution_support(fut, "local_simulation")
    assert "research" in instruments.execution_support(instruments.identify("GBPUSD=X"), "broker_paper")
    assert instruments.execution_support(instruments.identify("BTC-USD"), "broker_paper")
    assert instruments.validate_terms(eq, 10.5, {}) and instruments.validate_terms(eq, 10, {}) is None
    gb = instruments.identify("VOD.L")
    assert gb["quote_unit"] == "GBp" and gb["currency"] == "GBP" and gb["unit_divisor"] == 100


def test_quote_status_never_invents_bid_ask():
    from api.oms import quotes
    now = 1_800_000_000
    live = quotes.classify_quote({"price": 10, "quote_time": now - 5, "delay_minutes": 0}, now)
    assert live["status"] == "live" and live["bid"] is None and live["spread_bps"] is None
    assert quotes.classify_quote({"price": 10, "quote_time": now - 60, "delay_minutes": 15}, now)["status"] == "delayed"
    assert quotes.classify_quote({"price": 10, "quote_time": now - 7200, "delay_minutes": 0}, now)["status"] == "stale"
    assert quotes.classify_quote({"price": None}, now)["status"] == "unavailable"
    q = quotes.classify_quote({"price": 10, "bid": 9.9, "ask": 10.1, "quote_time": now}, now)
    assert q["spread_bps"] == pytest.approx(200.0)
    snap = quotes.snapshot_from_close(100.0, "2026-11-13", today="2026-11-14")
    assert snap["status"] == "snapshot" and snap["bid"] is None and "not an executable quote" in snap["source"]
    assert quotes.snapshot_from_close(100.0, "2026-11-01", today="2026-11-14")["status"] == "stale"


class _R:
    def __init__(self, code, payload=None, text=""):
        self.status_code, self._p, self.text = code, payload or {}, text or str(payload)

    def json(self):
        return self._p


class _S:
    def __init__(self, **routes):
        self.routes, self.calls = routes, []

    def _go(self, verb, url, kw):
        self.calls.append((verb, url, kw.get("json"), kw.get("params")))
        r = self.routes[verb]
        if isinstance(r, Exception):
            raise r
        return r.pop(0) if isinstance(r, list) else r

    def get(self, url, **kw):
        return self._go("GET", url, kw)

    def post(self, url, **kw):
        return self._go("POST", url, kw)

    def delete(self, url, **kw):
        return self._go("DELETE", url, kw)


def test_alpaca_paper_adapter_payload_and_outcomes(monkeypatch):
    import requests
    from api.oms.adapters import AlpacaPaperAdapter
    o = {"symbol": "SPY", "quantity": 5, "side": "SELL", "order_type": "limit", "limit_price": 501.25, "tif": "gtc",
         "client_order_id": "MM-main-7-1"}
    s = _S(POST=_R(200, {"id": "a1", "status": "accepted", "filled_qty": "0"}))
    rep = AlpacaPaperAdapter(session=s, key="k", secret="s").submit(o)
    assert rep.state == S.ACK and rep.broker_order_id == "a1"
    verb, url, body, _ = s.calls[0]
    assert url.startswith("https://paper-api.alpaca.markets") and body == {
        "symbol": "SPY", "qty": "5", "side": "sell", "type": "limit", "time_in_force": "gtc",
        "client_order_id": "MM-main-7-1", "limit_price": "501.25"}
    with pytest.raises(Uncertain):
        AlpacaPaperAdapter(session=_S(POST=requests.ReadTimeout()), key="k", secret="s").submit(o)
    with pytest.raises(Uncertain):
        AlpacaPaperAdapter(session=_S(POST=_R(503)), key="k", secret="s").submit(o)
    with pytest.raises(Refused):
        AlpacaPaperAdapter(session=_S(POST=_R(403, {"message": "no"})), key="k", secret="s").submit(o)
    with pytest.raises(Unavailable):
        AlpacaPaperAdapter(session=_S(POST=requests.ConnectTimeout()), key="k", secret="s").submit(o)
    s = _S(GET=_R(200, {"id": "a1", "status": "partially_filled", "filled_qty": "2", "filled_avg_price": "500"}))
    rep = AlpacaPaperAdapter(session=s, key="k", secret="s").lookup(o)
    assert rep.state == S.PARTIAL and rep.cum_qty == 2 and s.calls[0][3] == {"client_order_id": "MM-main-7-1"}
    assert AlpacaPaperAdapter(session=_S(GET=_R(404)), key="k", secret="s").lookup(o) is None


def test_alpaca_verification_expired_session_and_wrong_account(monkeypatch):
    from api.oms.adapters import AlpacaPaperAdapter
    with pytest.raises(Unavailable, match="not set"):
        AlpacaPaperAdapter(session=_S(), key="", secret="").verify()
    with pytest.raises(Unavailable, match="refused the credentials"):
        AlpacaPaperAdapter(session=_S(GET=_R(401)), key="k", secret="s").verify()
    monkeypatch.setenv("ALPACA_PAPER_ACCOUNT", "PA111")
    with pytest.raises(Unavailable, match="not the pinned"):
        AlpacaPaperAdapter(session=_S(GET=_R(200, {"status": "ACTIVE", "account_number": "PA999"})),
                           key="k", secret="s").verify()
    ok = AlpacaPaperAdapter(session=_S(GET=_R(200, {"status": "ACTIVE", "account_number": "PA111"})),
                            key="k", secret="s").verify()
    assert ok["account"] == "PA111" and ok["paper"]


def test_orders_are_isolated_per_fund(tmp_path, monkeypatch):
    from api import funds, portfolio_store
    from api.oms import service
    paths = {"main": str(tmp_path / "a.db"), "bifs": str(tmp_path / "b.db")}
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: paths[fund_id or funds.current()])
    tok = funds.CURRENT.set("main")
    try:
        portfolio_store.init_db()
        portfolio_store.init_ideas_db()
        b = FakeBroker()
        service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
        assert len(service.list_orders()) == 1
    finally:
        funds.CURRENT.reset(tok)
    tok = funds.CURRENT.set("bifs")
    try:
        portfolio_store.init_db()
        portfolio_store.init_ideas_db()
        assert service.list_orders() == []
    finally:
        funds.CURRENT.reset(tok)


def test_execution_review_arithmetic_independent_fixture():
    from api.trade_lifecycle import execution_review
    attempts = [{"id": 1, "role": "entry", "side": "BUY", "quantity": 100, "state": "cancelled",
                 "arrival_quote": {"last": 50.0, "status": "live", "source": "fixture"},
                 "submitted_at": "2026-11-14T10:00:00+00:00", "first_fill_at": "2026-11-14T10:00:02.500+00:00",
                 "execution_mode": "broker_paper", "adapter": "fake"}]
    ex = [{"order_id": 1, "kind": "fill", "quantity": 30, "price": 50.10, "fees": 1.5, "taxes": 0, "fee_source": "broker"},
          {"order_id": 1, "kind": "fill", "quantity": 30, "price": 50.20, "fees": None, "taxes": None,
           "fee_source": "not_reported"}]
    r = execution_review(attempts, ex, decision_price=49.0)
    # VWAP = (30*50.10 + 30*50.20)/60 = 50.15; vs arrival 50 → +30 bp; vs decision 49 → +234.69 bp
    assert r["fill_vwap"] == pytest.approx(50.15) and r["slippage_vs_arrival_bps"] == pytest.approx(30.0)
    assert r["slippage_vs_decision_bps"] == pytest.approx(234.69, abs=0.01)
    assert r["filled_qty"] == 60 and r["unfilled_qty"] == 40 and r["unfilled_reason"] == "cancelled"
    assert r["fees_broker"] == 1.5 and r["fills_without_reported_fees"] == 1 and r["delay_seconds"] == 2.5
    sell = execution_review([{**attempts[0], "side": "SELL"}], ex, None)
    assert sell["slippage_vs_arrival_bps"] == pytest.approx(-30.0) and sell["slippage_vs_decision_bps"] is None
    assert execution_review([], [], None)["available"] is False


# ── second round: invariants ─────────────────────────────────────────────────
def _book_state(symbol="AAPL"):
    from api import blotter_store, portfolio_store
    from api.calculations.blotter import blotter_totals, cash_balance
    pos = [p for p in portfolio_store.list_positions(None) if p["symbol"] == symbol]
    tot = blotter_totals(blotter_store.list_trades())
    q = sum(float(p["quantity"]) for p in pos)
    avg = pos[0]["avg_cost"] if pos else 0.0
    return q, avg, tot["realized_pnl"], tot["commissions"], cash_balance(1_000_000, pos, tot["realized_pnl"], tot["commissions"])


def test_state_before_a_trade_row():
    from api.blotter_store import _state_before
    assert _state_before({"side": "BUY", "quantity": 100, "price": 12, "position_after": 200, "avg_cost_after": 11,
                          "realized_pnl": 0}) == pytest.approx((100, 10))
    assert _state_before({"side": "SELL", "quantity": 50, "price": 13, "position_after": 150, "avg_cost_after": 11,
                          "realized_pnl": 100}) == pytest.approx((200, 11))
    assert _state_before({"side": "SELL", "quantity": 100, "price": 13, "position_after": 0, "avg_cost_after": 0,
                          "realized_pnl": 200}) == pytest.approx((100, 11))
    assert _state_before({"side": "BUY", "quantity": 150, "price": 18, "position_after": 50, "avg_cost_after": 18,
                          "realized_pnl": 200}) == pytest.approx((-100, 20))


def test_bust_with_other_fills_restores_position_cash_pnl_and_fees(fund):
    """Bust the second of two fills: position, average cost, realised P&L, fees and cash return exactly to the state
    after the first fill — the earlier reversal re-traded at the fill price and realised a spurious (12 − 11) × 100."""
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(qty=200), b, qty=200)["id"], b, "pm", CTX)
    b.fill(o["client_order_id"], 100, 10.0, "X1")
    service.reconcile(o["id"], b)
    after_first = _book_state()
    b.fill(o["client_order_id"], 100, 12.0, "X2")
    service.reconcile(o["id"], b)
    assert _book_state()[:2] == (200, 11.0)
    o = service.bust(o["id"], "X2", "risk", "broker bust", ctx=CTX)
    assert _book_state() == pytest.approx(after_first)
    assert o["filled_qty"] == 100 and o["avg_fill_price"] == pytest.approx(10.0) and o["fees"] == pytest.approx(1.0)
    hist = [e["kind"] for e in service.events(o["id"])]
    assert "bust" in hist and "bust_residual" not in hist


def test_bust_of_a_closing_fill_reverses_its_realised_pnl(fund):
    from api.oms import service
    b = FakeBroker()
    buy = service.submit(_claim(_approved_idea(qty=100), b, qty=100)["id"], b, "pm", CTX)
    b.fill(buy["client_order_id"], 100, 10.0, "B1")
    service.reconcile(buy["id"], b)
    before = _book_state()
    sell = service.submit(_claim(_approved_idea(side="SELL", qty=50), b, side="SELL", qty=50)["id"], b, "pm", CTX)
    b.fill(sell["client_order_id"], 50, 12.0, "S1")
    service.reconcile(sell["id"], b)
    assert _book_state()[2] == pytest.approx(100.0)            # realised (12 − 10) × 50
    service.bust(sell["id"], "S1", "risk", "bust", ctx=CTX)
    assert _book_state() == pytest.approx(before)


def test_reservations_follow_fills_terminal_states_and_unknowns(fund):
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    assert service.reservations("AAPL") == 100
    b.fill(o["client_order_id"], 40, 10.0)
    service.reconcile(o["id"], b)
    assert service.reservations("AAPL") == 60                  # decreases with fills
    service.request_cancel(o["id"], b, "pm")
    assert service.reservations("AAPL") == 60                  # a cancel REQUEST keeps the reservation
    b.set_status(o["client_order_id"], "canceled")
    service.reconcile(o["id"], b)
    assert service.reservations("AAPL") == 0                   # released on the confirmed terminal state
    b2 = FakeBroker()
    b2.lose_response = True
    u = service.submit(_claim(_approved_idea(), b2)["id"], b2, "pm", CTX)
    assert u["state"] == S.UNKNOWN and service.reservations("AAPL") == 100   # unknown keeps the full reservation
    sells = service.submit(_claim(_approved_idea(side="SELL", qty=30), b, side="SELL", qty=30)["id"], b, "pm", CTX)
    assert sells["state"] == S.ACK and service.reservations("AAPL") == 70    # signed: +100 buy, −30 sell


def test_cancel_that_loses_the_race_ends_filled(fund):
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    o = service.request_cancel(o["id"], b, "pm")
    assert o["state"] == S.CANCEL_PENDING
    b.orders[o["client_order_id"]]["status"] = "filled"        # the broker filled before the cancel arrived
    b.orders[o["client_order_id"]]["execs"].append(ExecReport("RACE", 100, 10.0, "t", fee_source="broker"))
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.FILLED and o["filled_qty"] == 100 and o["remaining_qty"] == 0


def test_partial_remainder_is_never_presented_as_filled(fund):
    """A broker 'filled' label with less than the requested quantity in executions stays partially filled."""
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    o = service.apply_report(o["id"], BrokerReport("filled", S.FILLED, "B1",
                                                   executions=[ExecReport("P1", 60, 10.0, "t")]), "t", CTX)
    assert o["state"] == S.PARTIAL and o["remaining_qty"] == 40 and not o["terminal"]


def test_broker_fills_are_booked_despite_halt_and_overfill(fund, monkeypatch):
    """Economic reality first: a halt or a policy breach never stops a fill the broker made from being recorded."""
    from api import governance as gov
    from api.oms import service
    monkeypatch.setattr(gov, "active_halt", lambda: {"kind": "manual", "reason": "test"})
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    b.fill(o["client_order_id"], 100, 10.0)
    b.fill(o["client_order_id"], 5, 10.0)                      # broker reports more than requested
    o = service.reconcile(o["id"], b)
    assert o["filled_qty"] == 105 and _pos() == 105
    assert "overfill" in [e["kind"] for e in service.events(o["id"])]


def test_rule_612_and_price_dependent_ticks():
    from api.oms import instruments as I
    r = {"available": True, "source": "t", "tick_rule": "rule_612", "quantity_increment": 1.0, "min_quantity": 1.0}
    assert I.tick_for(r, 1.0) == 0.01 and I.tick_for(r, 0.9999) == 0.0001
    assert I.check_rules(r, 10, {"limit_price": 12.34}) == []
    assert I.check_rules(r, 10, {"limit_price": 12.345})                  # sub-penny at ≥ $1
    assert I.check_rules(r, 10, {"limit_price": 0.1234}) == []              # sub-dollar: 0.0001 allowed
    assert I.check_rules(r, 10.5, {})                                       # whole shares
    assert I.check_rules({"available": False, "reason": "no metadata"}, 1, {})[0].startswith("price / quantity increments unavailable")
    assert I.check_rules({**r, "price_increment": 0.05}, 1, {"limit_price": 10.02})    # provider increment wins


def test_simulation_rules_are_declared_not_venue_rules():
    from api.oms import instruments as I
    us, gb, btc = (I.simulation_rules(I.identify(s)) for s in ("AAPL", "VOD.L", "BTC-USD"))
    assert us["tick_rule"] == "rule_612" and gb["tick_rule"] == "sim_split" and "simulation convention" in gb["notes"][0]
    assert btc["quantity_increment"] == 1e-8 and us["quantity_increment"] == 1.0
    assert "declared" in us["source"]


def test_alpaca_asset_rules_from_the_asset_record():
    from api.oms.adapters import AlpacaPaperAdapter
    from api.oms import instruments as I
    rec = I.identify("AAPL")
    ok = AlpacaPaperAdapter(session=_S(GET=_R(200, {"class": "us_equity", "tradable": True, "fractionable": True,
                                                       "min_order_size": "1", "status": "active", "exchange": "NASDAQ"})),
                            key="k", secret="s").asset_rules(rec)
    assert ok["available"] and ok["quantity_increment"] == 1.0 and ok["tick_rule"] == "rule_612" and ok["fractionable"]
    off = AlpacaPaperAdapter(session=_S(GET=_R(200, {"class": "us_equity", "tradable": False, "status": "inactive"})),
                             key="k", secret="s").asset_rules(rec)
    assert I.check_rules(off, 1, {})[0].startswith("the provider marks this instrument not tradable")
    assert not AlpacaPaperAdapter(session=_S(GET=_R(404)), key="k", secret="s").asset_rules(rec)["available"]
    otc = AlpacaPaperAdapter(session=_S(GET=_R(200, {"class": "us_equity", "tradable": True, "exchange": "OTC"})),
                             key="k", secret="s").asset_rules(rec)
    assert not otc["available"] and "not an NMS stock" in otc["reason"]
    assert not AlpacaPaperAdapter(session=_S(), key="", secret="").asset_rules(rec)["available"]
    assert I.execution_support(I.identify("VOD.L"), "broker_paper").startswith("VOD.L is listed outside the US")


# ── brackets: acceptance (application-managed exits, local simulator evaluation) ──
def _bracket(b, qty=100, tp=120.0, sl=90.0):
    from api.oms import service
    idea = _approved_idea(qty=qty)
    o = service.submit(_claim(idea, b, qty=qty, take_profit=tp, stop_loss=sl)["id"], b, "pm", CTX)
    return idea, o


def _kids(parent_id):
    from api.oms import service
    return {k["role"]: k for k in service.list_orders() if k["parent_id"] == parent_id}


def test_obsolete_exit_evaluation_is_discarded_not_clamped(fund):
    """The stop-loss was EVALUATED (a simulated fill computed) before its take-profit sibling filled and cancelled it.
    Applying that obsolete simulation result with its expectation discards it whole; nothing is booked or cut."""
    from api.oms import service
    b = FakeBroker()
    _, o = _bracket(b)
    b.fill(o["client_order_id"], 100, 100.0)
    service.reconcile(o["id"], b)
    sl = _kids(o["id"])["stop_loss"]
    snap = service._snapshot(sl)
    sl_report = _sim(85.0, cost=0.0).lookup(sl)                                      # computed, not yet applied
    service.reconcile(_kids(o["id"])["take_profit"]["id"], _sim(121.0, cost=0.0))    # TP fills → SL cancelled
    assert _kids(o["id"])["stop_loss"]["state"] == S.CANCELLED and _pos() == 0
    service.apply_report(sl["id"], sl_report, "late", CTX, expect=snap)
    assert _pos() == 0 and "simulation_result_discarded" in [e["kind"] for e in service.events(sl["id"])]
    assert service.executions(sl["id"]) == []


def test_exit_is_sized_to_the_position_before_evaluation(fund):
    """A manual sale of 70 elsewhere: the stop-loss is resized to the 30 still held BEFORE it is evaluated, so its
    execution is 30 as produced — no execution is cut after the fact."""
    from api import blotter_store
    from api.oms import service
    b = FakeBroker()
    _, o = _bracket(b)
    b.fill(o["client_order_id"], 100, 100.0)
    service.reconcile(o["id"], b)
    blotter_store.book_fill("Macro", "AAPL", -70, 101.0, 0.0, "pm", "manual")
    sl = service.reconcile(_kids(o["id"])["stop_loss"]["id"], _sim(85.0, cost=0.0))
    assert _pos() == 0 and sl["filled_qty"] == 30 and sl["quantity"] == 30 and sl["state"] == S.FILLED
    kinds = [e["kind"] for e in service.events(sl["id"])]
    assert "exit_resized_to_position" in kinds and "exit_capped" not in kinds
    assert service.executions(sl["id"])[0]["quantity"] == 30
    assert _kids(o["id"])["take_profit"]["state"] == S.CANCELLED


def test_exit_with_no_open_position_is_cancelled_before_evaluation(fund):
    from api import blotter_store
    from api.oms import service
    b = FakeBroker()
    _, o = _bracket(b)
    b.fill(o["client_order_id"], 100, 100.0)
    service.reconcile(o["id"], b)
    blotter_store.book_fill("Macro", "AAPL", -100, 101.0, 0.0, "pm", "manual")
    tp = service.reconcile(_kids(o["id"])["take_profit"]["id"], _sim(125.0, cost=0.0))
    assert tp["state"] == S.CANCELLED and tp["filled_qty"] == 0 and _pos() == 0
    assert "exit_cancelled_no_position" in [e["kind"] for e in service.events(tp["id"])]


def test_reported_executions_are_never_clamped_and_raise_incidents(fund, monkeypatch):
    """A broker reports more than requested, and an application exit reports more than the position: both are booked in
    full and each raises an incident; a governed fund is halted for new submissions."""
    from api import governance as gov
    from api.oms import service
    incidents, halts = [], []
    monkeypatch.setattr(gov, "open_incident", lambda k, d, u="system", sev="high": incidents.append(k) or 1)
    monkeypatch.setattr(gov, "settings", lambda: {"enabled": True})
    monkeypatch.setattr(gov, "active_halt", lambda: None)
    monkeypatch.setattr(gov, "start_halt", lambda k, r, u="system", test=False: halts.append(k) or {})
    b = FakeBroker()
    _, o = _bracket(b)
    b.fill(o["client_order_id"], 100, 100.0)
    b.fill(o["client_order_id"], 7, 100.0)                                         # overfill
    o = service.reconcile(o["id"], b)
    assert o["filled_qty"] == 107 and _pos() == 107 and incidents == ["overfill"] and halts == ["unexpected_exposure"]
    tp = _kids(o["id"])["take_profit"]
    service.apply_report(tp["id"], BrokerReport("filled", S.FILLED, tp["broker_order_id"],
                                                executions=[ExecReport("BIG", 150, 120.0, "t", fee_source="broker")]), "x", CTX)
    assert _pos() == -43 and service.executions(tp["id"])[0]["quantity"] == 150            # booked as reported
    assert "exit_reversed_position" in incidents


def test_parent_cancelled_after_partial_fill_keeps_exits_sized_to_the_fill(fund):
    from api.oms import service
    b = FakeBroker()
    _, o = _bracket(b)
    b.fill(o["client_order_id"], 40, 100.0)
    service.reconcile(o["id"], b)
    service.request_cancel(o["id"], b, "pm")
    b.set_status(o["client_order_id"], "canceled")
    assert service.reconcile(o["id"], b)["state"] == S.CANCELLED
    k = _kids(o["id"])
    assert k["take_profit"]["quantity"] == 40 and k["stop_loss"]["quantity"] == 40
    assert not k["take_profit"]["terminal"] and not k["stop_loss"]["terminal"]


def test_partial_exit_fill_resizes_the_sibling_and_survives_restart(fund):
    """Exit fills partly (simulator capped by a deterministic adapter), the sibling shrinks; the remaining exits are
    plain rows in the database, so a restarted worker's reconcile_all picks them up and evaluates them."""
    from api.oms import service
    b = FakeBroker()
    _, o = _bracket(b)
    b.fill(o["client_order_id"], 100, 100.0)
    service.reconcile(o["id"], b)
    tp = _kids(o["id"])["take_profit"]
    service.apply_report(tp["id"], BrokerReport("partially_filled", S.PARTIAL, tp["broker_order_id"],
                                                executions=[ExecReport("TP1", 30, 120.0, "t", fee_source="modelled")]), "sim", CTX)
    k = _kids(o["id"])
    assert k["take_profit"]["filled_qty"] == 30 and k["stop_loss"]["quantity"] == 70 and _pos() == 70
    # worker outage: nothing evaluates; on restart the loop finds both exits (working) and evaluates them
    out = service.reconcile_all(lambda m: _sim(85.0, cost=0.0))
    assert out["checked"] >= 2
    k = _kids(o["id"])
    assert k["stop_loss"]["state"] == S.FILLED and k["stop_loss"]["filled_qty"] == 70
    assert k["take_profit"]["state"] == S.CANCELLED and _pos() == 0


def test_reason_describes_the_current_state_only(fund):
    """After an uncertain submission is reconciled, the order no longer shows 'response lost' as its reason; the
    history keeps it."""
    from api.oms import service
    b = FakeBroker()
    b.lose_response = True
    o = service.submit(_claim(_approved_idea(), b)["id"], b, "pm", CTX)
    assert "ReadTimeout" in o["reason"]
    o = service.reconcile(o["id"], b)
    assert o["state"] == S.ACK and not o["reason"]
    assert any(e["kind"] == "submission_uncertain" for e in service.events(o["id"]))


def test_bust_with_later_partial_close_and_fees_matches_history_without_it(fund):
    """100@10, 100@12, sell 50@13 (fees on each); bust the 12 fill. The books must equal the history with only 100@10
    and the 50@13 sale: position 50 @ 10, realised 150, fees of the remaining two fills — not 50 @ 9 with 100 realised."""
    from api.oms import service
    b = FakeBroker()
    o = service.submit(_claim(_approved_idea(qty=200), b, qty=200)["id"], b, "pm", CTX)
    b.fill(o["client_order_id"], 100, 10.0, "A1")
    b.fill(o["client_order_id"], 100, 12.0, "A2")
    service.reconcile(o["id"], b)
    s_ = service.submit(_claim(_approved_idea(side="SELL", qty=50), b, side="SELL", qty=50)["id"], b, "pm", CTX)
    b.fill(s_["client_order_id"], 50, 13.0, "S1")
    service.reconcile(s_["id"], b)
    service.bust(o["id"], "A2", "risk", "broker bust", ctx=CTX)
    q, avg, realized, fees, cash = _book_state()
    assert (q, avg) == pytest.approx((50, 10.0)) and realized == pytest.approx(150.0) and fees == pytest.approx(2.0)
    assert cash == pytest.approx(1_000_000 - 50 * 10.0 + 150.0 - 2.0)
    service.bust(o["id"], "A1", "risk", "second bust", ctx=CTX)          # an earlier fill, after a later one: replayed
    q, avg, realized, fees, cash = _book_state()
    assert (q, avg) == pytest.approx((-50, 13.0)) and realized == pytest.approx(0.0) and fees == pytest.approx(1.0)
    with pytest.raises(ValueError, match="earlier fill"):     # S1's recorded state predates the A1/A2 busts: refused
        service.bust(s_["id"], "S1", "risk", "bust the sale too", ctx=CTX)
    # the refusal comes before any write: position, P&L, fees and cash are exactly as they were
    assert _book_state() == pytest.approx((q, avg, realized, fees, cash))


@pytest.mark.parametrize("algorithm", ["twap", "vwap"])
def test_alpaca_algo_limit_instruction(algorithm):
    from api.oms.adapters import AlpacaPaperAdapter, LocalSimulator, Refused
    from api.oms.ticket import errors
    order = dict(symbol="SPY", quantity=100, side="BUY", order_type=algorithm,
                 limit_price=500, tif="day", client_order_id="approved-algo")
    session = _S(POST=_R(200, {"id": "a1", "status": "accepted", "filled_qty": "0"}))
    adapter = AlpacaPaperAdapter(session=session)
    assert errors(order, LocalSimulator().capabilities())
    assert adapter.submit(order).state == S.ACK
    body = session.calls[0][2]
    assert body["type"] == "limit" and body["limit_price"] == "500"
    assert body["advanced_instructions"] == {"algorithm": algorithm.upper()}
    assert body["client_order_id"] == "approved-algo"
    with pytest.raises(Refused):
        adapter.submit(dict(order, tif="gtc"))
    assert len(session.calls) == 1


def test_cpi_decision_reads_only_linked_paper_cashflows(fund, tmp_path, monkeypatch):
    from api import funds
    from api.ml import inflation_pilot as pilot
    from api.ml.cpi_paper import paper_result
    from api.oms import service
    monkeypatch.setattr(pilot.ledger, "ROOT", tmp_path / "research")
    period = datetime.now(pilot.NY).strftime("%Y-%m")
    pilot.ledger.append("cpi_first_print", "fixture", {"period": period})
    idea = _approved_idea()
    decision = pilot.save_decision(funds.current(), "pm", period, .3, "review exposure", idea)
    recorded = pilot.ledger.events("cpi_analyst_decision", 1)[0]["recorded_at"]
    assert paper_result(funds.current(), idea, recorded)["net_pnl"] is None
    time.sleep(.005)
    sim = _sim(100, cost=0)
    sim.commission_bps = 10.
    order = service.submit(_sim_claim(idea, take_profit=120.)["id"], sim, "pm", CTX)
    assert paper_result(funds.current(), idea, recorded)["position"] == 100
    assert decision == pilot.save_decision(funds.current(), "pm", period, .3, "review exposure", idea)
    with pytest.raises(ValueError, match="before its first order"):
        pilot.save_decision(funds.current(), "analyst", period, .4, "hold", idea)
    exit_sim = _sim(121, cost=0)
    exit_sim.commission_bps = 10.
    service.reconcile(_kids(order["id"])["take_profit"]["id"], exit_sim)
    review = paper_result(funds.current(), idea, recorded)
    assert review["position"] == 0
    assert review["costs"] == pytest.approx(22.1)
    assert review["net_pnl"] == pytest.approx(2077.9)
