"""
Order management system: durable order intents, an atomic submission claim, reconciliation and an idempotent ledger.

Flow for one approved order (a trade idea with side + quantity, api/routers/fund.py):

  claim()        ONE IMMEDIATE transaction re-reads the idea (must be Approved), refuses when an earlier attempt is
                 unsettled / working / has fills, and inserts the intent in `submitting` with a stable client order
                 id (MM-<fund>-<idea>-<attempt>). Two concurrent execute requests: exactly one claims.
  submit()       calls the adapter outside any transaction:
                   report      → apply_report (below)
                   Uncertain   → `submission_unknown`; settled only by lookup(client order id), never by re-sending
                   Refused     → `rejected` (a new attempt is allowed)
                   Unavailable → `rejected` with the reason; nothing was sent
                 If recording the broker's answer fails (database error after acceptance) the intent stays
                 `submitting`; reconciliation finds it by client order id.
  apply_report() ONE transaction: each execution is inserted with UNIQUE(order_id, exec_id) — a duplicate is a no-op —
                 and only a newly inserted execution books its fill (positions + blotter) and moves the order's
                 cumulative quantity; the order state follows states.resolve (monotone); when the entry order
                 reaches a final state with fills, the trade idea becomes Executed in the same transaction.
  reconcile()    background (and on demand): stale `submitting`, `submission_unknown` and working orders are looked
                 up at the adapter; a lookup that authoritatively finds nothing (after a grace period) marks the
                 attempt `rejected` so a new one may be made.
  cancel()       records `cancel_pending`; only the adapter's report confirms `cancelled`; fills that arrive while the
                 cancel is pending are booked.
  bust()         a broker bust / correction is a new, explicit execution row with the opposite ledger effect — history
                 is never rewritten.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from api.oms import states as S
from api.oms.adapters import (AdapterError, BrokerReport, ExecReport, LocalSimulator, Refused, Uncertain,
                              Unavailable)
from api.portfolio_store import _conn

EPS = 1e-9
STALE_SUBMITTING_S = 30          # a `submitting` claim older than this is reconciled as if the process died
NOT_FOUND_GRACE_S = 120          # a lookup that finds nothing within this window is not yet conclusive

_init_lock = threading.Lock()
_initialized: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _age_s(ts: Optional[str]) -> float:
    if not ts:
        return 1e9
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(ts)).total_seconds()
    except ValueError:
        return 1e9


# ── schema ───────────────────────────────────────────────────────────────────
def init_db() -> None:
    from api import blotter_store
    from api.portfolio_store import _db_path
    key = str(_db_path())
    if key in _initialized:
        return
    with _init_lock:
        if key in _initialized:
            return
        blotter_store.init_db()
        with _conn() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS oms_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_order_id TEXT NOT NULL UNIQUE,
                idea_id INTEGER, attempt INTEGER NOT NULL DEFAULT 1,
                fund TEXT, account TEXT, execution_mode TEXT NOT NULL, adapter TEXT NOT NULL,
                book TEXT, symbol TEXT NOT NULL, instrument TEXT,
                side TEXT NOT NULL, quantity REAL NOT NULL,
                order_type TEXT NOT NULL DEFAULT 'market', limit_price REAL, stop_price REAL,
                tif TEXT NOT NULL DEFAULT 'day', session TEXT NOT NULL DEFAULT 'regular',
                parent_id INTEGER, oco_group TEXT, role TEXT NOT NULL DEFAULT 'entry', protection TEXT,
                state TEXT NOT NULL, broker_status TEXT, broker_order_id TEXT, broker_raw TEXT,
                filled_qty REAL NOT NULL DEFAULT 0, avg_fill_price REAL, fees REAL NOT NULL DEFAULT 0,
                fees_source TEXT, exec_count INTEGER NOT NULL DEFAULT 0,
                decision_price REAL, arrival_quote TEXT,
                stop_triggered INTEGER DEFAULT 0, sim_last_bar TEXT, sim_day_used INTEGER DEFAULT 0,
                claim_token TEXT, claimed_at TEXT, submitted_at TEXT, acknowledged_at TEXT, first_fill_at TEXT,
                last_reconciled_at TEXT, terminal_at TEXT, reason TEXT,
                created_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS ix_oms_orders_idea ON oms_orders(idea_id);
            CREATE INDEX IF NOT EXISTS ix_oms_orders_state ON oms_orders(state);
            CREATE TABLE IF NOT EXISTS oms_order_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, ts TEXT NOT NULL, kind TEXT NOT NULL,
                from_state TEXT, to_state TEXT, broker_status TEXT, detail TEXT, user TEXT);
            CREATE INDEX IF NOT EXISTS ix_oms_events_order ON oms_order_events(order_id);
            CREATE TABLE IF NOT EXISTS oms_executions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, exec_id TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'fill', corrects_exec_id TEXT, broker_order_id TEXT,
                exec_ts TEXT, received_at TEXT NOT NULL, quantity REAL NOT NULL, price REAL NOT NULL,
                fees REAL, taxes REAL, fee_source TEXT, reference_price REAL, est_cost_bps REAL, currency TEXT,
                trade_id INTEGER, raw TEXT, UNIQUE(order_id, exec_id));
            """)
            c.commit()
        _initialized.add(key)


