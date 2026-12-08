"""
Team discussion, kept inside each fund.

Notes are written on a target — an instrument ("AAPL"), a Markets screen ("mkt:BRV"), a panel ("panel:regime") or a
trade idea ("idea:42") — and live in the CURRENT FUND'S OWN DATABASE (funds.db_path()), so a BIFS discussion can never
be read from Moriah or the personal workspace, and the other way round. (Before this module, team notes sat in the
shared main database and were listed to every signed-in user in every fund.)

  * threads      a reply has a parent; a thread can be marked resolved (and reopened)
  * @mentions    "@username" for a member of this fund puts the note in that person's inbox; nobody outside the fund
                 can be mentioned, and nothing is sent outside the app
  * inbox        mentions, and replies to your notes; unread count; mark read
  * edits        the author may edit; every earlier text is kept with its time (team_note_edits)
  * deletes      the author or an administrator; the text is hidden but the record (who, when) stays, so a
                 discussion that others replied to still reads in order
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

MAX_TEXT = 2000
MAX_TARGET = 60
MENTION = re.compile(r"(?<![\w@])@([A-Za-z][A-Za-z0-9_.-]{1,31})")
_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    """One transaction on the current fund's database: committed on success, rolled back on error, always closed."""
    c = _open()
    try:
        with c:
            yield c
    finally:
        c.close()


def _open() -> sqlite3.Connection:
    from api import funds
    path = funds.db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    if path not in _ready:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS team_discussion (
            id INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT NOT NULL, parent_id INTEGER, author TEXT NOT NULL,
            text TEXT NOT NULL, created_at TEXT NOT NULL, edited_at TEXT, deleted_at TEXT, deleted_by TEXT,
            resolved_at TEXT, resolved_by TEXT);
        CREATE INDEX IF NOT EXISTS ix_team_discussion_target ON team_discussion(target, id);
        CREATE TABLE IF NOT EXISTS team_note_edits (
            note_id INTEGER NOT NULL, text TEXT NOT NULL, replaced_at TEXT NOT NULL, by TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS team_inbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, note_id INTEGER NOT NULL, kind TEXT NOT NULL,
            created_at TEXT NOT NULL, read_at TEXT);
        CREATE INDEX IF NOT EXISTS ix_team_inbox_user ON team_inbox(username, read_at);
        """)
        _ready.add(path)
    return c


def members() -> List[str]:
    """Usernames that can be mentioned here: the fund's member list, or every active account when the fund has none."""
    from api import funds
    from api.core import accounts
    f = funds.get(funds.current()) or {"members": []}
    # investor (LP) logins are never team members: they aren't mentionable, access persons or position holders
    users = [u for u in accounts.list_users() if not u["disabled"] and u["role"] != "investor"]
    if f.get("members"):
        allowed = set(f["members"])
        return sorted(u["username"] for u in users if u["username"] in allowed or u["role"] == "admin")
    return sorted(u["username"] for u in users)


def _clean_target(target: str) -> str:
    t = (target or "").strip()[:MAX_TARGET]
    if not t:
        raise ValueError("A note needs a target (an instrument, screen, panel or idea).")
    return t


def _view(r: sqlite3.Row, me: Optional[str]) -> Dict[str, Any]:
    d = dict(r)
    if d["deleted_at"]:
        d["text"] = ""
    d["deleted"] = bool(d.pop("deleted_at"))
    d["mine"] = me is not None and d["author"] == me
    return d


