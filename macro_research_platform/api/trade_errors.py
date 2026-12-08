"""
Trade-error log: every trading mistake, what it cost and who bears it — kept in the fund's own database.

A trade error is a mistake in placing or booking a trade that departs from what was intended (wrong side, quantity,
instrument, book, price; a duplicate or missed order; a wrong allocation). Supervisors expect a written policy, a log
and the fund made whole when the manager is at fault (SEC exam priorities; FCA SYSC / principle 6). The policy here:

  report      anyone on the team reports the error as soon as it is found: what happened, the root cause, the order
              or execution it concerns (if any), and the cost of correcting it — a loss is positive, a gain negative —
              in the fund's base currency.
  review      compliance reviews it (never the person who reported it): confirms the cost, decides who bears it —
              the manager (it reimburses the fund), the broker (it pays), or the fund (only where the fund's terms
              allow, e.g. an error by the fund's own administrator) — and records the reason.
  reimburse   when the manager or broker bears a loss, the payment to the fund is recorded (amount, date, reference)
              before the error can close; it must cover the confirmed loss.
  close       compliance closes the error.
  gains       a gain from an error stays with the fund, and one error's gain is never netted against another's loss.
  timeliness  reported more than REPORT_DAYS business days after the trade date → "late"; open more than OPEN_DAYS
              calendar days → "overdue" on the compliance summary.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

KINDS = {"wrong_side": "Wrong side (buy/sell)", "wrong_quantity": "Wrong quantity", "wrong_instrument": "Wrong instrument",
         "wrong_book": "Wrong book or account", "wrong_price": "Wrong price or order type", "duplicate": "Duplicate order",
         "missed": "Order not placed", "allocation": "Wrong allocation", "other": "Other"}
CAUSES = {"human": "Human (keying, judgement)", "system": "System or model", "broker": "Broker", "data": "Data or price feed",
          "other": "Other"}
BEARERS = {"manager": "Manager (reimburses the fund)", "broker": "Broker (pays the fund)", "fund": "Fund (terms allow)"}
STATES = ("reported", "reviewed", "closed")
REPORT_DAYS = 1          # business days after the trade date to report
OPEN_DAYS = 30           # calendar days an error may stay open before it is overdue
_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api import funds
    path = funds.db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS trade_errors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, trade_date TEXT NOT NULL, symbol TEXT, order_id INTEGER,
                    kind TEXT NOT NULL, cause TEXT NOT NULL, description TEXT NOT NULL, correction TEXT,
                    cost REAL NOT NULL, status TEXT NOT NULL DEFAULT 'reported',
                    reported_by TEXT NOT NULL, reported_at TEXT NOT NULL,
                    confirmed_cost REAL, bearer TEXT, review_note TEXT, reviewed_by TEXT, reviewed_at TEXT,
                    reimbursed REAL, reimbursed_on TEXT, reimbursement_ref TEXT, reimbursement_by TEXT,
                    closed_by TEXT, closed_at TEXT);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _date_ok(d: str, what: str) -> str:
    try:
        v = date.fromisoformat(str(d)[:10])
    except ValueError:
        raise ValueError(f"{what} must be a date (YYYY-MM-DD)")
    if v > date.today():
        raise ValueError(f"{what} can't be in the future")
    return v.isoformat()


def business_days_between(a: date, b: date) -> int:
    """Weekdays after `a` up to and including `b` (0 when b ≤ a)."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def _row(r: sqlite3.Row, today: Optional[date] = None) -> Dict[str, Any]:
    e = dict(r)
    today = today or date.today()
    reported = date.fromisoformat(e["reported_at"][:10])
    e["late"] = business_days_between(date.fromisoformat(e["trade_date"]), reported) > REPORT_DAYS
    e["open_days"] = (today - reported).days if e["status"] != "closed" else None
    e["overdue"] = e["status"] != "closed" and e["open_days"] > OPEN_DAYS
    loss = e["confirmed_cost"] if e["confirmed_cost"] is not None else e["cost"]
    e["owed_to_fund"] = (max(0.0, loss) if e["bearer"] in ("manager", "broker") else 0.0) if e["bearer"] else None
    e["outstanding"] = (max(0.0, (e["owed_to_fund"] or 0.0) - (e["reimbursed"] or 0.0)) if e["owed_to_fund"] is not None else None)
    e["kind_label"], e["cause_label"] = KINDS.get(e["kind"], e["kind"]), CAUSES.get(e["cause"], e["cause"])
    e["bearer_label"] = BEARERS.get(e["bearer"]) if e["bearer"] else None
    return e


def get(eid: int) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM trade_errors WHERE id = ?", (eid,)).fetchone()
    if not r:
        raise ValueError("no such trade error")
    return _row(r)