# ── reads ────────────────────────────────────────────────────────────────────
def _decode(r) -> Dict[str, Any]:
    d = dict(r)
    for k in ("instrument", "arrival_quote", "broker_raw"):
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except ValueError:
                pass
    d["remaining_qty"] = max(float(d["quantity"]) - float(d["filled_qty"] or 0), 0.0)
    d["terminal"] = d["state"] in S.TERMINAL
    return d


def get(order_id: int, conn=None) -> Optional[Dict[str, Any]]:
    init_db()
    if conn is not None:
        r = conn.execute("SELECT * FROM oms_orders WHERE id = ?", (order_id,)).fetchone()
        return _decode(r) if r else None
    with _conn() as c:
        r = c.execute("SELECT * FROM oms_orders WHERE id = ?", (order_id,)).fetchone()
    return _decode(r) if r else None


def list_orders(view: Optional[str] = None, idea_id: Optional[int] = None, limit: int = 200) -> List[Dict[str, Any]]:
    """view: working | unsettled | executions | rejected | terminal | None (all)."""
    init_db()
    q, a = "SELECT * FROM oms_orders WHERE 1=1", []
    if view == "working":
        q += f" AND state IN ({','.join('?' * len(S.WORKING))})"
        a += list(S.WORKING)
    elif view == "unsettled":
        q += f" AND state IN ({','.join('?' * len(S.UNSETTLED))})"
        a += list(S.UNSETTLED)
    elif view == "rejected":
        q += " AND state = ?"
        a.append(S.REJECTED)
    elif view == "terminal":
        q += f" AND state IN ({','.join('?' * len(S.TERMINAL))})"
        a += list(S.TERMINAL)
    elif view == "executions":
        q += " AND filled_qty > 0"
    if idea_id is not None:
        q += " AND idea_id = ?"
        a.append(idea_id)
    q += f" ORDER BY id DESC LIMIT {int(limit)}"
    with _conn() as c:
        return [_decode(r) for r in c.execute(q, a)]


def executions(order_id: Optional[int] = None, limit: int = 500, *, symbol=None, side=None, before=None, start=None, end=None) -> List[Dict[str, Any]]:
    init_db()
    q, a = "SELECT e.*, o.symbol, o.side, o.book, o.execution_mode FROM oms_executions e JOIN oms_orders o ON o.id = e.order_id", []
    conditions = []
    for column, value in (("e.order_id", order_id), ("o.symbol", symbol), ("o.side", side)):
        if value is not None:
            conditions.append(column + " = ?")
            a.append(value)
    for operator, day in ((">=", start), ("<=", end)):
        if day is not None:
            conditions.append(f"date(e.received_at) {operator} ?")
            a.append(day.isoformat())
    if before is not None:
        conditions.append("e.id < ?")
        a.append(before)
    if conditions:
        q += " WHERE " + " AND ".join(conditions)
    q += " ORDER BY e.id DESC LIMIT ?"
    a.append(limit)
    with _conn() as c:
        return [dict(r) for r in c.execute(q, a)]


def events(order_id: int) -> List[Dict[str, Any]]:
    init_db()
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM oms_order_events WHERE order_id = ? ORDER BY id", (order_id,))]
    for r in rows:
        if r.get("detail"):
            try:
                r["detail"] = json.loads(r["detail"])
            except ValueError:
                pass
    return rows


def _event(conn, order_id: int, kind: str, frm: Optional[str], to: Optional[str], user: str = "system",
           broker_status: Optional[str] = None, detail: Any = None) -> None:
    conn.execute("INSERT INTO oms_order_events (order_id, ts, kind, from_state, to_state, broker_status, detail, user) "
                 "VALUES (?,?,?,?,?,?,?,?)", (order_id, _now(), kind, frm, to, broker_status,
                                              json.dumps(detail, default=str) if detail is not None else None, user))


def _idea_transition(conn, idea_id: int, new_state: str, user: str, note: str) -> None:
    r = conn.execute("SELECT state, state_history FROM pm_trade_ideas WHERE id = ?", (idea_id,)).fetchone()
    if not r or r["state"] == new_state:
        return
    try:
        hist = json.loads(r["state_history"] or "[]")
    except ValueError:
        hist = []
    hist.append({"state": new_state, "at": _now(), "by": user, "note": note})
    conn.execute("UPDATE pm_trade_ideas SET state = ?, updated_at = ?, state_history = ? WHERE id = ?",
                 (new_state, _now(), json.dumps(hist), idea_id))


