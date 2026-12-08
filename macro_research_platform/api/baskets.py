"""
Custom baskets, saved inside each fund (BSKT).

A basket is a named definition — members and weights, weighting and rebalance rules, benchmark, currency mode — kept
in the CURRENT FUND'S OWN DATABASE (funds.db_path()), like team discussion: a BIFS basket is never listed in Moriah or
the personal workspace. Every member of the fund can see and run the fund's baskets; only the basket's owner (or an
administrator) can change or delete it. Each change keeps the earlier definition with who replaced it and when.

The index itself is computed on request from free prices by api/marketdata/basket_index.py.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List

from api.marketdata.basket_index import clean_definition

MAX_NAME = 60
MAX_NOTE = 1000
MAX_BASKETS = 200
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
            CREATE TABLE IF NOT EXISTS baskets (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, owner TEXT NOT NULL, definition TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
            CREATE TABLE IF NOT EXISTS basket_versions (
                basket_id INTEGER NOT NULL, name TEXT NOT NULL, definition TEXT NOT NULL, replaced_at TEXT NOT NULL,
                by TEXT NOT NULL);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _row(r: sqlite3.Row, me: str | None) -> Dict[str, Any]:
    return {"id": r["id"], "name": r["name"], "owner": r["owner"], "note": r["note"], "created_at": r["created_at"],
            "updated_at": r["updated_at"], "definition": json.loads(r["definition"]), "mine": me is not None and r["owner"] == me}


def _clean_name(name: str) -> str:
    n = (name or "").strip()
    if not n:
        raise ValueError("Give the basket a name.")
    if len(n) > MAX_NAME:
        raise ValueError(f"Names are limited to {MAX_NAME} characters.")
    return n


def list_all(me: str | None = None) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM baskets WHERE deleted_at IS NULL ORDER BY lower(name)").fetchall()
    return [_row(r, me) for r in rows]


def get(bid: int, me: str | None = None) -> Dict[str, Any]:
    with _conn() as c:
        r = c.execute("SELECT * FROM baskets WHERE id = ? AND deleted_at IS NULL", (bid,)).fetchone()
        if not r:
            raise LookupError("Basket not found in this fund.")
        n = c.execute("SELECT COUNT(*) FROM basket_versions WHERE basket_id = ?", (bid,)).fetchone()[0]
    return _row(r, me) | {"versions": n}


def create(owner: str, name: str, definition: Dict[str, Any], note: str = "") -> Dict[str, Any]:
    n, d = _clean_name(name), clean_definition(definition)
    now = _now()
    with _conn() as c:
        if c.execute("SELECT COUNT(*) FROM baskets WHERE deleted_at IS NULL").fetchone()[0] >= MAX_BASKETS:
            raise ValueError(f"This fund already has {MAX_BASKETS} baskets.")
        if c.execute("SELECT 1 FROM baskets WHERE lower(name) = lower(?) AND deleted_at IS NULL", (n,)).fetchone():
            raise ValueError(f"There is already a basket called {n} in this fund.")
        bid = c.execute("INSERT INTO baskets (name, owner, definition, note, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (n, owner, json.dumps(d), (note or "")[:MAX_NOTE], now, now)).lastrowid
    return get(bid, owner)


def _owned(c: sqlite3.Connection, bid: int, user: str, is_admin: bool) -> sqlite3.Row:
    r = c.execute("SELECT * FROM baskets WHERE id = ? AND deleted_at IS NULL", (bid,)).fetchone()
    if not r:
        raise LookupError("Basket not found in this fund.")
    if r["owner"] != user and not is_admin:
        raise PermissionError(f"Only {r['owner']} (who made it) or an administrator can change this basket — save a copy instead.")
    return r


def update(user: str, bid: int, name: str, definition: Dict[str, Any], note: str = "", is_admin: bool = False) -> Dict[str, Any]:
    n, d = _clean_name(name), clean_definition(definition)
    now = _now()
    with _conn() as c:
        r = _owned(c, bid, user, is_admin)
        if c.execute("SELECT 1 FROM baskets WHERE lower(name) = lower(?) AND id != ? AND deleted_at IS NULL", (n, bid)).fetchone():
            raise ValueError(f"There is already a basket called {n} in this fund.")
        if json.loads(r["definition"]) != d or r["name"] != n:
            c.execute("INSERT INTO basket_versions (basket_id, name, definition, replaced_at, by) VALUES (?,?,?,?,?)",
                      (bid, r["name"], r["definition"], now, user))
        c.execute("UPDATE baskets SET name = ?, definition = ?, note = ?, updated_at = ? WHERE id = ?",
                  (n, json.dumps(d), (note or "")[:MAX_NOTE], now, bid))
    return get(bid, user)


def delete(user: str, bid: int, is_admin: bool = False) -> None:
    """Soft delete: the basket leaves the list; its row and earlier versions stay for the record."""
    with _conn() as c:
        _owned(c, bid, user, is_admin)
        c.execute("UPDATE baskets SET deleted_at = ? WHERE id = ?", (_now(), bid))


def versions(bid: int) -> List[Dict[str, Any]]:
    with _conn() as c:
        if not c.execute("SELECT 1 FROM baskets WHERE id = ? AND deleted_at IS NULL", (bid,)).fetchone():
            raise LookupError("Basket not found in this fund.")
        rows = c.execute("SELECT name, definition, replaced_at, by FROM basket_versions WHERE basket_id = ? ORDER BY replaced_at DESC",
                         (bid,)).fetchall()
    return [{"name": r["name"], "definition": json.loads(r["definition"]), "replaced_at": r["replaced_at"], "by": r["by"]} for r in rows]
