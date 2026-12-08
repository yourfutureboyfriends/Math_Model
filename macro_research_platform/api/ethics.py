"""
Code-of-ethics reporting (the access-person reports an adviser's code of ethics requires), kept in the fund's own
database (funds.db_path()).

  initial_holdings        every security account and holding, once, on joining (due 10 days after the first time
                          the person is asked — the platform doesn't know a start date)
  annual_holdings         the same, as of 31 December, due 14 February
  quarterly_transactions  every personal trade in the quarter — or a statement that there were none — due 30 days
                          after the quarter ends. Prefilled with the trades the person reported under pre-clearance
                          (api/personal_trading.py); a trade listed without a pre-clearance is flagged for compliance
  annual_attestation      that the person has read, understood and complied with the code, due 31 January

Each report is filed by its owner and reviewed by compliance (the risk role) — never by the person who filed it.
`obligations` works out what each person owes and what is overdue; the daily job reminds them (api/team.notice) a week
before and once overdue.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

KINDS = ("initial_holdings", "annual_holdings", "quarterly_transactions", "annual_attestation")
LABEL = {"initial_holdings": "Initial holdings report", "annual_holdings": "Annual holdings report",
         "quarterly_transactions": "Quarterly transactions report", "annual_attestation": "Annual code-of-ethics attestation"}
ATTESTATION = ("I have read and understood the fund's code of ethics, I have complied with it during the year, and I "
               "have reported every personal securities account, holding and transaction it requires.")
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
            CREATE TABLE IF NOT EXISTS ethics_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, kind TEXT NOT NULL, period TEXT NOT NULL,
                filed_at TEXT NOT NULL, body TEXT NOT NULL, flags TEXT NOT NULL, reviewed_by TEXT, reviewed_at TEXT,
                review_note TEXT, UNIQUE (username, kind, period));
            CREATE TABLE IF NOT EXISTS ethics_first_seen (username TEXT PRIMARY KEY, first_seen TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ethics_reminders (
                username TEXT NOT NULL, kind TEXT NOT NULL, period TEXT NOT NULL, stage TEXT NOT NULL, sent_at TEXT NOT NULL,
                PRIMARY KEY (username, kind, period, stage));
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


# ── periods and due dates (pure) ──────────────────────────────────────────
def last_quarter(today: date) -> tuple:
    """(period label "2026-Q3", due date) of the most recent ended quarter."""
    q = (today.month - 1) // 3                         # quarters fully ended this year
    y = today.year if q else today.year - 1
    q = q or 4
    end = date(y + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1)
    return f"{y}-Q{q}", end + timedelta(days=30), end


def owed(today: date, first_seen: date) -> List[Dict[str, Any]]:
    """What one person owes as of `today`: each obligation with its period and due date."""
    out = [{"kind": "initial_holdings", "period": "initial", "due": (first_seen + timedelta(days=10)).isoformat()}]
    qp, qdue, qend = last_quarter(today)
    if qend >= first_seen:                             # only quarters the person was here for
        out.append({"kind": "quarterly_transactions", "period": qp, "due": qdue.isoformat(), "quarter_end": qend.isoformat()})
    y = today.year - 1                                 # the year just ended
    if date(y, 12, 31) >= first_seen:
        out.append({"kind": "annual_holdings", "period": str(y), "due": date(y + 1, 2, 14).isoformat()})
        out.append({"kind": "annual_attestation", "period": str(y), "due": date(y + 1, 1, 31).isoformat()})
    return out


# ── people ────────────────────────────────────────────────────────────────
def first_seen(username: str, today: Optional[date] = None) -> date:
    today = today or date.today()
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO ethics_first_seen (username, first_seen) VALUES (?, ?)", (username, today.isoformat()))
        return date.fromisoformat(c.execute("SELECT first_seen FROM ethics_first_seen WHERE username = ?", (username,)).fetchone()[0])


def people() -> List[str]:
    """The fund's members who are access persons (everyone but administrators' service accounts)."""
    from api import team
    from api.core import accounts
    roles = {u["username"]: u["role"] for u in accounts.list_users()}
    return [u for u in team.members() if roles.get(u) != "admin"]


def _report(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["body"], d["flags"] = json.loads(d["body"]), json.loads(d["flags"])
    d["label"] = LABEL[d["kind"]]
    return d


def reports(username: Optional[str] = None) -> List[Dict[str, Any]]:
    with _conn() as c:
        q, a = ("SELECT * FROM ethics_reports WHERE username = ? ORDER BY id DESC", (username,)) if username else \
            ("SELECT * FROM ethics_reports ORDER BY id DESC", ())
        return [_report(r) for r in c.execute(q, a)]


def status_for(username: str, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Each obligation with its state: filed (and whether reviewed), due, or overdue."""
    today = today or date.today()
    filed = {(r["kind"], r["period"]): r for r in reports(username)}
    out = []
    for o in owed(today, first_seen(username, today)):
        r = filed.get((o["kind"], o["period"]))
        state = ("reviewed" if r["reviewed_at"] else "filed") if r else ("overdue" if today.isoformat() > o["due"] else "due")
        out.append({**o, "label": LABEL[o["kind"]], "state": state, "report_id": r["id"] if r else None,
                    "flags": r["flags"] if r else []})
    return out