# ── claim + submit ───────────────────────────────────────────────────────────
class ClaimRefused(Exception):
    """The order can't be claimed for submission (message + the blocking intent, if any)."""

    def __init__(self, message: str, existing: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.existing = existing


def claim(idea_id: int, terms: Dict[str, Any], mode: str, adapter_name: str, user: str, account: Optional[str],
          instrument: Dict[str, Any], arrival_quote: Optional[Dict[str, Any]] = None,
          decision_price: Optional[float] = None, checks: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Atomically create the intent in `submitting` for an Approved idea. Raises ClaimRefused."""
    from api import funds
    init_db()
    with _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            idea = c.execute("SELECT * FROM pm_trade_ideas WHERE id = ?", (idea_id,)).fetchone()
            if not idea:
                raise ClaimRefused("order not found")
            if idea["state"] != "Approved":
                raise ClaimRefused(f"only Approved orders can be executed (order is {idea['state']})")
            prev = [_decode(r) for r in c.execute(
                "SELECT * FROM oms_orders WHERE idea_id = ? AND role = 'entry' ORDER BY attempt", (idea_id,))]
            for p in prev:
                if p["state"] in S.UNSETTLED:
                    raise ClaimRefused(f"attempt {p['attempt']} is {p['state']}: it must be reconciled with the broker "
                                       "before any new submission", p)
                if p["state"] in S.WORKING:
                    raise ClaimRefused(f"attempt {p['attempt']} is already {p['state']} at the broker", p)
                if p["filled_qty"] > EPS:
                    raise ClaimRefused(f"attempt {p['attempt']} has fills ({p['filled_qty']:g}); create a new order "
                                       "for any remainder", p)
            attempt = len(prev) + 1
            coid = f"MM-{funds.current()}-{idea_id}-{attempt}"
            now = _now()
            cur = c.execute(
                "INSERT INTO oms_orders (client_order_id, idea_id, attempt, fund, account, execution_mode, adapter, book, "
                "symbol, instrument, side, quantity, order_type, limit_price, stop_price, tif, session, role, protection, "
                "state, decision_price, arrival_quote, claim_token, claimed_at, created_by, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (coid, idea_id, attempt, funds.current(), account, mode, adapter_name, idea["book"],
                 str(idea["symbol"]).upper(), json.dumps(instrument), terms["side"], float(terms["quantity"]),
                 terms.get("order_type") or "market", terms.get("limit_price"), terms.get("stop_price"),
                 terms.get("tif") or "day", terms.get("session") or "regular", "entry",
                 "application" if terms.get("take_profit") or terms.get("stop_loss") else None,
                 S.SUBMITTING, decision_price, json.dumps(arrival_quote) if arrival_quote else None,
                 uuid.uuid4().hex, now, user, now, now))
            oid = cur.lastrowid
            _event(c, oid, "created", None, S.DRAFT, user, detail={"terms": terms})
            _event(c, oid, "validated", S.DRAFT, S.VALIDATED, user, detail=checks)
            _event(c, oid, "claimed", S.VALIDATED, S.SUBMITTING, user, detail={"client_order_id": coid})
            if terms.get("take_profit") or terms.get("stop_loss"):
                c.execute("UPDATE oms_orders SET oco_group = ? WHERE id = ?", (f"BR-{oid}", oid))
                _event(c, oid, "bracket_planned", S.SUBMITTING, S.SUBMITTING, user,
                       detail={"take_profit": terms.get("take_profit"), "stop_loss": terms.get("stop_loss"),
                               "protection": "application-managed (local simulator), sized to the entry's fills"})
            c.commit()
        except Exception:
            c.rollback()
            raise
    return get(oid)


def submit(order_id: int, adapter, user: str, ctx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Send a claimed intent to its adapter and record the outcome (see module docstring)."""
    o = get(order_id)
    if not o or o["state"] != S.SUBMITTING:
        raise ValueError("order is not claimed for submission")
    with _conn() as c:
        c.execute("UPDATE oms_orders SET submitted_at = ?, updated_at = ? WHERE id = ?", (_now(), _now(), order_id))
        c.commit()
    try:
        rep = adapter.submit(o)
    except Uncertain as e:
        _set_state(order_id, S.UNKNOWN, user, "submission_uncertain", str(e))
        return get(order_id)
    except (Refused, Unavailable) as e:
        _set_state(order_id, S.REJECTED, user, "rejected" if isinstance(e, Refused) else "adapter_unavailable", str(e))
        return get(order_id)
    except Exception as e:                                                     # noqa: BLE001 — unknown: assume sent
        _set_state(order_id, S.UNKNOWN, user, "submission_error", f"{type(e).__name__}: {e}")
        return get(order_id)
    return apply_report(order_id, rep, user, ctx)


def _set_state(order_id: int, to: str, user: str, kind: str, reason: str) -> None:
    with _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        o = get(order_id, c)
        if o and S.can_move(o["state"], to):
            c.execute("UPDATE oms_orders SET state = ?, reason = ?, updated_at = ?, terminal_at = ? WHERE id = ?",
                      (to, reason, _now(), _now() if to in S.TERMINAL else None, order_id))
            _event(c, order_id, kind, o["state"], to, user, detail={"reason": reason})
        c.commit()


# ── reports, executions and the ledger ───────────────────────────────────────
def fill_context(symbol: str) -> Dict[str, Any]:
    """FX rates for booking a fill of `symbol` (computed before the ledger transaction)."""
    from api import fund_store
    from api.calculations import fx_accounting
    base = fund_store.get_settings().get("base_currency") or "USD"
    try:
        ccy, usd_unit, b_per_usd = fx_accounting.fill_rates(symbol, base)
    except Exception:                                                          # noqa: BLE001 — rates unknown
        ccy, usd_unit, b_per_usd = None, None, None
    return {"currency": ccy, "usd_per_unit": usd_unit, "base_currency": base, "base_per_usd": b_per_usd}


def _snapshot(o: Dict[str, Any]) -> tuple:
    return (o["state"], float(o["quantity"]), float(o["filled_qty"]))


def apply_report(order_id: int, rep: BrokerReport, user: str = "system",
                 ctx: Optional[Dict[str, Any]] = None, expect: Optional[tuple] = None) -> Dict[str, Any]:
    """Record one broker / simulator report atomically (executions deduplicated; state monotone).

    `expect` (state, quantity, filled) is given for results the APPLICATION computed (simulator evaluations of its own
    exits): if the order changed after the evaluation started, the result is obsolete and discarded whole — it is a
    hypothetical, not a broker fact. Broker reports are never discarded. Unexpected exposure found while booking opens
    an incident after commit (and a halt when the fund's governance is on)."""
    o = get(order_id)
    if not o:
        raise ValueError("order not found")
    needs_ctx = rep.executions or (rep.cum_qty or 0) > float(o["filled_qty"]) + EPS
    ctx = dict(ctx) if ctx is not None else (fill_context(o["symbol"]) if needs_ctx else {})
    with _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            cur = get(order_id, c)
            if expect is not None and _snapshot(cur) != tuple(expect):
                _event(c, order_id, "simulation_result_discarded", cur["state"], cur["state"], user,
                       detail={"expected": list(expect), "found": list(_snapshot(cur)),
                               "why": "the exit changed while it was being evaluated; it is evaluated again next cycle"})
            else:
                _apply_report_in(c, order_id, rep, user, ctx)
            c.commit()
        except Exception:
            c.rollback()
            raise
    _raise_alerts(ctx.get("_alerts") or [], user)
    return get(order_id)


def _raise_alerts(alerts: List[tuple], user: str) -> None:
    """Unexpected exposure → an incident; in a governed fund also a halt of new submissions (the existing control)."""
    if not alerts:
        return
    try:
        from api import governance as gov
        for kind, desc in alerts:
            gov.open_incident(kind, desc, user, "high")
        if gov.settings().get("enabled") and not gov.active_halt():
            gov.start_halt("unexpected_exposure", "; ".join(d for _, d in alerts)[:500], user)
    except Exception:                                                          # noqa: BLE001 — never lose the booking
        import logging
        logging.getLogger(__name__).exception("could not raise an exposure incident: %s", alerts)


def _apply_report_in(c, order_id: int, rep: BrokerReport, user: str, ctx: Dict[str, Any]) -> None:
    o = get(order_id, c)
    before = o["state"]
    now = _now()
    sets: Dict[str, Any] = {"broker_status": rep.raw_status, "updated_at": now, "last_reconciled_at": now}
    if rep.broker_order_id and not o.get("broker_order_id"):
        sets["broker_order_id"] = rep.broker_order_id
    if rep.raw:
        sets["broker_raw"] = json.dumps(rep.raw, default=str)
    for k in ("stop_triggered", "sim_last_bar", "sim_day_used"):
        if k in rep.updates:
            sets[k] = rep.updates[k]
    if sets:
        c.execute(f"UPDATE oms_orders SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", [*sets.values(), order_id])
    execs = list(rep.executions)
    if not execs and rep.cum_qty is not None and rep.cum_qty > float(o["filled_qty"]) + EPS and rep.avg_price:
        # cumulative-only adapters: derive the increment (idempotent id = broker order id + cumulative quantity)
        q0, p0 = float(o["filled_qty"]), float(o["avg_fill_price"] or 0)
        q1, p1 = float(rep.cum_qty), float(rep.avg_price)
        px = (q1 * p1 - q0 * p0) / (q1 - q0)
        execs.append(ExecReport(exec_id=f"{rep.broker_order_id or o.get('broker_order_id')}:cum:{q1:g}",
                                quantity=q1 - q0, price=px, ts=now, fee_source="not_reported",
                                raw={"derived_from": {"cum_qty": q1, "avg_price": p1, "prev_cum": q0, "prev_avg": p0}}))
    for ex in execs:
        _apply_execution_in(c, order_id, ex, user, ctx)
    o = get(order_id, c)
    to = S.resolve(o["state"], rep.state, float(o["filled_qty"]), float(o["quantity"]))
    if to != o["state"]:
        # the reason describes the CURRENT state; earlier reasons stay in the event history
        upd = {"state": to, "updated_at": now, "reason": rep.reason or None}
        if to in (S.ACK, S.PARTIAL, S.FILLED) and not o.get("acknowledged_at"):
            upd["acknowledged_at"] = now
        if to in S.TERMINAL:
            upd["terminal_at"] = now
        c.execute(f"UPDATE oms_orders SET {', '.join(f'{k} = ?' for k in upd)} WHERE id = ?", [*upd.values(), order_id])
        _event(c, order_id, "state", o["state"], to, user, rep.raw_status, {"reason": rep.reason} if rep.reason else None)
    elif rep.state != to and rep.state not in (o["state"],):
        _event(c, order_id, "report_ignored", o["state"], o["state"], user, rep.raw_status,
               {"reported": rep.state, "why": "would move the order backwards or out of a final state"})
    o = get(order_id, c)
    if o["role"] == "entry":
        _after_entry_change(c, o, before, user)
    else:
        _after_child_change(c, o, user)


def _position_qty(c, book: str, symbol: str) -> float:
    return sum(float(r["quantity"]) for r in c.execute("SELECT quantity FROM positions WHERE book = ? AND UPPER(symbol) = ?",
                                                        (book, symbol.upper())))


def _exit_allowance(c, o: Dict[str, Any]) -> float:
    """How much an application-managed exit may still execute: its remaining quantity, and never more than the position
    it protects currently holds in that direction (an exit must not reverse a position that was reduced elsewhere)."""
    pos = _position_qty(c, o["book"], o["symbol"])
    open_in_direction = max(pos, 0.0) if o["side"] == "SELL" else max(-pos, 0.0)
    return max(min(float(o["quantity"]) - float(o["filled_qty"]), open_in_direction), 0.0)


def size_exit(order_id: int, user: str = "reconciler") -> Optional[Dict[str, Any]]:
    """BEFORE an application-managed exit is evaluated: resize it to the open position it protects, or cancel it when
    nothing is left to protect. Sizing happens here — executions are never cut afterwards."""
    with _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        o = get(order_id, c)
        if o and o["role"] != "entry" and o.get("protection") == "application" and o["state"] not in S.TERMINAL:
            allow = _exit_allowance(c, o)
            remaining = float(o["quantity"]) - float(o["filled_qty"])
            if allow <= EPS:
                c.execute("UPDATE oms_orders SET state = ?, quantity = ?, terminal_at = ?, updated_at = ?, reason = ? WHERE id = ?",
                          (S.CANCELLED, float(o["filled_qty"]), _now(), _now(), "position no longer open: exit cancelled", order_id))
                _event(c, order_id, "exit_cancelled_no_position", o["state"], S.CANCELLED, user,
                       detail={"remaining": remaining, "why": "the protected position was closed outside the bracket"})
            elif allow < remaining - EPS:
                c.execute("UPDATE oms_orders SET quantity = ?, updated_at = ? WHERE id = ?",
                          (float(o["filled_qty"]) + allow, _now(), order_id))
                _event(c, order_id, "exit_resized_to_position", o["state"], o["state"], user,
                       detail={"from": remaining, "to": allow, "why": "the protected position was reduced outside the bracket"})
        c.commit()
    return get(order_id)


def _apply_execution_in(c, order_id: int, ex: ExecReport, user: str, ctx: Dict[str, Any]) -> bool:
    """Insert one execution and book it IN FULL; False (no effect) only when the same execution was already recorded.

    Every reported execution is booked as reported — never cut to make the book look safe. Unexpected exposure it
    creates (an overfill, or an exit that reverses or opens a position) is recorded as an alert that apply_report
    turns into an incident (and a halt in a governed fund) after the transaction commits."""
    from api import blotter_store
    o = get(order_id, c)
    cur = c.execute(
        "INSERT OR IGNORE INTO oms_executions (order_id, exec_id, kind, broker_order_id, exec_ts, received_at, quantity, "
        "price, fees, taxes, fee_source, reference_price, est_cost_bps, currency, raw) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (order_id, ex.exec_id, "fill", o.get("broker_order_id"), ex.ts, _now(), float(ex.quantity), float(ex.price),
         ex.fees, ex.taxes, ex.fee_source, ex.reference_price, ex.est_cost_bps, ctx.get("currency"),
         json.dumps(ex.raw, default=str)))
    if cur.rowcount == 0:
        _event(c, order_id, "duplicate_execution", o["state"], o["state"], user, detail={"exec_id": ex.exec_id})
        return False
    eid = cur.lastrowid
    sign = 1 if o["side"] == "BUY" else -1
    q = float(ex.quantity)
    alerts = ctx.setdefault("_alerts", [])
    if float(o["filled_qty"]) + q > float(o["quantity"]) + EPS:
        _event(c, order_id, "overfill", o["state"], o["state"], user,
               detail={"exec_id": ex.exec_id, "filled_before": o["filled_qty"], "exec_qty": q, "requested": o["quantity"]})
        alerts.append(("overfill", f"Order {o['client_order_id']} ({o['symbol']}): executions {float(o['filled_qty']) + q:g} "
                                   f"exceed the requested {float(o['quantity']):g} — booked as reported"))
    pos_before = _position_qty(c, o["book"], o["symbol"]) if o["role"] != "entry" else None
    fx = dict(ctx) | {"ts": ex.ts, "taxes": ex.taxes, "reference_price": ex.reference_price,
                      "est_cost_bps": ex.est_cost_bps}
    source = {"local_simulation": "simulated", "broker_paper": o["adapter"]}.get(o["execution_mode"], o["adapter"])
    if o["role"] != "entry":
        source += f":{o['role']}"
    trade = blotter_store.book_fill_in(c, o["book"], o["symbol"], sign * q, float(ex.price), float(ex.fees or 0),
                                       user, source, o["idea_id"] if o["role"] == "entry" else None, fx=fx)
    c.execute("UPDATE oms_executions SET trade_id = ? WHERE id = ?", (trade["id"], eid))
    if pos_before is not None:
        pos_after = float(trade["position_after"])
        if (pos_before > EPS and pos_after < -EPS) or (pos_before < -EPS and pos_after > EPS) or abs(pos_before) <= EPS:
            alerts.append(("exit_reversed_position", f"Exit {o['client_order_id']} ({o['symbol']}) moved the position from "
                                                     f"{pos_before:g} to {pos_after:g} — booked as reported"))
            _event(c, order_id, "unexpected_exposure", o["state"], o["state"], user,
                   detail={"exec_id": ex.exec_id, "position_before": pos_before, "position_after": pos_after})
    new_q = float(o["filled_qty"]) + q
    avg = ((float(o["filled_qty"]) * float(o["avg_fill_price"] or 0)) + q * float(ex.price)) / new_q if new_q else None
    fee_src = ex.fee_source if not o.get("fees_source") or o["fees_source"] == ex.fee_source else "mixed"
    c.execute("UPDATE oms_orders SET filled_qty = ?, avg_fill_price = ?, fees = fees + ?, fees_source = ?, "
              "exec_count = exec_count + 1, first_fill_at = COALESCE(first_fill_at, ?), updated_at = ? WHERE id = ?",
              (new_q, avg, float(ex.fees or 0) + float(ex.taxes or 0), fee_src, ex.ts, _now(), order_id))
    _event(c, order_id, "execution", o["state"], o["state"], user,
           detail={"exec_id": ex.exec_id, "quantity": q, "price": ex.price, "fees": ex.fees, "taxes": ex.taxes,
                   "fee_source": ex.fee_source, "trade_id": trade["id"]})
    return True


def _after_entry_change(c, o: Dict[str, Any], before: str, user: str) -> None:
    """Idea state and bracket children follow the entry order."""
    if o["idea_id"] and o["state"] in S.TERMINAL and before not in S.TERMINAL:
        f, q = float(o["filled_qty"]), float(o["quantity"])
        if f > EPS:
            note = (f"{o['execution_mode']} fill {f:g} @ {o['avg_fill_price']:.4f}" if f >= q - EPS else
                    f"{o['execution_mode']}: {f:g} of {q:g} filled @ {o['avg_fill_price']:.4f}, remainder {o['state']}")
            _idea_transition(c, o["idea_id"], "Executed", user, note)
        elif o["state"] in (S.CANCELLED, S.EXPIRED):
            _idea_transition(c, o["idea_id"], "Closed", user, f"order {o['state']} with no fill")
        # rejected with no fill: the idea stays Approved so a corrected attempt can be claimed (re-checked on submit)
    if o.get("oco_group"):
        _sync_children(c, o, user)


def _sync_children(c, parent: Dict[str, Any], user: str) -> None:
    """Application-managed bracket: take-profit (limit) and stop-loss (stop) children sized to the entry's fills.
    Created on the first fill; resized on later fills; an OCO pair shares the protected quantity."""
    filled = float(parent["filled_qty"])
    if filled <= EPS:
        return
    ev = c.execute("SELECT detail FROM oms_order_events WHERE order_id = ? AND kind = 'bracket_planned' ORDER BY id DESC "
                   "LIMIT 1", (parent["id"],)).fetchone()
    plan = json.loads(ev["detail"]) if ev and ev["detail"] else {}
    exit_side = "SELL" if parent["side"] == "BUY" else "BUY"
    kids = {r["role"]: _decode(r) for r in c.execute("SELECT * FROM oms_orders WHERE parent_id = ?", (parent["id"],))}
    done = sum(float(k["filled_qty"]) for k in kids.values())
    for role, otype, px_key in (("take_profit", "limit", "limit_price"), ("stop_loss", "stop", "stop_price")):
        px = plan.get(role)
        if px is None:
            continue
        k = kids.get(role)
        if k is None:
            now = _now()
            cur = c.execute(
                "INSERT INTO oms_orders (client_order_id, idea_id, attempt, fund, account, execution_mode, adapter, book, "
                f"symbol, instrument, side, quantity, order_type, {px_key}, tif, session, parent_id, oco_group, role, "
                "protection, state, broker_order_id, created_by, created_at, updated_at, acknowledged_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"{parent['client_order_id']}-{role.upper()}", parent["idea_id"], parent["attempt"], parent["fund"],
                 parent["account"], parent["execution_mode"], parent["adapter"], parent["book"], parent["symbol"],
                 json.dumps(parent.get("instrument")), exit_side, filled - done, otype, float(px), "gtc", "regular",
                 parent["id"], parent["oco_group"], role, "application", S.ACK,
                 f"SIM-{parent['client_order_id']}-{role.upper()}", user, now, now, now))
            _event(c, cur.lastrowid, "created", None, S.ACK, user,
                   detail={"parent": parent["id"], "protection": "application-managed", "quantity": filled - done})
        elif k["state"] not in S.TERMINAL:
            target = float(k["filled_qty"]) + (filled - done)
            if abs(target - float(k["quantity"])) > EPS:
                c.execute("UPDATE oms_orders SET quantity = ?, updated_at = ? WHERE id = ?", (target, _now(), k["id"]))
                _event(c, k["id"], "resized", k["state"], k["state"], user,
                       detail={"from": k["quantity"], "to": target, "why": "entry fills changed"})


