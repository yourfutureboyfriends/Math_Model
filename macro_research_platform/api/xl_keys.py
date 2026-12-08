"""
Personal read-only API keys for the Excel add-in (the browser session can't be shared with Excel).

A key belongs to one person and one fund, reads only, and can be revoked at any time. Only its SHA-256 is stored, with
the first characters shown so a person can tell their keys apart; the key itself is shown once, at creation. Using a
key re-checks that the person is still enabled and still a member of the fund, so removing someone from a fund or
disabling them cuts off their Excel access too. Each key is limited to 120 requests a minute.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import hashlib
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

PREFIX = "mt_"
MAX_ACTIVE = 5
RATE_PER_MIN = 120
_ready: set = set()
_hits: Dict[str, List[float]] = {}
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api.core.app_db import app_db_path
    path = app_db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.execute("""CREATE TABLE IF NOT EXISTS xl_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, fund TEXT NOT NULL, name TEXT NOT NULL,
                shown TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, last_used_at TEXT,
                revoked_at TEXT)""")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create(username: str, fund: str, name: str) -> Dict[str, Any]:
    """A new key for this person in this fund; the key is returned only here."""
    nm = (name or "").strip()[:60] or "Excel"
    key = PREFIX + secrets.token_urlsafe(32)
    with _conn() as c:
        n = c.execute("SELECT COUNT(*) FROM xl_keys WHERE username = ? AND revoked_at IS NULL", (username,)).fetchone()[0]
        if n >= MAX_ACTIVE:
            raise ValueError(f"You already have {MAX_ACTIVE} active keys — revoke one first.")
        kid = c.execute("INSERT INTO xl_keys (username, fund, name, shown, sha256, created_at) VALUES (?,?,?,?,?,?)",
                        (username, fund, nm, key[:10] + "…", _hash(key), _now())).lastrowid
    return {"id": kid, "name": nm, "fund": fund, "key": key, "shown": key[:10] + "…",
            "note": "Copy it now: only a fingerprint is stored, so it can't be shown again."}


def list_for(username: str) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute("SELECT id, fund, name, shown, created_at, last_used_at, revoked_at FROM xl_keys WHERE username = ? "
                         "ORDER BY id DESC", (username,)).fetchall()
    return [dict(r) for r in rows]


def revoke(username: str, kid: int) -> None:
    with _conn() as c:
        if not c.execute("UPDATE xl_keys SET revoked_at = ? WHERE id = ? AND username = ? AND revoked_at IS NULL",
                         (_now(), kid, username)).rowcount:
            raise LookupError("No active key with that id.")


def _rate_ok(kid: str) -> bool:
    now = time.time()
    with _lock:
        hits = [t for t in _hits.get(kid, []) if now - t < 60]
        if len(hits) >= RATE_PER_MIN:
            _hits[kid] = hits
            return False
        hits.append(now)
        _hits[kid] = hits
        return True


def verify(key: Optional[str]) -> Dict[str, Any]:
    """The person and fund a key stands for. Raises PermissionError with the reason."""
    from api import funds
    from api.core import accounts
    if not key or not key.startswith(PREFIX):
        raise PermissionError("An API key is required (create one in the app: My tools › Excel).")
    with _conn() as c:
        r = c.execute("SELECT * FROM xl_keys WHERE sha256 = ?", (_hash(key),)).fetchone()
        if not r or r["revoked_at"]:
            raise PermissionError("This API key is not valid (revoked or unknown).")
        c.execute("UPDATE xl_keys SET last_used_at = ? WHERE id = ?", (_now(), r["id"]))
    user = accounts.get_user(r["username"])
    if not user or user.get("disabled"):
        raise PermissionError("The key's owner is disabled.")
    f = funds.get(r["fund"])
    if not f or not funds.can_open(user, f):
        raise PermissionError("The key's owner is no longer a member of its fund.")
    if not _rate_ok(str(r["id"])):
        raise OverflowError(f"Too many requests: at most {RATE_PER_MIN} a minute per key.")
    return {"username": user["username"], "role": user.get("role"), "fund": r["fund"], "key_id": r["id"]}