def prefill_transactions(username: str, quarter: str) -> List[Dict[str, Any]]:
    """The person's trades reported under pre-clearance in `quarter` ("2026-Q3")."""
    from api import personal_trading as pt
    y, q = int(quarter[:4]), int(quarter[-1])
    lo, hi = date(y, 3 * q - 2, 1).isoformat(), (date(y + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1)).isoformat()
    return [{"date": r["executed_on"], "symbol": r["symbol"], "side": r["side"], "quantity": r["executed_qty"],
             "price": r["executed_price"], "preclearance_id": r["id"]}
            for r in pt.mine(username) if r.get("executed_on") and lo <= r["executed_on"] <= hi]


def file(username: str, kind: str, period: str, body: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """File (or, until reviewed, refile) a report. Checks what each kind needs and flags what compliance should see."""
    from api import personal_trading as pt
    today = today or date.today()
    if kind not in KINDS:
        raise ValueError(f"kind is one of {', '.join(KINDS)}")
    expected = {o["kind"]: o["period"] for o in owed(today, first_seen(username, today))}
    if expected.get(kind) != period:
        raise ValueError(f"no {LABEL[kind].lower()} is owed for {period}")
    flags: List[str] = []
    clean: Dict[str, Any] = {}
    if kind in ("initial_holdings", "annual_holdings"):
        accounts_ = [str(a).strip()[:120] for a in body.get("accounts") or [] if str(a).strip()]
        holdings = [{"symbol": str(h.get("symbol") or "").strip().upper()[:20], "quantity": float(h.get("quantity") or 0),
                     "account": str(h.get("account") or "")[:120]} for h in body.get("holdings") or [] if h.get("symbol")]
        if not accounts_ and not body.get("no_accounts"):
            raise ValueError("list every securities account, or confirm you have none")
        clean = {"accounts": accounts_, "holdings": holdings, "no_accounts": bool(body.get("no_accounts")),
                 "as_of": str(body.get("as_of") or (today.isoformat() if kind == "initial_holdings" else f"{period}-12-31"))[:10]}
        from api import restricted_list as rl
        for h in holdings:
            if rl.check(h["symbol"])["restricted"]:
                flags.append(f"holds {h['symbol']}, which is on the restricted list")
    elif kind == "quarterly_transactions":
        tx = [{"date": str(t.get("date") or "")[:10], "symbol": str(t.get("symbol") or "").strip().upper()[:20],
               "side": str(t.get("side") or "").upper()[:4], "quantity": float(t.get("quantity") or 0),
               "price": t.get("price"), "preclearance_id": t.get("preclearance_id")} for t in body.get("transactions") or []
              if t.get("symbol")]
        if not tx and not body.get("no_transactions"):
            raise ValueError("list the quarter's transactions, or confirm there were none")
        cleared = {r["id"]: r for r in pt.mine(username) if r["status"] == "approved"}
        for t in tx:
            pc = cleared.get(t["preclearance_id"]) if t["preclearance_id"] else None
            if not pc or pc["symbol"] != t["symbol"] or pc["side"] != t["side"]:
                flags.append(f"{t['date']} {t['side']} {t['symbol']} has no matching pre-clearance")
        clean = {"transactions": tx, "no_transactions": bool(body.get("no_transactions")) and not tx}
    else:
        if not body.get("affirm") or not str(body.get("signature") or "").strip():
            raise ValueError("tick the statement and type your name to sign")
        clean = {"statement": ATTESTATION, "affirm": True, "signature": str(body["signature"]).strip()[:120],
                 "exceptions": str(body.get("exceptions") or "").strip()[:2000]}
        if clean["exceptions"]:
            flags.append("the attestation lists exceptions")
    with _conn() as c:
        old = c.execute("SELECT id, reviewed_at FROM ethics_reports WHERE username = ? AND kind = ? AND period = ?",
                        (username, kind, period)).fetchone()
        if old and old["reviewed_at"]:
            raise PermissionError("this report has been reviewed: it can't change")
        if old:
            c.execute("UPDATE ethics_reports SET filed_at = ?, body = ?, flags = ? WHERE id = ?",
                      (_now(), json.dumps(clean), json.dumps(flags), old["id"]))
            rid = old["id"]
        else:
            rid = c.execute("INSERT INTO ethics_reports (username, kind, period, filed_at, body, flags) VALUES (?,?,?,?,?,?)",
                            (username, kind, period, _now(), json.dumps(clean), json.dumps(flags))).lastrowid
        return _report(c.execute("SELECT * FROM ethics_reports WHERE id = ?", (rid,)).fetchone())


def review(report_id: int, by: str, note: str = "") -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM ethics_reports WHERE id = ?", (report_id,)).fetchone()
        if not r:
            raise LookupError("report not found")
        if r["username"] == by:
            raise PermissionError("you can't review your own report")
        if json.loads(r["flags"]) and not (note or "").strip():
            raise ValueError("this report has flags: say how they were resolved")
        c.execute("UPDATE ethics_reports SET reviewed_by = ?, reviewed_at = ?, review_note = ? WHERE id = ?",
                  (by, _now(), (note or "").strip()[:1000], report_id))
        return _report(c.execute("SELECT * FROM ethics_reports WHERE id = ?", (report_id,)).fetchone())


def overview(today: Optional[date] = None) -> Dict[str, Any]:
    """Compliance: every person's obligations, the reports waiting for review, and the counts."""
    today = today or date.today()
    rows = [{"username": u, "obligations": status_for(u, today)} for u in people()]
    waiting = [r for r in reports() if not r["reviewed_at"]]
    states = [o["state"] for r in rows for o in r["obligations"]]
    return {"people": rows, "to_review": waiting, "counts": {s: states.count(s) for s in ("due", "overdue", "filed", "reviewed")}}


def remind(today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Once a week before the due date and once when overdue, a notice to the person (the daily job)."""
    from api import team
    today = today or date.today()
    sent = []
    for u in people():
        for o in status_for(u, today):
            if o["state"] not in ("due", "overdue"):
                continue
            stage = "overdue" if o["state"] == "overdue" else ("soon" if (date.fromisoformat(o["due"]) - today).days <= 7 else None)
            if not stage:
                continue
            with _conn() as c:
                try:
                    c.execute("INSERT INTO ethics_reminders (username, kind, period, stage, sent_at) VALUES (?,?,?,?,?)",
                              (u, o["kind"], o["period"], stage, _now()))
                except sqlite3.IntegrityError:
                    continue
            text = (f"Your {o['label'].lower()} ({o['period']}) is overdue — it was due {o['due']}." if stage == "overdue"
                    else f"Your {o['label'].lower()} ({o['period']}) is due {o['due']}.") + " Governance → Code of Ethics."
            sent.append(team.notice(u, "ethics", text))
    return sent