def _after_child_change(c, child: Dict[str, Any], user: str) -> None:
    """OCO: a child's fill reduces its sibling; the sibling is cancelled when nothing remains to protect."""
    if not child.get("parent_id"):
        return
    parent = get(child["parent_id"], c)
    kids = [_decode(r) for r in c.execute("SELECT * FROM oms_orders WHERE parent_id = ?", (child["parent_id"],))]
    done = sum(float(k["filled_qty"]) for k in kids)
    left = float(parent["filled_qty"]) - done
    if child["state"] == S.FILLED:
        left = 0.0                      # one-cancels-other: a completed exit closes the protection for its siblings
    for k in kids:
        if k["id"] == child["id"] or k["state"] in S.TERMINAL:
            continue
        target = float(k["filled_qty"]) + max(left, 0.0)
        if left <= EPS:
            c.execute("UPDATE oms_orders SET state = ?, quantity = ?, terminal_at = ?, updated_at = ?, reason = ? "
                      "WHERE id = ?", (S.CANCELLED, float(k["filled_qty"]), _now(), _now(), "OCO sibling filled", k["id"]))
            _event(c, k["id"], "oco_cancel", k["state"], S.CANCELLED, user, detail={"sibling": child["id"]})
        elif abs(target - float(k["quantity"])) > EPS:
            c.execute("UPDATE oms_orders SET quantity = ?, updated_at = ? WHERE id = ?", (target, _now(), k["id"]))
            _event(c, k["id"], "resized", k["state"], k["state"], user, detail={"to": target, "why": "OCO sibling fill"})


