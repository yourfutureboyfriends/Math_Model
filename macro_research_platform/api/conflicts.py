"""
Conflicts-of-interest register and gifts & hospitality log, kept in the fund's own database.

A firm must identify, record and manage conflicts between itself, its staff and its clients (FCA SYSC 10.1, the
conflicts record of SYSC 10.1.6; SEC advisers: Form ADV Part 2 disclosure and the duty of loyalty). Gifts and
hospitality are the commonest source of inducements and must be recorded and, above a level, approved (COBS 2.3A).

  conflicts  anyone raises one (category, parties, description). Compliance assesses it — how it is managed (the
             controls), its owner and the next review (within REVIEW_MONTHS) — and reviews it again by then; a review
             not done in time is overdue. Compliance closes a conflict that no longer exists. Never on a conflict they
             raised themselves.
  gifts      anyone logs a gift or hospitality given or received, with its value in the fund's base currency. At or
             under APPROVAL_LEVEL it is recorded; above it — or when it takes one counterparty over ANNUAL_LIMIT in the
             year — compliance approves or declines it (never their own).
  visibility staff see what they raised or logged; compliance sees everything.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

CATEGORIES = {"personal_trading": "Personal trading", "outside_interests": "Outside business or directorships",
              "allocation": "Order or trade allocation", "fees_terms": "Fees, side letters or preferential terms",
              "related_party": "Related parties or own investments", "gifts": "Gifts, hospitality or inducements",
              "information": "Confidential or inside information", "other": "Other"}
REVIEW_MONTHS = 12
APPROVAL_LEVEL = 100.0          # a gift or hospitality above this (base currency) needs compliance approval
ANNUAL_LIMIT = 250.0            # … as does anything that takes one counterparty above this in a calendar year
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
                CREATE TABLE IF NOT EXISTS conflicts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT NOT NULL, parties TEXT NOT NULL,
                    description TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', controls TEXT, owner TEXT,
                    next_review TEXT, raised_by TEXT NOT NULL, raised_at TEXT NOT NULL, reviewed_by TEXT, reviewed_at TEXT,
                    review_note TEXT, closed_by TEXT, closed_at TEXT, closed_note TEXT);
                CREATE TABLE IF NOT EXISTS gifts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, on_date TEXT NOT NULL, direction TEXT NOT NULL, kind TEXT NOT NULL,
                    counterparty TEXT NOT NULL, description TEXT NOT NULL, value REAL NOT NULL, status TEXT NOT NULL,
                    reason TEXT, recorded_by TEXT NOT NULL, recorded_at TEXT NOT NULL, decided_by TEXT, decided_at TEXT,
                    decision_note TEXT);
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


def _text(v: str, what: str, n: int = 2000) -> str:
    v = (v or "").strip()
    if not v:
        raise ValueError(f"give the {what}")
    return v[:n]


# ── conflicts ───────────────────────────────────────────────────────────────
def _conflict(r: sqlite3.Row, today: Optional[date] = None) -> Dict[str, Any]:
    d = dict(r)
    d["category_label"] = CATEGORIES.get(d["category"], d["category"])
    d["overdue"] = bool(d["status"] == "managed" and d["next_review"] and date.fromisoformat(d["next_review"]) < (today or date.today()))
    return d


def get_conflict(cid: int) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM conflicts WHERE id = ?", (cid,)).fetchone()
    if not r:
        raise LookupError("no such conflict")
    return _conflict(r)


def raise_conflict(by: str, title: str, category: str, parties: str, description: str) -> Dict[str, Any]:
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
    with _conn() as c:
        cid = c.execute("INSERT INTO conflicts (title, category, parties, description, raised_by, raised_at) VALUES (?,?,?,?,?,?)",
                        (_text(title, "title", 200), category, _text(parties, "parties involved", 500),
                         _text(description, "description"), by, _now())).lastrowid
    return get_conflict(cid)


def _next_review(next_review: str, today: Optional[date] = None) -> str:
    today = today or date.today()
    d = _date(next_review, "next review", future_ok=True)
    if d <= today:
        raise ValueError("the next review must be in the future")
    if d > today + timedelta(days=REVIEW_MONTHS * 31):
        raise ValueError(f"review every conflict at least every {REVIEW_MONTHS} months")
    return d.isoformat()


def assess(cid: int, by: str, controls: str, owner: str, next_review: str, note: str = "", today: Optional[date] = None) -> Dict[str, Any]:
    """Compliance records how a conflict is managed (first assessment or a periodic review)."""
    k = get_conflict(cid)
    if k["status"] == "closed":
        raise ValueError("this conflict is closed")
    if by == k["raised_by"]:
        raise PermissionError("the person who raised a conflict can't assess it")
    with _conn() as c:
        c.execute("UPDATE conflicts SET status = 'managed', controls = ?, owner = ?, next_review = ?, reviewed_by = ?, reviewed_at = ?, "
                  "review_note = ? WHERE id = ?", (_text(controls, "controls"), _text(owner, "owner", 100), _next_review(next_review, today),
                                                  by, _now(), (note or "").strip()[:1000] or None, cid))
    return get_conflict(cid)


def close_conflict(cid: int, by: str, note: str) -> Dict[str, Any]:
    k = get_conflict(cid)
    if k["status"] == "closed":
        raise ValueError("already closed")
    if by == k["raised_by"]:
        raise PermissionError("the person who raised a conflict can't close it")
    with _conn() as c:
        c.execute("UPDATE conflicts SET status = 'closed', closed_by = ?, closed_at = ?, closed_note = ? WHERE id = ?",
                  (by, _now(), _text(note, "reason it no longer exists"), cid))
    return get_conflict(cid)


def conflicts(username: Optional[str] = None, today: Optional[date] = None) -> List[Dict[str, Any]]:
    with _conn() as c:
        q, a = "SELECT * FROM conflicts", ()
        if username:
            q, a = q + " WHERE raised_by = ?", (username,)
        return [_conflict(r, today) for r in c.execute(q + " ORDER BY id DESC", a)]


# ── gifts and hospitality ──────────────────────────────────────────────────
def _year_total(c, counterparty: str, year: int, exclude: Optional[int] = None) -> float:
    r = c.execute("SELECT COALESCE(SUM(value), 0) FROM gifts WHERE lower(counterparty) = lower(?) AND substr(on_date, 1, 4) = ? "
                  "AND status != 'declined' AND id != ?", (counterparty, str(year), exclude or -1)).fetchone()
    return float(r[0])


def log_gift(by: str, on_date: str, direction: str, kind: str, counterparty: str, description: str, value: float) -> Dict[str, Any]:
    if direction not in ("received", "given"):
        raise ValueError("direction is received or given")
    if kind not in ("gift", "hospitality"):
        raise ValueError("kind is gift or hospitality")
    if value is None or value < 0 or value != value:
        raise ValueError("value must be zero or more (base currency)")
    d = _date(on_date, "date", future_ok=True)            # a planned gift or invitation is logged ahead
    who = _text(counterparty, "counterparty", 200)
    with _conn() as c:
        total = _year_total(c, who, d.year) + float(value)
        reasons = []
        if value > APPROVAL_LEVEL:
            reasons.append(f"value {value:,.2f} above {APPROVAL_LEVEL:,.0f}")
        if total > ANNUAL_LIMIT:
            reasons.append(f"{d.year} total with {who} {total:,.2f} above {ANNUAL_LIMIT:,.0f}")
        gid = c.execute("INSERT INTO gifts (on_date, direction, kind, counterparty, description, value, status, reason, recorded_by, recorded_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)", (d.isoformat(), direction, kind, who, _text(description, "description", 500),
                                                         round(float(value), 2), "pending" if reasons else "recorded",
                                                         "; ".join(reasons) or None, by, _now())).lastrowid
        return dict(c.execute("SELECT * FROM gifts WHERE id = ?", (gid,)).fetchone())


def decide_gift(gid: int, by: str, approve: bool, note: str = "") -> Dict[str, Any]:
    with _conn() as c:
        g = c.execute("SELECT * FROM gifts WHERE id = ?", (gid,)).fetchone()
        if not g:
            raise LookupError("no such entry")
        if g["status"] != "pending":
            raise ValueError(f"this entry is {g['status']}: nothing to decide")
        if by == g["recorded_by"]:
            raise PermissionError("the person who logged it can't approve it")
        if not approve and not (note or "").strip():
            raise ValueError("say why it is declined (to return or refuse it)")
        c.execute("UPDATE gifts SET status = ?, decided_by = ?, decided_at = ?, decision_note = ? WHERE id = ?",
                  ("approved" if approve else "declined", by, _now(), (note or "").strip()[:1000] or None, gid))
        return dict(c.execute("SELECT * FROM gifts WHERE id = ?", (gid,)).fetchone())


def gifts(username: Optional[str] = None) -> List[Dict[str, Any]]:
    with _conn() as c:
        q, a = "SELECT * FROM gifts", ()
        if username:
            q, a = q + " WHERE recorded_by = ?", (username,)
        return [dict(r) for r in c.execute(q + " ORDER BY on_date DESC, id DESC", a)]


def overview(username: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """The registers (all of them for compliance — username None — else the person's own) and what needs attention."""
    ks, gs = conflicts(username, today), gifts(username)
    return {"conflicts": ks, "gifts": gs, "categories": CATEGORIES,
            "policy": {"review_months": REVIEW_MONTHS, "approval_level": APPROVAL_LEVEL, "annual_limit": ANNUAL_LIMIT},
            "summary": {"open": sum(k["status"] == "open" for k in ks), "managed": sum(k["status"] == "managed" for k in ks),
                        "overdue": sum(k["overdue"] for k in ks), "gifts_pending": sum(g["status"] == "pending" for g in gs)}}
