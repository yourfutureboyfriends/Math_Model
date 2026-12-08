"""
Personal-trading pre-clearance: staff ask compliance before trading a security for themselves, and report the trade.
Kept in the fund's own database (funds.db_path()) — the fund's compliance clears its own people.

  automatic denial   the name is on the fund's restricted list, or OFAC screening blocks it (api/sanctions.py)
  flags              the fund holds the name; the fund traded it in the last 7 days or has a working order or an
                     open ticket in it (front-running / conflict); the name is on the watch list (shown to compliance
                     only — never to the person asking); a sale within 30 days of the person's own cleared buy
                     (minimum holding period)
  decision           compliance (the risk role) approves or denies with a note; never the person who asked
  validity           an approval lasts until the end of the next business day; a trade reported after that is
                     marked late
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

BLACKOUT_DAYS = 7
HOLDING_DAYS = 30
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
            c.execute("""CREATE TABLE IF NOT EXISTS personal_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
                quantity REAL NOT NULL, account TEXT, reason TEXT, requested_at TEXT NOT NULL, status TEXT NOT NULL,
                flags TEXT NOT NULL, compliance_flags TEXT NOT NULL, decided_by TEXT, decided_at TEXT, decision_note TEXT,
                valid_until TEXT, executed_qty REAL, executed_price REAL, executed_on TEXT, reported_at TEXT, late INTEGER)""")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def next_business_day(d: date) -> date:
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n


def _clean(r: sqlite3.Row, compliance: bool) -> Dict[str, Any]:
    import json
    d = dict(r)
    d["flags"] = json.loads(d["flags"] or "[]")
    cflags = json.loads(d.pop("compliance_flags") or "[]")
    if compliance:
        d["compliance_flags"] = cflags
    d["late"] = None if d["late"] is None else bool(d["late"])
    return d


def assess(username: str, symbol: str, side: str, today: Optional[date] = None, fund_trades: Optional[List[Dict[str, Any]]] = None,
           positions: Optional[List[Dict[str, Any]]] = None, working: Optional[List[Dict[str, Any]]] = None,
           sanctions_result: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The checks for one request: {deny: reason | None, flags: [...] (the person sees), compliance_flags: [...]}."""
    from api import restricted_list as rl
    today = today or date.today()
    want = rl.keys(symbol)
    lc = rl.check(symbol)
    deny = None
    if lc["restricted"]:
        deny = "the name is on the fund's restricted list"
    elif sanctions_result and sanctions_result.get("decision") == "BLOCK":
        deny = (sanctions_result.get("reasons") or ["sanctions screening blocks it"])[0]
    flags: List[str] = []
    cflags: List[str] = []
    if lc["watch"]:
        cflags.append("on the fund's watch list")
    held = sum(float(p.get("quantity") or 0) for p in positions or [] if rl.keys(str(p.get("symbol") or "")) & want)
    if held:
        flags.append(f"the fund holds the name ({held:g})")
    since = (today - timedelta(days=BLACKOUT_DAYS)).isoformat()
    recent = [t for t in fund_trades or [] if rl.keys(str(t.get("symbol") or "")) & want and str(t.get("ts") or "")[:10] >= since]
    if recent:
        flags.append(f"the fund traded it in the last {BLACKOUT_DAYS} days ({len(recent)} fill(s), last {str(recent[0].get('ts'))[:10]})")
    if [o for o in working or [] if rl.keys(str(o.get("symbol") or "")) & want]:
        flags.append("the fund has a working order or an open ticket in it")
    if side == "SELL":
        cutoff = (today - timedelta(days=HOLDING_DAYS)).isoformat()
        with _conn() as c:
            buys = c.execute("""SELECT symbol, executed_on FROM personal_trades WHERE username = ? AND side = 'BUY' AND status = 'approved'
                                AND executed_on IS NOT NULL AND executed_on > ?""", (username, cutoff)).fetchall()
        if [b for b in buys if rl.keys(b["symbol"]) & want]:
            flags.append(f"a sale within {HOLDING_DAYS} days of your own buy (minimum holding period)")
    return {"deny": deny, "flags": flags, "compliance_flags": cflags}


