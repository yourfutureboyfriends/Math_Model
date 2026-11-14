"""Durable delivery outbox for triggered alerts (transactional-outbox pattern).

The alert's trigger and one delivery intent per permitted external channel are written in the SAME transaction
(`enqueue` takes the caller's connection). A separate dispatcher claims due intents with a lease, sends, and records
the outcome with bounded exponential backoff. A failed or exhausted delivery never removes or rewrites the alert.

States: pending → attempting (leased) → delivered | pending (retry, after backoff) | exhausted (attempt limit).
Acknowledgement is the alert's own in-app "seen" flag and is reported separately.

Delivery is at-least-once: a webhook or SMTP server cannot confirm de-duplication, so a crash between a successful
send and recording it can repeat a message. Each message carries its stable delivery id so a receiver can de-duplicate.

Scoping: the webhook / email in .env are installation-wide destinations. An owner's alerts are sent there only if the
owner is listed in ALERT_EXTERNAL_OWNERS (comma-separated user names, or "*" for every user). Otherwise alerts stay
in-app, and the reason is recorded — one user's alerts never go to a destination they were not opted into.
"""
from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

MAX_ATTEMPTS = 5
BASE_BACKOFF_S = 60
LEASE_S = 120
STATES = ("pending", "attempting", "delivered", "exhausted")


def _now(now: Optional[datetime] = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def init(c: sqlite3.Connection) -> None:
    c.execute("""CREATE TABLE IF NOT EXISTS alert_deliveries (
        id TEXT PRIMARY KEY, alert_id INTEGER NOT NULL, owner TEXT NOT NULL, channel TEXT NOT NULL, text TEXT NOT NULL,
        state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
        next_attempt_at TEXT NOT NULL, lease_until TEXT, lease_token TEXT, last_error TEXT,
        created_at TEXT NOT NULL, attempted_at TEXT, delivered_at TEXT,
        UNIQUE(alert_id, channel, created_at))""")
    c.execute("CREATE INDEX IF NOT EXISTS alert_deliveries_due ON alert_deliveries(state, next_attempt_at)")


def permitted_channels(owner: str) -> Dict[str, Any]:
    """External channels this owner's alerts may use, and why others are not used."""
    from api.notify import channels
    configured = [k for k, v in channels().items() if v]
    allowed_owners = [x.strip() for x in (os.getenv("ALERT_EXTERNAL_OWNERS") or "").split(",") if x.strip()]
    opted_in = "*" in allowed_owners or owner in allowed_owners
    return {"channels": configured if opted_in else [], "configured": configured, "opted_in": opted_in,
            "reason": None if opted_in or not configured else
            "External destinations are installation-wide; this account is not listed in ALERT_EXTERNAL_OWNERS, so alerts stay in-app."}


def enqueue(c: sqlite3.Connection, alert_id: int, owner: str, text: str, now: Optional[datetime] = None) -> List[str]:
    """Record delivery intents inside the caller's transaction. Returns their stable ids."""
    init(c)
    t = _iso(_now(now))
    ids = []
    for ch in permitted_channels(owner)["channels"]:
        did = uuid.uuid4().hex
        c.execute("INSERT INTO alert_deliveries(id,alert_id,owner,channel,text,state,attempts,max_attempts,next_attempt_at,created_at) "
                  "VALUES(?,?,?,?,?,'pending',0,?,?,?)", (did, alert_id, owner, ch, text, MAX_ATTEMPTS, t, t))
        ids.append(did)
    return ids


def _claim(c: sqlite3.Connection, now: datetime) -> Optional[sqlite3.Row]:
    """Lease one due intent. Safe across threads / processes: the UPDATE only succeeds for an unleased or expired row."""
    t = _iso(now)
    row = c.execute("SELECT * FROM alert_deliveries WHERE (state='pending' AND next_attempt_at<=?) "
                    "OR (state='attempting' AND lease_until<?) ORDER BY next_attempt_at LIMIT 1", (t, t)).fetchone()
    if not row:
        return None
    token = uuid.uuid4().hex
    n = c.execute("UPDATE alert_deliveries SET state='attempting', lease_until=?, lease_token=?, attempted_at=? "
                  "WHERE id=? AND (state='pending' OR (state='attempting' AND lease_until<?))",
                  (_iso(now + timedelta(seconds=LEASE_S)), token, t, row["id"], t)).rowcount
    c.commit()
    if n != 1:
        return None
    return c.execute("SELECT * FROM alert_deliveries WHERE id=? AND lease_token=?", (row["id"], token)).fetchone()


def dispatch(connect: Callable[[], sqlite3.Connection], sender: Optional[Callable[[str, str, str, str], None]] = None,
             now: Optional[datetime] = None, limit: int = 20) -> Dict[str, int]:
    """Send due intents (bounded batch). `sender(channel, owner, text, delivery_id)` raises on failure."""
    from api import notify
    send = sender or notify.send
    out = {"delivered": 0, "retry": 0, "exhausted": 0}
    c = connect()
    try:
        init(c)
        for _ in range(limit):
            t = _now(now)
            row = _claim(c, t)
            if row is None:
                break
            try:
                send(row["channel"], row["owner"], row["text"], row["id"])
            except Exception as e:                                  # noqa: BLE001 — record, never raise into the checker
                attempts = row["attempts"] + 1
                final = attempts >= row["max_attempts"]
                c.execute("UPDATE alert_deliveries SET state=?, attempts=?, next_attempt_at=?, lease_until=NULL, lease_token=NULL, "
                          "last_error=? WHERE id=? AND lease_token=?",
                          ("exhausted" if final else "pending", attempts,
                           _iso(t + timedelta(seconds=BASE_BACKOFF_S * 2 ** (attempts - 1))),
                           f"{type(e).__name__}: {str(e)[:160]}", row["id"], row["lease_token"]))
                c.commit()
                out["exhausted" if final else "retry"] += 1
                continue
            c.execute("UPDATE alert_deliveries SET state='delivered', attempts=attempts+1, delivered_at=?, lease_until=NULL, "
                      "lease_token=NULL, last_error=NULL WHERE id=? AND lease_token=?", (_iso(_now(now)), row["id"], row["lease_token"]))
            c.commit()
            out["delivered"] += 1
    finally:
        c.close()
    return out


def for_owner(c: sqlite3.Connection, owner: str, limit: int = 200) -> List[Dict[str, Any]]:
    init(c)
    rows = c.execute("SELECT id,alert_id,channel,state,attempts,max_attempts,next_attempt_at,last_error,created_at,attempted_at,delivered_at "
                     "FROM alert_deliveries WHERE owner=? ORDER BY created_at DESC LIMIT ?", (owner, limit)).fetchall()
    return [dict(r) for r in rows]


def summary(c: sqlite3.Connection) -> Dict[str, int]:
    init(c)
    return {r[0]: r[1] for r in c.execute("SELECT state, count(*) FROM alert_deliveries GROUP BY state")}