def thread_list(target: str, me: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """Threads on a target, newest first, each with its replies in order. A deleted note with no live replies is
    left out; one that others replied to stays as a placeholder."""
    t = _clean_target(target)
    with _conn() as c:
        rows = c.execute("SELECT * FROM team_discussion WHERE target = ? ORDER BY id", (t,)).fetchall()
        edits = {r["note_id"]: r["n"] for r in c.execute(
            "SELECT note_id, COUNT(*) AS n FROM team_note_edits WHERE note_id IN (SELECT id FROM team_discussion WHERE target = ?) "
            "GROUP BY note_id", (t,))}
    notes = [_view(r, me) | {"edits": edits.get(r["id"], 0)} for r in rows]
    by_parent: Dict[int, List[Dict[str, Any]]] = {}
    for n in notes:
        if n["parent_id"]:
            by_parent.setdefault(n["parent_id"], []).append(n)
    out = []
    for n in reversed([n for n in notes if not n["parent_id"]]):
        replies = [r for r in by_parent.get(n["id"], []) if not r["deleted"]]
        if n["deleted"] and not replies:
            continue
        out.append({**n, "replies": replies})
    return out[:limit]


def _mentions(text: str, author: str) -> List[str]:
    names = set(MENTION.findall(text or ""))
    if not names:
        return []                                          # no "@": no need to look up the fund's members
    allowed = set(members())
    return sorted(m for m in names if m in allowed and m != author)


def post(author: str, target: str, text: str, parent_id: Optional[int] = None) -> Dict[str, Any]:
    """A note or a reply. Mentioned members, and the thread's author on a reply, get an inbox item."""
    t, body = _clean_target(target), (text or "").strip()
    if not body:
        raise ValueError("Write something first.")
    if len(body) > MAX_TEXT:
        raise ValueError(f"Notes are limited to {MAX_TEXT} characters.")
    now = _now()
    mentioned = _mentions(body, author)                    # before the write: it reads accounts and the fund registry
    with _conn() as c:
        root_author = None
        if parent_id is not None:
            p = c.execute("SELECT id, target, parent_id, author, deleted_at FROM team_discussion WHERE id = ?", (parent_id,)).fetchone()
            if not p or p["target"] != t:
                raise LookupError("That thread is not on this page.")
            if p["parent_id"]:
                parent_id = p["parent_id"]                                     # replies stay one level deep
                p = c.execute("SELECT author FROM team_discussion WHERE id = ?", (parent_id,)).fetchone()
            root_author = p["author"]
        nid = c.execute("INSERT INTO team_discussion (target, parent_id, author, text, created_at) VALUES (?,?,?,?,?)",
                        (t, parent_id, author, body, now)).lastrowid
        notify = {u: "mention" for u in mentioned}
        if root_author and root_author != author:
            notify.setdefault(root_author, "reply")
        for u, kind in notify.items():
            c.execute("INSERT INTO team_inbox (username, note_id, kind, created_at) VALUES (?,?,?,?)", (u, nid, kind, now))
    return {"id": nid, "target": t, "parent_id": parent_id, "author": author, "text": body, "created_at": now,
            "notified": sorted(notify)}


def _own(c: sqlite3.Connection, nid: int) -> sqlite3.Row:
    r = c.execute("SELECT * FROM team_discussion WHERE id = ?", (nid,)).fetchone()
    if not r or r["deleted_at"]:
        raise LookupError("Note not found.")
    return r


def edit(author: str, nid: int, text: str) -> Dict[str, Any]:
    """The author edits a note; the earlier text is kept. New mentions are notified; earlier ones are not repeated."""
    body = (text or "").strip()
    if not body or len(body) > MAX_TEXT:
        raise ValueError(f"A note needs 1–{MAX_TEXT} characters.")
    now = _now()
    with _conn() as c:
        old = _own(c, nid)["text"]
    new_mentions = sorted(set(_mentions(body, author)) - set(_mentions(old, author)))
    with _conn() as c:
        r = _own(c, nid)
        if r["author"] != author:
            raise LookupError("Note not found (only its author can edit it).")
        c.execute("INSERT INTO team_note_edits (note_id, text, replaced_at, by) VALUES (?,?,?,?)", (nid, r["text"], now, author))
        c.execute("UPDATE team_discussion SET text = ?, edited_at = ? WHERE id = ?", (body, now, nid))
        for u in new_mentions:
            c.execute("INSERT INTO team_inbox (username, note_id, kind, created_at) VALUES (?,?,?,?)", (u, nid, "mention", now))
    return {"id": nid, "text": body, "edited_at": now}


def history(nid: int) -> List[Dict[str, Any]]:
    with _conn() as c:
        _own(c, nid)
        return [dict(r) for r in c.execute("SELECT text, replaced_at, by FROM team_note_edits WHERE note_id = ? ORDER BY replaced_at", (nid,))]


def delete(user: str, nid: int, is_admin: bool = False) -> None:
    """The author or an administrator deletes a note: its text is hidden, who wrote and deleted it (and when) stays."""
    with _conn() as c:
        r = _own(c, nid)
        if r["author"] != user and not is_admin:
            raise LookupError("Note not found (only its author or an administrator can delete it).")
        c.execute("UPDATE team_discussion SET deleted_at = ?, deleted_by = ? WHERE id = ?", (_now(), user, nid))
        c.execute("DELETE FROM team_inbox WHERE note_id = ? AND read_at IS NULL", (nid,))


def resolve(user: str, nid: int, resolved: bool = True) -> Dict[str, Any]:
    """Mark a thread resolved (or reopen it). Only top-level notes are threads."""
    with _conn() as c:
        r = _own(c, nid)
        if r["parent_id"]:
            raise ValueError("Resolve the thread, not a reply.")
        c.execute("UPDATE team_discussion SET resolved_at = ?, resolved_by = ? WHERE id = ?",
                  (_now() if resolved else None, user if resolved else None, nid))
    return {"id": nid, "resolved": resolved}


SYSTEM_AUTHOR = "platform"


def notice(username: str, target: str, text: str) -> Dict[str, Any]:
    """A platform notice straight to one person's inbox (a pitch closed, a post-mortem overdue, an earnings call
    scored), kept in the fund's own discussion like any note, from the author "platform"."""
    t, body, now = _clean_target(target), (text or "").strip()[:MAX_TEXT], _now()
    if not body:
        raise ValueError("A notice needs text.")
    with _conn() as c:
        nid = c.execute("INSERT INTO team_discussion (target, parent_id, author, text, created_at) VALUES (?,?,?,?,?)",
                        (t, None, SYSTEM_AUTHOR, body, now)).lastrowid
        c.execute("INSERT INTO team_inbox (username, note_id, kind, created_at) VALUES (?,?,?,?)", (username, nid, "notice", now))
    return {"id": nid, "target": t, "to": username, "text": body, "created_at": now}


def inbox(user: str, limit: int = 50) -> Dict[str, Any]:
    with _conn() as c:
        rows = c.execute("""SELECT i.id, i.kind, i.created_at, i.read_at, d.id AS note_id, d.target, d.parent_id, d.author, d.text
                            FROM team_inbox i JOIN team_discussion d ON d.id = i.note_id
                            WHERE i.username = ? AND d.deleted_at IS NULL ORDER BY i.id DESC LIMIT ?""", (user, limit)).fetchall()
        unread = c.execute("SELECT COUNT(*) FROM team_inbox i JOIN team_discussion d ON d.id = i.note_id "
                           "WHERE i.username = ? AND i.read_at IS NULL AND d.deleted_at IS NULL", (user,)).fetchone()[0]
    return {"items": [dict(r) for r in rows], "unread": unread}


def mark_read(user: str, ids: Optional[List[int]] = None) -> int:
    with _conn() as c:
        if ids:
            q = ",".join("?" * len(ids))
            return c.execute(f"UPDATE team_inbox SET read_at = ? WHERE username = ? AND read_at IS NULL AND id IN ({q})",
                             (_now(), user, *ids)).rowcount
        return c.execute("UPDATE team_inbox SET read_at = ? WHERE username = ? AND read_at IS NULL", (_now(), user)).rowcount


def feed(limit: int = 60, me: Optional[str] = None) -> List[Dict[str, Any]]:
    """Recent notes across every target in this fund, newest first."""
    with _conn() as c:
        rows = c.execute("SELECT * FROM team_discussion WHERE deleted_at IS NULL ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_view(r, me) for r in rows]


# ── the old flat API (usertools.list_notes / add_note / delete_note), now fund-scoped ──

def flat_list(target: str, limit: int = 100) -> List[Dict[str, Any]]:
    out = []
    for t in thread_list(target):
        if not t["deleted"]:
            out.append({k: t[k] for k in ("id", "author", "target", "text", "created_at")})
        out += [{k: r[k] for k in ("id", "author", "target", "text", "created_at")} for r in t["replies"]]
    return out[:limit]