def report(by: str, trade_date: str, kind: str, cause: str, description: str, cost: float,
           symbol: Optional[str] = None, order_id: Optional[int] = None, correction: str = "") -> Dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if cause not in CAUSES:
        raise ValueError(f"cause must be one of {', '.join(CAUSES)}")
    if not (description or "").strip():
        raise ValueError("describe what happened")
    if cost is None or not isinstance(cost, (int, float)) or cost != cost or abs(cost) > 1e12:
        raise ValueError("cost must be a number (a loss positive, a gain negative)")
    td = _date_ok(trade_date, "trade date")
    if order_id is not None:
        from api.oms import service as oms
        o = oms.get(int(order_id))
        if not o:
            raise ValueError(f"order #{order_id} doesn't exist")
        symbol = symbol or o.get("symbol")
    with _conn() as c:
        cur = c.execute("INSERT INTO trade_errors (trade_date, symbol, order_id, kind, cause, description, correction, cost, "
                        "reported_by, reported_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (td, (symbol or "").strip().upper() or None, order_id, kind, cause, description.strip(),
                         (correction or "").strip() or None, float(cost), by, _now()))
        eid = cur.lastrowid
    return get(eid)


def review(eid: int, by: str, bearer: str, note: str, confirmed_cost: Optional[float] = None) -> Dict[str, Any]:
    """Compliance confirms the cost and decides who bears it. Not the person who reported the error."""
    e = get(eid)
    if e["status"] != "reported":
        raise ValueError(f"this error is already {e['status']}")
    if by == e["reported_by"]:
        raise PermissionError("the person who reported an error can't review it")
    if bearer not in BEARERS:
        raise ValueError(f"bearer must be one of {', '.join(BEARERS)}")
    if not (note or "").strip():
        raise ValueError("give the reason for the decision")
    cost = e["cost"] if confirmed_cost is None else float(confirmed_cost)
    if bearer == "fund" and cost > 0 and e["cause"] in ("human", "system"):
        raise ValueError("a loss from the manager's own mistake (human or system) can't be left with the fund")
    with _conn() as c:
        c.execute("UPDATE trade_errors SET status = 'reviewed', confirmed_cost = ?, bearer = ?, review_note = ?, reviewed_by = ?, "
                  "reviewed_at = ? WHERE id = ?", (cost, bearer, note.strip(), by, _now(), eid))
    return get(eid)


def reimburse(eid: int, by: str, amount: float, paid_on: str, reference: str) -> Dict[str, Any]:
    e = get(eid)
    if e["status"] != "reviewed":
        raise ValueError("record a reimbursement after the review" if e["status"] == "reported" else "this error is closed")
    if not e["owed_to_fund"]:
        raise ValueError("nothing is owed to the fund for this error")
    if amount is None or amount <= 0:
        raise ValueError("the amount must be positive")
    if not (reference or "").strip():
        raise ValueError("give the payment reference")
    total = (e["reimbursed"] or 0.0) + float(amount)
    with _conn() as c:
        c.execute("UPDATE trade_errors SET reimbursed = ?, reimbursed_on = ?, reimbursement_ref = ?, reimbursement_by = ? WHERE id = ?",
                  (round(total, 2), _date_ok(paid_on, "payment date"), reference.strip(), by, eid))
    return get(eid)


def close(eid: int, by: str) -> Dict[str, Any]:
    e = get(eid)
    if e["status"] != "reviewed":
        raise ValueError("an error is closed after compliance reviews it" if e["status"] == "reported" else "already closed")
    if e["outstanding"] and e["outstanding"] > 0.005:
        raise ValueError(f"{e['outstanding']:,.2f} is still owed to the fund: record the reimbursement first")
    with _conn() as c:
        c.execute("UPDATE trade_errors SET status = 'closed', closed_by = ?, closed_at = ? WHERE id = ?", (by, _now(), eid))
    return get(eid)


def overview(today: Optional[date] = None) -> Dict[str, Any]:
    with _conn() as c:
        rows = [_row(r, today) for r in c.execute("SELECT * FROM trade_errors ORDER BY id DESC")]
    year = str((today or date.today()).year)
    ytd = [e for e in rows if e["trade_date"].startswith(year)]
    cost = lambda e: e["confirmed_cost"] if e["confirmed_cost"] is not None else e["cost"]
    return {"errors": rows, "kinds": KINDS, "causes": CAUSES, "bearers": BEARERS,
            "policy": {"report_days": REPORT_DAYS, "open_days": OPEN_DAYS},
            "summary": {"open": sum(e["status"] != "closed" for e in rows), "awaiting_review": sum(e["status"] == "reported" for e in rows),
                        "overdue": sum(e["overdue"] for e in rows), "late_reports": sum(e["late"] for e in ytd),
                        "count_ytd": len(ytd),
                        # gains stay with the fund and are never netted against losses
                        "losses_ytd": round(sum(max(0.0, cost(e)) for e in ytd), 2),
                        "gains_ytd": round(sum(-min(0.0, cost(e)) for e in ytd), 2),
                        "owed_to_fund": round(sum(e["outstanding"] or 0.0 for e in rows), 2),
                        "by_cause": {k: sum(e["cause"] == k for e in ytd) for k in CAUSES}}}
