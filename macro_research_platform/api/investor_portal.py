"""
Investor portal: an investor (LP) signs in and sees its own issued capital statements — nothing else.

  accounts   an administrator creates the login with the role "investor"; the fund's PM or compliance then links it
             to one investor in that fund's capital register (one login, one fund, one investor).
  access     the authentication middleware lets an investor login reach only /api/auth/* and /api/v1/investor/*
             (api/core/access.py INVESTOR_PATHS), whatever the route; its fund is the linked one, never chosen by
             the request, and fund positions never change its role.
  data       only statements compliance has issued (frozen in capital_issues) — never a draft, never another
             investor's, never the book.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

ROLE = "investor"
_ready: set = set()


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
            c.executescript("""
                CREATE TABLE IF NOT EXISTS investor_logins (
                    username TEXT PRIMARY KEY, fund_id TEXT NOT NULL, investor_id INTEGER NOT NULL,
                    linked_by TEXT NOT NULL, linked_at TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS ux_investor_logins_inv ON investor_logins(fund_id, investor_id);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


@contextmanager
def _in_fund(fund_id: str):
    from api import funds
    tok = funds.CURRENT.set(fund_id)
    try:
        yield
    finally:
        funds.CURRENT.reset(tok)


def access_for(username: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM investor_logins WHERE username = ?", (username,)).fetchone()
    return dict(r) if r else None


def logins_for_fund(fund_id: str) -> Dict[int, str]:
    """investor id → linked login, for the capital register screen."""
    with _conn() as c:
        return {r["investor_id"]: r["username"] for r in c.execute("SELECT * FROM investor_logins WHERE fund_id = ?", (fund_id,))}


def link(fund_id: str, investor_id: int, username: str, by: str) -> Dict[str, Any]:
    """Give an investor login access to one investor's statements in `fund_id` (the current fund)."""
    from api import capital_accounts as ca
    from api.core import accounts
    u = accounts.get_user((username or "").strip())
    if not u:
        raise ValueError(f"no login '{username}': an administrator creates it first (role: investor)")
    if u["role"] != ROLE:
        raise ValueError(f"'{username}' isn't an investor login (role {u['role']}): only investor logins can be linked")
    with _in_fund(fund_id):
        inv = next((i for i in ca.investors() if i["id"] == investor_id), None)
    if not inv:
        raise ValueError("no such investor in this fund")
    have = access_for(u["username"])
    if have:
        raise ValueError(f"'{username}' is already linked to an investor" + (" in this fund" if have["fund_id"] == fund_id else " in another fund"))
    with _conn() as c:
        if c.execute("SELECT 1 FROM investor_logins WHERE fund_id = ? AND investor_id = ?", (fund_id, investor_id)).fetchone():
            raise ValueError(f"{inv['name']} already has a login")
        c.execute("INSERT INTO investor_logins (username, fund_id, investor_id, linked_by, linked_at) VALUES (?,?,?,?,?)",
                  (u["username"], fund_id, investor_id, by, _now()))
    return {"username": u["username"], "fund_id": fund_id, "investor_id": investor_id, "investor": inv["name"]}


def unlink(fund_id: str, investor_id: int) -> None:
    with _conn() as c:
        if not c.execute("DELETE FROM investor_logins WHERE fund_id = ? AND investor_id = ?", (fund_id, investor_id)).rowcount:
            raise ValueError("this investor has no login")


def _mine(username: str) -> Dict[str, Any]:
    a = access_for(username)
    if not a:
        raise PermissionError("this login isn't linked to an investor account yet — ask the fund")
    return a


def home(username: str) -> Dict[str, Any]:
    """The investor's fund, name and the months it has an issued statement for (newest first)."""
    import json
    from api import capital_accounts as ca, funds
    a = _mine(username)
    with _in_fund(a["fund_id"]):
        inv = next((i for i in ca.investors() if i["id"] == a["investor_id"]), None)
        with ca._conn() as c:
            issues = [dict(r) for r in c.execute("SELECT month, data, issued_at FROM capital_issues ORDER BY month DESC")]
    months = [{"month": r["month"], "issued_at": r["issued_at"]} for r in issues if str(a["investor_id"]) in json.loads(r["data"])]
    latest = statement(username, months[0]["month"]) if months else None
    fund = funds.get(a["fund_id"]) or {}
    return {"fund": fund.get("name") or a["fund_id"], "investor": inv["name"] if inv else None, "months": months,
            "latest": {k: latest[k] for k in ("month", "currency", "month_figures", "ytd", "itd", "terms", "label")} if latest else None}


def statement(username: str, month: str) -> Dict[str, Any]:
    """The investor's own issued statement for `month` — refused for a month not issued (a draft)."""
    from api import capital_accounts as ca
    a = _mine(username)
    with _in_fund(a["fund_id"]):
        with ca._conn() as c:
            if not c.execute("SELECT 1 FROM capital_issues WHERE month = ?", (ca._month_ok(month),)).fetchone():
                raise ValueError(f"no statement has been issued for {month}")
        s = ca.statement(a["investor_id"], month)
    if s.get("status") != "issued":                    # belt and braces: never a draft
        raise ValueError(f"no statement has been issued for {month}")
    return s


def statement_page(username: str, month: str) -> str:
    from api import capital_accounts as ca
    return ca.render_statement(statement(username, month))


def months(username: str) -> List[str]:
    return [m["month"] for m in home(username)["months"]]