def request(username: str, symbol: str, side: str, quantity: float, account: str = "", reason: str = "",
            checks: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Record a request with its checks: denied at once (restricted or sanctioned), otherwise pending compliance."""
    import json
    from api import restricted_list as rl
    s = rl.clean_symbol(symbol)
    side = side.upper()
    if side not in ("BUY", "SELL"):
        raise ValueError("side is BUY or SELL")
    if not quantity or float(quantity) <= 0:
        raise ValueError("quantity must be positive")
    ck = checks or assess(username, s, side)
    status = "denied" if ck["deny"] else "pending"
    with _conn() as c:
        pid = c.execute("""INSERT INTO personal_trades (username, symbol, side, quantity, account, reason, requested_at, status, flags,
                           compliance_flags, decided_by, decided_at, decision_note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (username, s, side, float(quantity), (account or "")[:100], (reason or "")[:500], _now(), status,
                         json.dumps(ck["flags"]), json.dumps(ck["compliance_flags"]),
                         "automatic" if ck["deny"] else None, _now() if ck["deny"] else None, ck["deny"])).lastrowid
        return _clean(c.execute("SELECT * FROM personal_trades WHERE id = ?", (pid,)).fetchone(), False)


def get(pid: int, compliance: bool = True) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM personal_trades WHERE id = ?", (pid,)).fetchone()
    if not r:
        raise LookupError("request not found")
    return _clean(r, compliance)


def decide(pid: int, approve: bool, note: str, by: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Compliance approves (valid to the end of the next business day) or denies — never the person who asked."""
    today = today or date.today()
    r = get(pid)
    if r["status"] != "pending":
        raise ValueError(f"the request is {r['status']}")
    if by == r["username"]:
        raise PermissionError("you can't clear your own personal trade")
    note = (note or "").strip()
    if not approve and not note:
        raise ValueError("give the reason for a denial")
    with _conn() as c:
        c.execute("UPDATE personal_trades SET status = ?, decided_by = ?, decided_at = ?, decision_note = ?, valid_until = ? WHERE id = ?",
                  ("approved" if approve else "denied", by, _now(), note[:1000],
                   next_business_day(today).isoformat() if approve else None, pid))
    return get(pid)


def report(pid: int, username: str, qty: float, price: float, executed_on: str) -> Dict[str, Any]:
    """The person reports the trade they made under an approval; after the approval lapsed it is marked late."""
    r = get(pid)
    if r["username"] != username:
        raise PermissionError("only the person who asked reports the trade")
    if r["status"] != "approved":
        raise ValueError(f"the request is {r['status']}: there is no approval to trade under")
    if r["executed_on"]:
        raise ValueError("already reported")
    d = date.fromisoformat(executed_on[:10])
    if qty <= 0 or qty > r["quantity"] * 1.0001:
        raise ValueError(f"quantity must be between 0 and the {r['quantity']:g} approved")
    late = d.isoformat() > (r["valid_until"] or "")
    with _conn() as c:
        c.execute("UPDATE personal_trades SET executed_qty = ?, executed_price = ?, executed_on = ?, reported_at = ?, late = ? WHERE id = ?",
                  (qty, price, d.isoformat(), _now(), int(late), pid))
    return get(pid, compliance=False)


def mine(username: str) -> List[Dict[str, Any]]:
    with _conn() as c:
        return [_clean(r, False) for r in c.execute("SELECT * FROM personal_trades WHERE username = ? ORDER BY id DESC", (username,))]


def queue(status: Optional[str] = None, limit: int = 300) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM personal_trades", ()
    if status:
        q, a = q + " WHERE status = ?", (status,)
    with _conn() as c:
        return [_clean(r, True) for r in c.execute(q + " ORDER BY id DESC LIMIT ?", a + (limit,))]
