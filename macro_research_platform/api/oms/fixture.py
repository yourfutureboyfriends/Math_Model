"""
TEST FIXTURE BROKER — a controllable stand-in broker for acceptance runs on scratch databases.

Exists only when the server is started with OMS_FIXTURE_BROKER=1. It is its own execution mode (`fixture_broker`,
labelled "TEST FIXTURE BROKER"), never broker paper and never live. Its book lives in the fund database
(`oms_fixture_orders`, `oms_fixture_control`) so it survives a server restart — which is what restart-recovery
acceptance needs. Nothing it does leaves the process.

Controls (fixture endpoints in api/routers/oms.py): fill a quantity at a price, set a raw status (e.g. confirm a cancel,
expire), and lose the NEXT submission's response after recording the order (to produce `submission_unknown`).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from api.oms import states as S
from api.oms.adapters import BrokerReport, ExecReport, Refused, Uncertain


def enabled() -> bool:
    """On only with OMS_FIXTURE_BROKER=1 AND an explicit absolute sqlite DATABASE_URL (a scratch database): the flag alone
    — e.g. left in a .env — can't put a fixture broker beside the fund's real book."""
    if os.getenv("OMS_FIXTURE_BROKER") != "1":
        return False
    url = os.getenv("DATABASE_URL") or ""
    return url.startswith("sqlite:////") and not url.rstrip("/").endswith("/macro_terminal.db")


def _conn():
    from api.portfolio_store import _conn as c
    conn = c()
    conn.execute("CREATE TABLE IF NOT EXISTS oms_fixture_orders (coid TEXT PRIMARY KEY, broker_id TEXT, symbol TEXT, side TEXT, "
                 "quantity REAL, status TEXT, execs TEXT, created_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS oms_fixture_control (key TEXT PRIMARY KEY, value TEXT)")
    return conn


def control(key: str, value: Optional[str] = None) -> Optional[str]:
    with _conn() as c:
        if value is not None:
            c.execute("INSERT INTO oms_fixture_control (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                      (key, value))
            c.commit()
            return value
        r = c.execute("SELECT value FROM oms_fixture_control WHERE key = ?", (key,)).fetchone()
        return r["value"] if r else None


def orders() -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM oms_fixture_orders ORDER BY created_at DESC")]
    for r in rows:
        r["execs"] = json.loads(r["execs"] or "[]")
        r["filled"] = sum(e["quantity"] for e in r["execs"])
    return rows


def fill(coid: str, quantity: float, price: float) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM oms_fixture_orders WHERE coid = ?", (coid,)).fetchone()
        if not r:
            raise KeyError("fixture order not found")
        ex = json.loads(r["execs"] or "[]")
        ex.append({"exec_id": f"{r['broker_id']}-X{len(ex) + 1}", "quantity": float(quantity), "price": float(price),
                   "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        done = sum(e["quantity"] for e in ex)
        st = r["status"]
        if st not in ("pending_cancel", "canceled", "expired"):
            st = "filled" if done >= float(r["quantity"]) - 1e-9 else "partially_filled"
        c.execute("UPDATE oms_fixture_orders SET execs = ?, status = ? WHERE coid = ?", (json.dumps(ex), st, coid))
        c.commit()
    return next(o for o in orders() if o["coid"] == coid)


def set_status(coid: str, status: str) -> Dict[str, Any]:
    with _conn() as c:
        if not c.execute("UPDATE oms_fixture_orders SET status = ? WHERE coid = ?", (status, coid)).rowcount:
            raise KeyError("fixture order not found")
        c.commit()
    return next(o for o in orders() if o["coid"] == coid)


class FixtureBroker:
    name, mode, paper = "fixture_broker", "fixture_broker", True

    def capabilities(self) -> Dict[str, Any]:
        return {"adapter": self.name, "mode": self.mode, "order_types": ["market", "limit", "stop", "stop_limit"],
                "time_in_force": ["day", "gtc"], "sessions": ["regular"], "bracket": None,
                "bracket_reason": "the test fixture broker holds no protective orders",
                "cancel": True, "lookup_by_client_id": True, "partial_fills": True, "fees": "broker-reported (fixed 1.00 per fill)",
                "notes": ["TEST FIXTURE: fills, statuses and lost responses are driven by hand from the fixture controls."]}

    def verify(self) -> Dict[str, Any]:
        return {"ok": True, "account": "FIXTURE-1", "environment": "test fixture (in-process)", "paper": True}

    def asset_rules(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        from api.oms.instruments import simulation_rules
        return {**simulation_rules(rec), "source": "test fixture (simulation rule)"}

    def submit(self, order: Dict[str, Any]) -> BrokerReport:
        if control("refuse_next") == "1":
            control("refuse_next", "0")
            raise Refused("fixture: refused by request")
        with _conn() as c:
            n = c.execute("SELECT COUNT(*) AS n FROM oms_fixture_orders").fetchone()["n"] + 1
            c.execute("INSERT OR IGNORE INTO oms_fixture_orders (coid, broker_id, symbol, side, quantity, status, execs, created_at) "
                      "VALUES (?,?,?,?,?,?,?,?)", (order["client_order_id"], f"FX{n}", order["symbol"], order["side"],
                                                   float(order["quantity"]), "new", "[]",
                                                   datetime.now(timezone.utc).isoformat(timespec="seconds")))
            c.commit()
        if control("lose_next_response") == "1":
            control("lose_next_response", "0")
            raise Uncertain("fixture: response lost after the order was recorded")
        return self._report(order["client_order_id"])

    def lookup(self, order: Dict[str, Any]) -> Optional[BrokerReport]:
        return self._report(order["client_order_id"])

    def cancel(self, order: Dict[str, Any]) -> Optional[BrokerReport]:
        o = next((x for x in orders() if x["coid"] == order["client_order_id"]), None)
        if not o:
            raise Refused("fixture: unknown order")
        if o["status"] in ("filled", "canceled", "expired"):
            raise Refused("fixture: order is no longer cancelable")
        set_status(order["client_order_id"], "pending_cancel")          # confirmed only by a later control action
        return self._report(order["client_order_id"])

    def _report(self, coid: str) -> Optional[BrokerReport]:
        o = next((x for x in orders() if x["coid"] == coid), None)
        if not o:
            return None
        ex = [ExecReport(e["exec_id"], e["quantity"], e["price"], e["ts"], fees=1.0, fee_source="broker") for e in o["execs"]]
        return BrokerReport(o["status"], S.from_alpaca(o["status"]), o["broker_id"], executions=ex,
                            raw={"fixture": True, "status": o["status"], "filled": o["filled"]})
