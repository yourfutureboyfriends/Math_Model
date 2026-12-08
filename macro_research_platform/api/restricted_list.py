"""
The fund's restricted list and watch list (compliance), kept in each fund's own database (funds.db_path()).

  restricted  no trading in the name at all. Every order is stopped at the pre-trade check (BLOCK) when it is created,
              approved and submitted, whoever placed it. Members see which names are restricted, never why: the
              reason (for example, inside information from a wall-crossing) stays with compliance.
  watch       heightened surveillance, not a ban. Trades go ahead; each order in a watched name is recorded for
              compliance review. The watch list itself is confidential: only compliance (the risk role) and
              administrators can see it, and the pre-trade check shows nothing to the trader.

A name matches its listed symbol, the aliases given for the same issuer (other share classes, ADRs, other listings),
the other share class written with a dot or a dash (BRK.B = BRK-B, and BRK-A matches BRK-B), and options on it
(an OCC option symbol's root). Entries can expire on a date. Every change is logged (who, when, what, why) and the
list has a version: the number of the latest change. Each pre-trade check records the version it used, so it can be
shown later which list an order was checked against.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

LISTS = ("restricted", "watch")
MAX_REASON = 1000
MAX_ALIASES = 10
_SYM = re.compile(r"^[A-Z0-9][A-Z0-9.\-=^]{0,19}$")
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
            CREATE TABLE IF NOT EXISTS restricted_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT, list TEXT NOT NULL, symbol TEXT NOT NULL, aliases TEXT NOT NULL,
                reason TEXT NOT NULL, added_by TEXT NOT NULL, added_at TEXT NOT NULL, expires_on TEXT,
                removed_at TEXT, removed_by TEXT, removed_note TEXT);
            CREATE TABLE IF NOT EXISTS restricted_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, by TEXT NOT NULL, action TEXT NOT NULL,
                entry_id INTEGER, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS watch_hits (
                id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, entry_id INTEGER NOT NULL, symbol TEXT NOT NULL,
                order_id INTEGER, stage TEXT NOT NULL, quantity REAL, user TEXT, list_version INTEGER,
                reviewed_at TEXT, reviewed_by TEXT, review_note TEXT, UNIQUE(order_id, stage));
            """)
            if "note" not in {r[1] for r in c.execute("PRAGMA table_info(watch_hits)")}:     # added 2026-11-27
                c.execute("ALTER TABLE watch_hits ADD COLUMN note TEXT")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


# ── matching ──────────────────────────────────────────────────────────────
def clean_symbol(s: str) -> str:
    x = (s or "").strip().upper()
    if not _SYM.match(x):
        raise ValueError(f"'{s}' is not a symbol")
    return x


def keys(symbol: str) -> set:
    """The forms of a symbol that identify its issuer: itself, dot/dash share classes, the class-less base, and the
    root of an OCC option symbol (e.g. 'AAPL  261218C00200000' → AAPL)."""
    s = (symbol or "").strip().upper()
    out = set()
    m = re.match(r"^([A-Z][A-Z.\-]{0,5})\s*\d{6}[CP]\d{8}$", s)
    if m:
        s = m.group(1)
    s = s.replace(" ", "")
    if not s:
        return out
    out.add(s)
    dash = s.replace(".", "-") if re.search(r"\.[AB]$", s) else s
    out.add(dash)
    base = re.sub(r"-[AB]$", "", dash)
    out.add(base)
    return out


def _entry_keys(r: sqlite3.Row) -> set:
    ks = set()
    for s in [r["symbol"]] + json.loads(r["aliases"] or "[]"):
        ks |= keys(s)
    return ks


def _active(r: sqlite3.Row, today: Optional[str] = None) -> bool:
    t = today or date.today().isoformat()
    return not r["removed_at"] and not (r["expires_on"] and r["expires_on"] <= t)


def version() -> int:
    with _conn() as c:
        return int(c.execute("SELECT COALESCE(MAX(id), 0) FROM restricted_events").fetchone()[0])


