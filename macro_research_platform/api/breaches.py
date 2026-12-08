"""
Compliance breaches register, kept in the fund's own database.

Every breach — of a regulatory rule, the fund's documents (offering terms, investment restrictions), an investment
limit or an internal policy — is recorded, assessed for whether the regulator must be told, put right and closed
(FCA SUP 15.3: notify significant breaches promptly; SYSC 6.1: compliance monitoring; SEC: the compliance program
rule's annual review relies on this record).

  record       anyone: the kind, when it happened and was found, what happened, its impact (and cost to the fund, if
               any) and its cause; optionally the hard-limit event it comes from (api/limit_monitor.py), each event
               recorded at most once. Hard-limit breaches not yet recorded are offered as suggestions.
  assess       compliance — never the person who recorded it: severity (minor / material / significant), whether it is
               reportable to the regulator and why, the remediation and its due date. It can be re-assessed while open;
               once the regulator is notified it stays reportable.
  notify       a reportable breach needs the date and reference of the notification before it can close.
  close        compliance, once remediation is done (what was done).
  flags        not assessed within ASSESS_DAYS business days; remediation past its due date; reportable and not yet
               notified.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

KINDS = {"regulatory": "Regulatory rule", "fund_documents": "Fund documents or investment restrictions",
         "investment_limit": "Investment or risk limit", "internal_policy": "Internal policy or procedure",
         "data_protection": "Data protection", "other": "Other"}
SEVERITIES = ("minor", "material", "significant")
ASSESS_DAYS = 5
SUGGEST_DAYS = 180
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
                CREATE TABLE IF NOT EXISTS breaches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
                    occurred_on TEXT NOT NULL, discovered_on TEXT NOT NULL, impact TEXT, cost REAL, cause TEXT,
                    limit_event_id INTEGER UNIQUE, status TEXT NOT NULL DEFAULT 'recorded',
                    recorded_by TEXT NOT NULL, recorded_at TEXT NOT NULL,
                    severity TEXT, reportable INTEGER, reportable_basis TEXT, remediation TEXT, remediation_due TEXT,
                    assessed_by TEXT, assessed_at TEXT, notified_on TEXT, notification_ref TEXT,
                    closed_by TEXT, closed_at TEXT, closing_note TEXT);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _date(d: str, what: str, future_ok: bool = False) -> date:
    try:
        v = date.fromisoformat(str(d)[:10])
    except ValueError:
        raise ValueError(f"{what} must be a date (YYYY-MM-DD)")
    if not future_ok and v > date.today():
        raise ValueError(f"{what} can't be in the future")
    return v


def _text(v: Optional[str], what: str, n: int = 2000) -> str:
    v = (v or "").strip()
    if not v:
        raise ValueError(f"give the {what}")
    return v[:n]


def business_days(a: date, b: date) -> int:
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        n += d.weekday() < 5
    return n


def _row(r: sqlite3.Row, today: Optional[date] = None) -> Dict[str, Any]:
    d = dict(r)
    today = today or date.today()
    d["kind_label"] = KINDS.get(d["kind"], d["kind"])
    d["reportable"] = None if d["reportable"] is None else bool(d["reportable"])
    d["flags"] = []
    if d["status"] == "recorded" and business_days(date.fromisoformat(d["recorded_at"][:10]), today) > ASSESS_DAYS:
        d["flags"].append(f"not assessed within {ASSESS_DAYS} business days")
    if d["status"] == "assessed" and d["remediation_due"] and date.fromisoformat(d["remediation_due"]) < today:
        d["flags"].append(f"remediation overdue (due {d['remediation_due']})")
    if d["status"] == "assessed" and d["reportable"] and not d["notified_on"]:
        d["flags"].append("reportable: notify the regulator")
    return d


def get(bid: int, today: Optional[date] = None) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM breaches WHERE id = ?", (bid,)).fetchone()
    if not r:
        raise LookupError("no such breach")
    return _row(r, today)


def record(by: str, kind: str, title: str, description: str, occurred_on: str, discovered_on: str,
           impact: str = "", cost: Optional[float] = None, cause: str = "", limit_event_id: Optional[int] = None) -> Dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    occ, disc = _date(occurred_on, "date it happened"), _date(discovered_on, "date it was found")
    if disc < occ:
        raise ValueError("it can't have been found before it happened")
    if cost is not None and (cost != cost or cost < 0):
        raise ValueError("cost to the fund must be zero or more")
    if limit_event_id is not None:
        from api import limit_monitor
        ev = next((e for e in limit_monitor.history(5000) if e["id"] == limit_event_id), None)
        if not ev or ev["to_status"] != "BREACH":
            raise ValueError(f"limit event #{limit_event_id} isn't a hard-limit breach")
    with _conn() as c:
        if limit_event_id is not None and c.execute("SELECT 1 FROM breaches WHERE limit_event_id = ?", (limit_event_id,)).fetchone():
            raise ValueError(f"limit event #{limit_event_id} is already recorded")
        bid = c.execute("INSERT INTO breaches (kind, title, description, occurred_on, discovered_on, impact, cost, cause, limit_event_id, "
                        "recorded_by, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (kind, _text(title, "title", 200), _text(description, "description"), occ.isoformat(), disc.isoformat(),
                         (impact or "").strip()[:1000] or None, cost, (cause or "").strip()[:1000] or None, limit_event_id, by, _now())).lastrowid
    return get(bid)


def assess(bid: int, by: str, severity: str, reportable: bool, basis: str, remediation: str, remediation_due: str) -> Dict[str, Any]:
    b = get(bid)
    if b["status"] == "closed":
        raise ValueError("this breach is closed")
    if by == b["recorded_by"]:
        raise PermissionError("the person who recorded a breach can't assess it")
    if severity not in SEVERITIES:
        raise ValueError(f"severity is one of {', '.join(SEVERITIES)}")
    if b["notified_on"] and not reportable:
        raise ValueError("the regulator has been notified: the breach stays reportable")
    due = _date(remediation_due, "remediation due date", future_ok=True)
    with _conn() as c:
        c.execute("UPDATE breaches SET status = 'assessed', severity = ?, reportable = ?, reportable_basis = ?, remediation = ?, "
                  "remediation_due = ?, assessed_by = ?, assessed_at = ? WHERE id = ?",
                  (severity, int(bool(reportable)), _text(basis, "reason it is (or isn't) reportable"), _text(remediation, "remediation"),
                   due.isoformat(), by, _now(), bid))
    return get(bid)


def notify(bid: int, by: str, notified_on: str, reference: str) -> Dict[str, Any]:
    b = get(bid)
    if b["status"] != "assessed" or not b["reportable"]:
        raise ValueError("only an assessed, reportable breach is notified")
    d = _date(notified_on, "notification date")
    if d < date.fromisoformat(b["discovered_on"]):
        raise ValueError("the notification can't be before the breach was found")
    with _conn() as c:
        c.execute("UPDATE breaches SET notified_on = ?, notification_ref = ? WHERE id = ?", (d.isoformat(), _text(reference, "reference", 200), bid))
    return get(bid)


def close(bid: int, by: str, note: str) -> Dict[str, Any]:
    b = get(bid)
    if b["status"] != "assessed":
        raise ValueError("a breach is closed after compliance assesses it" if b["status"] == "recorded" else "already closed")
    if by == b["recorded_by"]:
        raise PermissionError("the person who recorded a breach can't close it")
    if b["reportable"] and not b["notified_on"]:
        raise ValueError("reportable: record the notification to the regulator first")
    with _conn() as c:
        c.execute("UPDATE breaches SET status = 'closed', closed_by = ?, closed_at = ?, closing_note = ? WHERE id = ?",
                  (by, _now(), _text(note, "what was done to put it right"), bid))
    return get(bid)


def suggestions(today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Hard-limit breaches in the last SUGGEST_DAYS not yet recorded in the register."""
    from api import limit_monitor
    since = ((today or date.today()) - timedelta(days=SUGGEST_DAYS)).isoformat()
    with _conn() as c:
        done = {r[0] for r in c.execute("SELECT limit_event_id FROM breaches WHERE limit_event_id IS NOT NULL")}
    try:
        evs = limit_monitor.history(2000)
    except Exception:                                                          # noqa: BLE001 — no limit history yet
        return []
    return [{"id": e["id"], "label": e.get("label") or e["metric"], "at": e["at"], "value": e.get("value"), "hard": e.get("hard"),
             "unit": e.get("unit")} for e in evs if e["to_status"] == "BREACH" and e["id"] not in done and str(e["at"])[:10] >= since]


def overview(today: Optional[date] = None) -> Dict[str, Any]:
    with _conn() as c:
        rows = [_row(r, today) for r in c.execute("SELECT * FROM breaches ORDER BY id DESC")]
    year = str((today or date.today()).year)
    return {"breaches": rows, "kinds": KINDS, "severities": list(SEVERITIES), "suggestions": suggestions(today),
            "summary": {"open": sum(b["status"] != "closed" for b in rows), "awaiting_assessment": sum(b["status"] == "recorded" for b in rows),
                        "flagged": sum(bool(b["flags"]) for b in rows), "reportable_ytd": sum(bool(b["reportable"]) and b["occurred_on"][:4] == year for b in rows),
                        "count_ytd": sum(b["occurred_on"][:4] == year for b in rows)}}
