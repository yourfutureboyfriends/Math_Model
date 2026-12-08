"""
Investor complaints register, kept in the fund's own database.

A complaint — any expression of dissatisfaction from an investor (or someone acting for one) about the fund's
service — is recorded, acknowledged promptly, answered with a final response within eight weeks, and its outcome,
redress and root cause recorded (FCA DISP 1.6 and DISP 1.9 record-keeping; SEC: complaints are an exam item).

  record     anyone on the team: when it was received, who from (and which investor in the register, if any), how,
             its category and what it is about.
  acknowledge  compliance, within ACK_BUSINESS_DAYS business days of receipt, naming who handles it.
  close      compliance, with the final response date, the outcome (upheld / partly upheld / rejected), any redress
             paid, a summary of the response and the root cause — within FINAL_DAYS of receipt.
  flags      acknowledgement overdue; final response overdue.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

CHANNELS = ("email", "letter", "phone", "meeting", "other")
CATEGORIES = {"service": "Service or communication", "statements": "Statements and reporting", "fees": "Fees and charges",
              "valuation": "Valuation or performance", "dealing": "Subscriptions and redemptions", "conduct": "Staff conduct",
              "other": "Other"}
OUTCOMES = ("upheld", "partly_upheld", "rejected")
ACK_BUSINESS_DAYS = 5
FINAL_DAYS = 56                 # eight weeks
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
                CREATE TABLE IF NOT EXISTS complaints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, received_on TEXT NOT NULL, complainant TEXT NOT NULL, investor_id INTEGER,
                    channel TEXT NOT NULL, category TEXT NOT NULL, summary TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'received',
                    recorded_by TEXT NOT NULL, recorded_at TEXT NOT NULL, acknowledged_on TEXT, handler TEXT, acknowledged_by TEXT,
                    final_response_on TEXT, outcome TEXT, redress REAL, response TEXT, root_cause TEXT, closed_by TEXT, closed_at TEXT);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _date(d: str, what: str) -> date:
    try:
        v = date.fromisoformat(str(d)[:10])
    except ValueError:
        raise ValueError(f"{what} must be a date (YYYY-MM-DD)")
    if v > date.today():
        raise ValueError(f"{what} can't be in the future")
    return v


def _text(v: Optional[str], what: str, n: int = 2000) -> str:
    v = (v or "").strip()
    if not v:
        raise ValueError(f"give the {what}")
    return v[:n]


def add_business_days(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        n -= d.weekday() < 5
    return d


def _row(r: sqlite3.Row, today: Optional[date] = None) -> Dict[str, Any]:
    d = dict(r)
    today = today or date.today()
    rec = date.fromisoformat(d["received_on"])
    d["ack_due"] = add_business_days(rec, ACK_BUSINESS_DAYS).isoformat()
    d["final_due"] = (rec + timedelta(days=FINAL_DAYS)).isoformat()
    d["category_label"] = CATEGORIES.get(d["category"], d["category"])
    d["flags"] = []
    if d["status"] == "received" and today.isoformat() > d["ack_due"]:
        d["flags"].append(f"acknowledgement overdue (due {d['ack_due']})")
    if d["status"] != "closed" and today.isoformat() > d["final_due"]:
        d["flags"].append(f"final response overdue (due {d['final_due']})")
    return d


def get(cid: int, today: Optional[date] = None) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM complaints WHERE id = ?", (cid,)).fetchone()
    if not r:
        raise LookupError("no such complaint")
    return _row(r, today)


def record(by: str, received_on: str, complainant: str, channel: str, category: str, summary: str,
           investor_id: Optional[int] = None) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise ValueError(f"channel is one of {', '.join(CHANNELS)}")
    if category not in CATEGORIES:
        raise ValueError(f"category is one of {', '.join(CATEGORIES)}")
    rec = _date(received_on, "date received")
    if investor_id is not None:
        from api import capital_accounts as ca
        if not any(i["id"] == investor_id for i in ca.investors()):
            raise ValueError("no such investor in the register")
    with _conn() as c:
        cid = c.execute("INSERT INTO complaints (received_on, complainant, investor_id, channel, category, summary, recorded_by, recorded_at) "
                        "VALUES (?,?,?,?,?,?,?,?)", (rec.isoformat(), _text(complainant, "complainant", 200), investor_id, channel, category,
                                                     _text(summary, "summary"), by, _now())).lastrowid
    return get(cid)


def acknowledge(cid: int, by: str, acknowledged_on: str, handler: str) -> Dict[str, Any]:
    k = get(cid)
    if k["status"] != "received":
        raise ValueError(f"this complaint is already {k['status']}")
    d = _date(acknowledged_on, "acknowledgement date")
    if d < date.fromisoformat(k["received_on"]):
        raise ValueError("it can't be acknowledged before it was received")
    with _conn() as c:
        c.execute("UPDATE complaints SET status = 'acknowledged', acknowledged_on = ?, handler = ?, acknowledged_by = ? WHERE id = ?",
                  (d.isoformat(), _text(handler, "handler", 100), by, cid))
    return get(cid)


def close(cid: int, by: str, final_response_on: str, outcome: str, response: str, root_cause: str, redress: Optional[float] = None) -> Dict[str, Any]:
    k = get(cid)
    if k["status"] != "acknowledged":
        raise ValueError("acknowledge the complaint first" if k["status"] == "received" else "already closed")
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome is one of {', '.join(OUTCOMES)}")
    d = _date(final_response_on, "final response date")
    if d < date.fromisoformat(k["acknowledged_on"]):
        raise ValueError("the final response can't be before the acknowledgement")
    if redress is not None and (redress != redress or redress < 0):
        raise ValueError("redress must be zero or more")
    if outcome == "rejected" and redress:
        raise ValueError("a rejected complaint pays no redress — use partly upheld")
    with _conn() as c:
        c.execute("UPDATE complaints SET status = 'closed', final_response_on = ?, outcome = ?, redress = ?, response = ?, root_cause = ?, "
                  "closed_by = ?, closed_at = ? WHERE id = ?", (d.isoformat(), outcome, redress, _text(response, "summary of the response"),
                                                                _text(root_cause, "root cause", 1000), by, _now(), cid))
    return get(cid)


def overview(today: Optional[date] = None) -> Dict[str, Any]:
    with _conn() as c:
        rows = [_row(r, today) for r in c.execute("SELECT * FROM complaints ORDER BY id DESC")]
    year = str((today or date.today()).year)
    ytd = [r for r in rows if r["received_on"][:4] == year]
    return {"complaints": rows, "channels": list(CHANNELS), "categories": CATEGORIES, "outcomes": list(OUTCOMES),
            "policy": {"ack_business_days": ACK_BUSINESS_DAYS, "final_days": FINAL_DAYS},
            "summary": {"open": sum(r["status"] != "closed" for r in rows), "awaiting_ack": sum(r["status"] == "received" for r in rows),
                        "flagged": sum(bool(r["flags"]) for r in rows), "count_ytd": len(ytd),
                        "upheld_ytd": sum(r["outcome"] in ("upheld", "partly_upheld") for r in ytd),
                        "redress_ytd": round(sum(r["redress"] or 0 for r in ytd), 2)}}
