"""
Expert-network and channel-check calls, and the inside information they can bring — kept in the fund's own database.

  log        who held the call, with whom (the expert's role and employer, current or former), through which network,
             the companies discussed, who else attended (a compliance chaperone, if any), the pre-call reminder the
             analyst confirmed, and notes
  risk       an expert who works now at a listed company being discussed is a "high-risk" call (the classic route to
             inside information) and is flagged for compliance
  MNPI       the analyst answers "did you receive material non-public information?" — yes, no or unsure. Yes or unsure
             puts every company discussed on the fund's restricted list at once (reason: the call), and compliance is
             told. Compliance later takes them off (the restricted list's own removal, with a note) once the
             information is public or judged not material
  review     compliance reviews every call; never the analyst who held it
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

REMINDER = ("Before the call I reminded the expert that I do not want material non-public information or anything they "
            "owe a duty of confidentiality on, and that they may end the call if a question would require it.")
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
            c.execute("""CREATE TABLE IF NOT EXISTS expert_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT, analyst TEXT NOT NULL, held_on TEXT NOT NULL, network TEXT, expert_role TEXT NOT NULL,
                expert_employer TEXT, employer_status TEXT NOT NULL, symbols TEXT NOT NULL, topic TEXT NOT NULL, attendees TEXT NOT NULL,
                chaperone TEXT, reminder_given INTEGER NOT NULL, mnpi TEXT NOT NULL, notes TEXT NOT NULL, flags TEXT NOT NULL,
                restricted TEXT NOT NULL, logged_at TEXT NOT NULL, reviewed_by TEXT, reviewed_at TEXT, review_note TEXT)""")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _view(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    for k in ("symbols", "attendees", "flags", "restricted"):
        d[k] = json.loads(d[k])
    d["reminder_given"] = bool(d["reminder_given"])
    return d


def log(analyst: str, body: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """Record a call. MNPI yes/unsure restricts every company discussed at once; the flags go to compliance."""
    from api import restricted_list as rl
    today = today or date.today()
    held = date.fromisoformat(str(body.get("held_on") or "")[:10])
    if held > today:
        raise ValueError("log a call once it has happened (the date is in the future)")
    mnpi = str(body.get("mnpi") or "").lower()
    if mnpi not in ("yes", "no", "unsure"):
        raise ValueError("answer whether you received material non-public information: yes, no or unsure")
    status = str(body.get("employer_status") or "").lower()
    if status not in ("current", "former", "none"):
        raise ValueError("say whether the expert works at the employer now (current), used to (former), or neither (none)")
    if not body.get("reminder_given"):
        raise ValueError("confirm you gave the expert the pre-call reminder")
    syms = []
    for s in body.get("symbols") or []:
        syms.append(rl.clean_symbol(str(s)))
    syms = sorted(set(syms))
    topic = str(body.get("topic") or "").strip()
    if not syms and not topic:
        raise ValueError("name the companies discussed, or the topic if no company was")
    role = str(body.get("expert_role") or "").strip()
    if not role:
        raise ValueError("describe the expert's role")
    notes = str(body.get("notes") or "").strip()
    if len(notes) < 20:
        raise ValueError("write what was discussed (at least 20 characters)")
    employer = str(body.get("expert_employer") or "").strip()[:200]
    flags: List[str] = []
    if status == "current" and syms:
        flags.append(f"the expert works now at {employer or 'a company'} while {', '.join(syms)} were discussed — high risk")
    if mnpi != "no":
        flags.append(f"possible inside information ({mnpi}) — {', '.join(syms) or 'no company named'} restricted")
    if not body.get("chaperone") and status == "current":
        flags.append("no compliance chaperone on a call with a current employee")
    with _conn() as c:
        cid = c.execute("""INSERT INTO expert_calls (analyst, held_on, network, expert_role, expert_employer, employer_status, symbols,
                           topic, attendees, chaperone, reminder_given, mnpi, notes, flags, restricted, logged_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (analyst, held.isoformat(), str(body.get("network") or "")[:120], role[:200], employer, status,
                         json.dumps(syms), topic[:300], json.dumps([str(a)[:60] for a in body.get("attendees") or []][:10]),
                         str(body.get("chaperone") or "")[:60] or None, 1, mnpi, notes[:6000], json.dumps(flags), "[]",
                         _now())).lastrowid
    restricted = []
    if mnpi != "no":
        for s in syms:
            try:
                rl.add("restricted", s, f"Possible MNPI from expert call #{cid} ({held.isoformat()}, {analyst})", f"expert-call:{cid}")
                restricted.append(s)
            except ValueError:                                                   # already restricted: still covered
                restricted.append(s)
        with _conn() as c:
            c.execute("UPDATE expert_calls SET restricted = ? WHERE id = ?", (json.dumps(restricted), cid))
    out = get(cid)
    _notify_compliance(out)
    return out


def _notify_compliance(call: Dict[str, Any]) -> None:
    """A notice to every compliance member (the risk role) when a call has flags."""
    if not call["flags"]:
        return
    from api import team
    from api.core import accounts
    roles = {u["username"]: u["role"] for u in accounts.list_users()}
    for u in team.members():
        if roles.get(u) == "risk" and u != call["analyst"]:
            try:
                team.notice(u, f"expert-call:{call['id']}", f"Expert call #{call['id']} by {call['analyst']} ({call['held_on']}): "
                                                           + "; ".join(call["flags"]) + ". Governance → Expert Calls.")
            except Exception:                                                    # noqa: BLE001 — the log stands
                pass


def get(cid: int) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM expert_calls WHERE id = ?", (cid,)).fetchone()
    if not r:
        raise LookupError("call not found")
    return _view(r)


def listing(analyst: Optional[str] = None, unreviewed: bool = False) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM expert_calls WHERE 1=1", []
    if analyst:
        q += " AND analyst = ?"
        a.append(analyst)
    if unreviewed:
        q += " AND reviewed_at IS NULL"
    with _conn() as c:
        return [_view(r) for r in c.execute(q + " ORDER BY held_on DESC, id DESC", a)]


def review(cid: int, by: str, note: str) -> Dict[str, Any]:
    c0 = get(cid)
    if by == c0["analyst"]:
        raise PermissionError("you can't review your own call")
    if c0["flags"] and not (note or "").strip():
        raise ValueError("this call has flags: say what was done about them")
    with _conn() as c:
        c.execute("UPDATE expert_calls SET reviewed_by = ?, reviewed_at = ?, review_note = ? WHERE id = ?",
                  (by, _now(), (note or "").strip()[:1000], cid))
    return get(cid)