def check(symbol: str, today: Optional[str] = None) -> Dict[str, Any]:
    """Which active entries a symbol hits. `restricted` is safe to show anyone in the fund (no reason);
    `watch` is for compliance only."""
    want = keys(symbol)
    with _conn() as c:
        rows = c.execute("SELECT * FROM restricted_entries WHERE removed_at IS NULL").fetchall()
        v = int(c.execute("SELECT COALESCE(MAX(id), 0) FROM restricted_events").fetchone()[0])
    hit = {k: None for k in LISTS}
    for r in rows:
        if _active(r, today) and want & _entry_keys(r) and hit[r["list"]] is None:
            hit[r["list"]] = {"id": r["id"], "symbol": r["symbol"]}
    return {"symbol": (symbol or "").strip().upper(), "version": v, "restricted": hit["restricted"], "watch": hit["watch"]}


# ── changes ───────────────────────────────────────────────────────────────
def _event(c: sqlite3.Connection, by: str, action: str, entry_id: Optional[int], detail: Dict[str, Any]) -> int:
    return c.execute("INSERT INTO restricted_events (at, by, action, entry_id, detail) VALUES (?,?,?,?,?)",
                     (_now(), by, action, entry_id, json.dumps(detail))).lastrowid


def _view(r: sqlite3.Row, today: Optional[str] = None) -> Dict[str, Any]:
    return {"id": r["id"], "list": r["list"], "symbol": r["symbol"], "aliases": json.loads(r["aliases"] or "[]"),
            "reason": r["reason"], "added_by": r["added_by"], "added_at": r["added_at"], "expires_on": r["expires_on"],
            "removed_at": r["removed_at"], "removed_by": r["removed_by"], "removed_note": r["removed_note"],
            "active": _active(r, today)}


def add(lst: str, symbol: str, reason: str, by: str, aliases: Optional[List[str]] = None,
        expires_on: Optional[str] = None) -> Dict[str, Any]:
    if lst not in LISTS:
        raise ValueError("list must be 'restricted' or 'watch'")
    sym = clean_symbol(symbol)
    why = (reason or "").strip()
    if not why:
        raise ValueError("A reason is required (it is kept with compliance, not shown to the desk).")
    if len(why) > MAX_REASON:
        raise ValueError(f"Reason is longer than {MAX_REASON} characters.")
    al = []
    for a in (aliases or [])[:MAX_ALIASES]:
        a = clean_symbol(a)
        if a != sym and a not in al:
            al.append(a)
    if expires_on:
        try:
            if date.fromisoformat(expires_on) <= date.today():
                raise ValueError("The expiry date must be in the future.")
        except (TypeError, ValueError) as e:
            raise ValueError(str(e) if "future" in str(e) else "expires_on must be a date (YYYY-MM-DD)")
    with _conn() as c:
        for r in c.execute("SELECT * FROM restricted_entries WHERE list = ? AND removed_at IS NULL", (lst,)).fetchall():
            if _active(r) and (keys(sym) | set().union(*[keys(a) for a in al] or [set()])) & _entry_keys(r):
                raise ValueError(f"{sym} is already on the {lst} list (entry #{r['id']}, {r['symbol']}).")
        eid = c.execute("INSERT INTO restricted_entries (list, symbol, aliases, reason, added_by, added_at, expires_on) "
                        "VALUES (?,?,?,?,?,?,?)", (lst, sym, json.dumps(al), why, by, _now(), expires_on)).lastrowid
        v = _event(c, by, "added", eid, {"list": lst, "symbol": sym, "aliases": al, "expires_on": expires_on})
        r = c.execute("SELECT * FROM restricted_entries WHERE id = ?", (eid,)).fetchone()
    return {**_view(r), "version": v}