def bust(order_id: int, exec_id: str, user: str, reason: str, corrected_price: Optional[float] = None,
         ctx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Reverse one execution with an explicit opposite ledger entry (and optionally re-book it at a corrected price)."""
    from api import blotter_store
    o = get(order_id)
    if not o:
        raise ValueError("order not found")
    ctx = ctx if ctx is not None else fill_context(o["symbol"])
    with _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            e = c.execute("SELECT * FROM oms_executions WHERE order_id = ? AND exec_id = ? AND kind = 'fill'",
                          (order_id, exec_id)).fetchone()
            if not e:
                raise ValueError("execution not found")
            cur = c.execute(
                "INSERT OR IGNORE INTO oms_executions (order_id, exec_id, kind, corrects_exec_id, exec_ts, received_at, "
                "quantity, price, fees, fee_source, raw) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (order_id, f"{exec_id}:bust", "bust", exec_id, _now(), _now(), -float(e["quantity"]), float(e["price"]),
                 -(float(e["fees"] or 0)), e["fee_source"], json.dumps({"reason": reason})))
            if cur.rowcount == 0:
                raise ValueError("execution already busted")
            if e["trade_id"] is None:
                raise ValueError("execution has no ledger entry to reverse")
            t = blotter_store.reverse_fill_in(c, int(e["trade_id"]), user, f"bust:{exec_id}")
            c.execute("UPDATE oms_executions SET trade_id = ?, taxes = ? WHERE id = ?",
                      (t["id"], -(float(e["taxes"] or 0)), cur.lastrowid))
            q0 = float(o["filled_qty"])
            q1 = q0 - float(e["quantity"])
            avg = ((q0 * float(o["avg_fill_price"] or 0)) - float(e["quantity"]) * float(e["price"])) / q1 if q1 > EPS else None
            c.execute("UPDATE oms_orders SET filled_qty = ?, avg_fill_price = ?, fees = fees - ?, updated_at = ? WHERE id = ?",
                      (q1, avg, float(e["fees"] or 0) + float(e["taxes"] or 0), _now(), order_id))
            _event(c, order_id, "bust", o["state"], o["state"], user, detail={"exec_id": exec_id, "reason": reason})
            if corrected_price is not None:
                _apply_execution_in(c, order_id, ExecReport(exec_id=f"{exec_id}:corr", quantity=float(e["quantity"]),
                                                            price=float(corrected_price), ts=_now(), fees=e["fees"],
                                                            taxes=e["taxes"], fee_source=e["fee_source"] or "not_reported",
                                                            raw={"corrects": exec_id, "reason": reason}), user, ctx)
            c.commit()
        except Exception:
            c.rollback()
            raise
    return get(order_id)


# ── cancel + reconcile ───────────────────────────────────────────────────────
def request_cancel(order_id: int, adapter, user: str) -> Dict[str, Any]:
    """Request cancellation. The order shows cancel_pending until the adapter confirms."""
    o = get(order_id)
    if not o:
        raise ValueError("order not found")
    if o["state"] in S.TERMINAL:
        raise ValueError(f"order is already {o['state']}")
    if o["state"] in S.UNSETTLED:
        raise ValueError("submission outcome unknown: reconcile before cancelling")
    with _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        cur = get(order_id, c)
        if cur["state"] in S.WORKING and cur["state"] != S.CANCEL_PENDING:
            c.execute("UPDATE oms_orders SET state = ?, updated_at = ? WHERE id = ?", (S.CANCEL_PENDING, _now(), order_id))
            _event(c, order_id, "cancel_requested", cur["state"], S.CANCEL_PENDING, user)
        c.commit()
    if o["protection"] == "application" and o["role"] != "entry":
        apply_report(order_id, BrokerReport("canceled", S.CANCELLED, o.get("broker_order_id"),
                                            reason="application-managed child cancelled"), user)
        return get(order_id)
    try:
        rep = adapter.cancel(get(order_id))
        if rep:
            apply_report(order_id, rep, user)
    except Refused as e:
        with _conn() as c:
            _event(c, order_id, "cancel_refused", o["state"], o["state"], user, detail={"reason": str(e)})
            c.commit()
    except AdapterError as e:
        with _conn() as c:
            _event(c, order_id, "cancel_uncertain", S.CANCEL_PENDING, S.CANCEL_PENDING, user, detail={"reason": str(e)})
            c.commit()
    return reconcile(order_id, adapter, user)


def reconcile(order_id: int, adapter, user: str = "reconciler") -> Dict[str, Any]:
    """Settle one order with its adapter: look it up (by broker id, else client order id) and apply the report."""
    o = get(order_id)
    if not o or o["state"] in S.TERMINAL:
        return o
    if o["state"] == S.SUBMITTING and _age_s(o.get("claimed_at")) < STALE_SUBMITTING_S:
        return o                                          # a live request owns it
    if o["protection"] == "application" and o["role"] != "entry":
        o = size_exit(order_id, user)
        if o["state"] in S.TERMINAL:
            return o
        snap = _snapshot(o)
        rep = _evaluate_child(o, adapter)
        return apply_report(order_id, rep, user, expect=snap) if rep else o
    try:
        rep = adapter.lookup(o)
    except AdapterError as e:
        with _conn() as c:
            c.execute("UPDATE oms_orders SET last_reconciled_at = ?, reason = ? WHERE id = ?",
                      (_now(), f"reconcile failed: {e}", order_id))
            c.commit()
        return get(order_id)
    if rep is None:
        if o["state"] in S.UNSETTLED and _age_s(o.get("submitted_at") or o.get("claimed_at")) >= NOT_FOUND_GRACE_S:
            _set_state(order_id, S.REJECTED, user, "not_found_at_broker",
                       f"no order with client id {o['client_order_id']} at the broker after "
                       f"{NOT_FOUND_GRACE_S}s: treated as never received")
        return get(order_id)
    return apply_report(order_id, rep, user)


def _evaluate_child(o: Dict[str, Any], adapter) -> Optional[BrokerReport]:
    """Application-managed exit: evaluate the child against the simulator's reference price."""
    if not isinstance(adapter, LocalSimulator):
        return None
    if o["state"] == S.CANCEL_PENDING:
        return BrokerReport("canceled", S.CANCELLED, o.get("broker_order_id"))
    return adapter.lookup(o)


AdapterFactory = Callable[[str], Any]


def reconcile_all(adapter_for: AdapterFactory, user: str = "reconciler") -> Dict[str, Any]:
    """Reconcile every unsettled or working order of the current fund (startup recovery + periodic loop)."""
    init_db()
    with _conn() as c:
        ids = [(r["id"], r["execution_mode"]) for r in c.execute(
            f"SELECT id, execution_mode FROM oms_orders WHERE state IN ({','.join('?' * 5)}) ORDER BY id",
            (S.SUBMITTING, S.UNKNOWN, S.ACK, S.PARTIAL, S.CANCEL_PENDING))]
    out = {"checked": 0, "changed": 0, "errors": []}
    for oid, mode in ids:
        before = get(oid)
        try:
            after = reconcile(oid, adapter_for(mode), user)
        except Exception as e:                                                 # noqa: BLE001 — keep going
            out["errors"].append(f"{oid}: {type(e).__name__}: {e}")
            continue
        out["checked"] += 1
        if after and (after["state"], after["filled_qty"]) != (before["state"], before["filled_qty"]):
            out["changed"] += 1
    return out


def reservations(symbol: str, book: Optional[str] = None) -> float:
    """Signed remaining quantity of working / unsettled entry orders in `symbol` (concurrent reservations)."""
    init_db()
    q = ("SELECT side, quantity, filled_qty FROM oms_orders WHERE UPPER(symbol) = ? AND role = 'entry' AND state IN "
         f"({','.join('?' * 5)})")
    a: List[Any] = [symbol.upper(), S.SUBMITTING, S.UNKNOWN, S.ACK, S.PARTIAL, S.CANCEL_PENDING]
    if book:
        q += " AND book = ?"
        a.append(book)
    with _conn() as c:
        return sum((1 if r["side"] == "BUY" else -1) * max(float(r["quantity"]) - float(r["filled_qty"]), 0.0)
                   for r in c.execute(q, a))


def summary_for_idea(idea_id: int) -> Optional[Dict[str, Any]]:
    """The latest entry attempt of an idea (for the orders list)."""
    rows = [r for r in list_orders(idea_id=idea_id) if r["role"] == "entry"]
    return rows[0] if rows else None


__all__ = ["init_db", "claim", "submit", "apply_report", "reconcile", "reconcile_all", "request_cancel", "bust",
           "get", "list_orders", "executions", "events", "reservations", "ClaimRefused", "fill_context"]


def cancel_all(user: str):
    from api import audit_store
    from api.oms import modes
    out = []
    for o in list_orders("working", limit=-1):
        if o["state"] == "cancel_pending":
            out.append({"id": o["id"], "state": o["state"], "note": "already requested"})
            continue
        try:
            r = request_cancel(o["id"], modes.adapter_for(o["execution_mode"]), user)
            out.append({"id": o["id"], "state": r["state"], "confirmed": r["state"] == "cancelled"})
        except Exception as e:                                                 # noqa: BLE001 — report per order
            out.append({"id": o["id"], "state": o["state"], "error": str(e)})
    audit_store.add_decision("cancel_all_requested", f"Cancel requested for {len(out)} working order(s)",
                                              user=user, target="oms", after_state=out)
    return {"requested": out, "confirmed": sum(1 for r in out if r.get("confirmed")),
            "note": "A cancel request is not a confirmed cancellation; positions are unchanged."}