def remove(entry_id: int, note: str, by: str) -> Dict[str, Any]:
    why = (note or "").strip()
    if not why:
        raise ValueError("Say why the name comes off the list.")
    with _conn() as c:
        r = c.execute("SELECT * FROM restricted_entries WHERE id = ?", (entry_id,)).fetchone()
        if not r or r["removed_at"]:
            raise LookupError("No entry with that id on the lists.")
        c.execute("UPDATE restricted_entries SET removed_at = ?, removed_by = ?, removed_note = ? WHERE id = ?",
                  (_now(), by, why[:MAX_REASON], entry_id))
        v = _event(c, by, "removed", entry_id, {"list": r["list"], "symbol": r["symbol"], "note": why[:MAX_REASON]})
        r = c.execute("SELECT * FROM restricted_entries WHERE id = ?", (entry_id,)).fetchone()
    return {**_view(r), "version": v}


# ── reading ───────────────────────────────────────────────────────────────
def entries(include_removed: bool = False) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM restricted_entries ORDER BY id DESC").fetchall()
    out = [_view(r) for r in rows]
    return out if include_removed else [e for e in out if e["active"]]


def public_view() -> Dict[str, Any]:
    """What every member of the fund sees: the restricted names (no reasons, no watch list) and the version."""
    return {"version": version(),
            "restricted": [{"symbol": e["symbol"], "aliases": e["aliases"], "since": e["added_at"], "expires_on": e["expires_on"]}
                           for e in entries() if e["list"] == "restricted"]}


def history(limit: int = 200) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM restricted_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"version": r["id"], "at": r["at"], "by": r["by"], "action": r["action"], "entry_id": r["entry_id"],
             **json.loads(r["detail"])} for r in rows]


# ── watch-list review ─────────────────────────────────────────────────────
def is_watched(symbol: str) -> bool:
    return bool(check(symbol)["watch"])


def flag_watch(symbol: str, order_id: Optional[int], stage: str, user: Optional[str], quantity: Optional[float],
               note: Optional[str] = None) -> Optional[int]:
    """Record an order in a watched name for compliance review (once per order and stage), with the approver's note
    at the "approved" stage. Returns the hit id."""
    ch = check(symbol)
    if not ch["watch"]:
        return None
    with _conn() as c:
        cur = c.execute("INSERT OR IGNORE INTO watch_hits (at, entry_id, symbol, order_id, stage, quantity, user, list_version, note) "
                        "VALUES (?,?,?,?,?,?,?,?,?)", (_now(), ch["watch"]["id"], ch["symbol"], order_id, stage, quantity, user,
                                                       ch["version"], (note or "")[:1000] or None))
        return cur.lastrowid if cur.rowcount else None


def watch_hits(open_only: bool = True, limit: int = 200) -> List[Dict[str, Any]]:
    with _conn() as c:
        q = "SELECT h.*, e.symbol AS listed, e.reason FROM watch_hits h JOIN restricted_entries e ON e.id = h.entry_id"
        rows = c.execute(q + (" WHERE h.reviewed_at IS NULL" if open_only else "") + " ORDER BY h.id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def review(hit_id: int, note: str, by: str) -> Dict[str, Any]:
    """Compliance signs off a watch-list trade; the reviewer must not be the person who traded."""
    why = (note or "").strip()
    if not why:
        raise ValueError("A review note is required.")
    with _conn() as c:
        r = c.execute("SELECT * FROM watch_hits WHERE id = ?", (hit_id,)).fetchone()
        if not r:
            raise LookupError("No such watch-list item.")
        if r["reviewed_at"]:
            raise ValueError("Already reviewed.")
        if r["user"] and r["user"] == by:
            raise PermissionError("The reviewer must be someone other than the person who placed the order.")
        c.execute("UPDATE watch_hits SET reviewed_at = ?, reviewed_by = ?, review_note = ? WHERE id = ?",
                  (_now(), by, why[:MAX_REASON], hit_id))
        r = c.execute("SELECT * FROM watch_hits WHERE id = ?", (hit_id,)).fetchone()
    return dict(r)


def held(symbol: str) -> float:
    """Net quantity the fund holds in the name or its aliases (so compliance sees a frozen position)."""
    from api import portfolio_store
    want = keys(symbol)
    try:
        return sum(float(p.get("quantity") or 0) for p in portfolio_store.list_positions(None) or []
                   if keys(str(p.get("symbol") or "")) & want)
    except Exception:                                                          # noqa: BLE001 — informational only
        return 0.0
