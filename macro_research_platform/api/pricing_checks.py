"""
Pricing exceptions: the prices behind each day's NAV are checked before anyone relies on that NAV (the factsheet, the
track record). Kept in the fund's own database (funds.db_path()).

  checks     missing   no price, or a price of zero or below
             stale     the last close is more than 2 business days old (a halted, delisted or mis-mapped line)
             jump      a one-day move bigger than both 10% and four times the name's typical daily move (its 20-day
                       standard deviation) — a split not yet applied, a bad print, a currency or unit slip
  outcomes   accepted     compliance (the risk role) confirms the price with a note (e.g. a genuine earnings move)
             overridden   someone proposes a price with its source and reason; a different person with the risk role
                          approves it, and that day's NAV is corrected by the position's change in value
                          (market value × (override ÷ price used − 1)); the NAV as first recorded is kept
  effect     the factsheet for a month can't be issued while the NAV it rests on has open exceptions
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import math
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional

JUMP_FLOOR = 0.10
JUMP_SIGMAS = 4.0
STALE_BDAYS = 2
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
            CREATE TABLE IF NOT EXISTS pricing_exceptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL,
                detail TEXT NOT NULL, price_used REAL, market_value REAL, status TEXT NOT NULL, found_at TEXT NOT NULL,
                proposed_price REAL, source TEXT, reason TEXT, proposed_by TEXT, proposed_at TEXT,
                decided_by TEXT, decided_at TEXT, note TEXT, nav_adjustment REAL, UNIQUE (date, symbol, kind));
            CREATE TABLE IF NOT EXISTS nav_adjustments (
                id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, exception_id INTEGER NOT NULL,
                nav_before REAL NOT NULL, nav_after REAL NOT NULL, at TEXT NOT NULL, by TEXT NOT NULL);
            """)
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def business_days_between(a: date, b: date) -> int:
    """Weekdays after `a` up to and including `b`."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        n += d.weekday() < 5
    return n


def check(positions: List[Dict[str, Any]], closes_fn: Callable[[str], List[float]], last_date_fn: Callable[[str], Optional[str]],
          today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Exceptions for the day's positions (pure apart from the two lookups)."""
    today = today or date.today()
    out: List[Dict[str, Any]] = []
    merged: Dict[str, Dict[str, Any]] = {}             # one row per symbol, whatever the books
    for p in positions:
        sym = str(p.get("symbol") or "").upper()
        m = merged.setdefault(sym, {"symbol": sym, "quantity": 0.0, "current_price": p.get("current_price"), "market_value": None})
        m["quantity"] += float(p.get("quantity") or 0)
        if isinstance(p.get("market_value"), (int, float)):
            m["market_value"] = (m["market_value"] or 0.0) + float(p["market_value"])
    for p in merged.values():
        sym = str(p.get("symbol") or "").upper()
        if not sym or not float(p.get("quantity") or 0):
            continue
        px = p.get("current_price")
        mv = p.get("market_value")
        base = {"symbol": sym, "price_used": px, "market_value": mv}
        if px is None or not isinstance(px, (int, float)) or px <= 0 or (isinstance(px, float) and math.isnan(px)):
            out.append({**base, "kind": "missing", "detail": "no usable price — the position is valued at nothing or at cost"})
            continue
        last = last_date_fn(sym)
        if last:
            age = business_days_between(date.fromisoformat(last[:10]), today)
            if age > STALE_BDAYS:
                out.append({**base, "kind": "stale", "detail": f"last close {last[:10]}, {age} business days old"})
        closes = [c for c in (closes_fn(sym) or []) if c]
        if len(closes) >= 22:
            rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 21, len(closes) - 1)]
            mu = sum(rets) / len(rets)
            sd = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1))
            move = closes[-1] / closes[-2] - 1
            limit = max(JUMP_FLOOR, JUMP_SIGMAS * sd)
            if abs(move) > limit:
                out.append({**base, "kind": "jump", "detail": f"{move * 100:+.1f}% in a day (limit {limit * 100:.1f}%: "
                                                               f"the larger of 10% and 4× its usual {sd * 100:.1f}%)"})
    return out


def record(day: str, found: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Store the day's exceptions (a re-run keeps decisions already made)."""
    with _conn() as c:
        for e in found:
            c.execute("""INSERT OR IGNORE INTO pricing_exceptions (date, symbol, kind, detail, price_used, market_value, status, found_at)
                         VALUES (?,?,?,?,?,?, 'open', ?)""", (day, e["symbol"], e["kind"], e["detail"], e["price_used"], e["market_value"], _now()))
    return listing(day)


def listing(day: Optional[str] = None, open_only: bool = False) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM pricing_exceptions WHERE 1=1", []
    if day:
        q += " AND date = ?"
        a.append(day)
    if open_only:
        q += " AND status IN ('open', 'proposed')"
    with _conn() as c:
        return [dict(r) for r in c.execute(q + " ORDER BY date DESC, id", a)]


def open_on_or_before(day: str) -> List[Dict[str, Any]]:
    """Open exceptions on the last NAV date on or before `day` (what a month-end figure rests on)."""
    from api import fund_store
    nav_days = [r["date"] for r in fund_store.nav_history() if r["date"] <= day]
    if not nav_days:
        return []
    return listing(nav_days[-1], open_only=True)


def _get(c, eid: int) -> sqlite3.Row:
    r = c.execute("SELECT * FROM pricing_exceptions WHERE id = ?", (eid,)).fetchone()
    if not r:
        raise LookupError("exception not found")
    return r


def accept(eid: int, by: str, note: str) -> Dict[str, Any]:
    """Compliance confirms the price stands (with the reason)."""
    if len((note or "").strip()) < 5:
        raise ValueError("say why the price is right (e.g. 'earnings, confirmed on the exchange')")
    with _conn() as c:
        r = _get(c, eid)
        if r["status"] not in ("open", "proposed"):
            raise ValueError(f"the exception is {r['status']}")
        c.execute("UPDATE pricing_exceptions SET status = 'accepted', decided_by = ?, decided_at = ?, note = ? WHERE id = ?",
                  (by, _now(), note.strip()[:1000], eid))
        return dict(_get(c, eid))


def propose(eid: int, price: float, source: str, reason: str, by: str) -> Dict[str, Any]:
    if not price or price <= 0:
        raise ValueError("the override price must be positive")
    if len((source or "").strip()) < 3 or len((reason or "").strip()) < 5:
        raise ValueError("give the price's source and the reason for the override")
    with _conn() as c:
        r = _get(c, eid)
        if r["status"] not in ("open", "proposed"):
            raise ValueError(f"the exception is {r['status']}")
        c.execute("""UPDATE pricing_exceptions SET status = 'proposed', proposed_price = ?, source = ?, reason = ?, proposed_by = ?,
                     proposed_at = ? WHERE id = ?""", (float(price), source.strip()[:300], reason.strip()[:1000], by, _now(), eid))
        return dict(_get(c, eid))


def approve(eid: int, by: str) -> Dict[str, Any]:
    """A second person approves the override; that day's NAV is corrected by the position's change in value (one
    transaction: the exception, the NAV row, the day's position rows and the adjustment record)."""
    from api import fund_store
    fund_store.init_db()                                # the NAV tables exist even before the first snapshot
    with _conn() as c:
        r = _get(c, eid)
        if r["status"] != "proposed":
            raise ValueError("there is no proposed override to approve")
        if by == r["proposed_by"]:
            raise PermissionError("four-eyes: the person who proposed the price can't approve it")
        adj = 0.0
        if r["market_value"] and r["price_used"] and r["price_used"] > 0:
            adj = float(r["market_value"]) * (float(r["proposed_price"]) / float(r["price_used"]) - 1)
        c.execute("UPDATE pricing_exceptions SET status = 'overridden', decided_by = ?, decided_at = ?, nav_adjustment = ? WHERE id = ?",
                  (by, _now(), round(adj, 2), eid))
        row = c.execute("SELECT nav FROM nav_history WHERE date = ?", (r["date"],)).fetchone() if adj else None
        if row:
            c.execute("UPDATE nav_history SET nav = ? WHERE date = ?", (row[0] + adj, r["date"]))
            ratio = float(r["proposed_price"]) / float(r["price_used"])        # each book's row, in proportion
            c.execute("UPDATE fund_position_snapshots SET price = ?, market_value = market_value * ? WHERE date = ? AND symbol = ?",
                      (r["proposed_price"], ratio, r["date"], r["symbol"]))
            c.execute("INSERT INTO nav_adjustments (date, exception_id, nav_before, nav_after, at, by) VALUES (?,?,?,?,?,?)",
                      (r["date"], eid, row[0], row[0] + adj, _now(), by))
        return dict(_get(c, eid))


def adjustments(day: Optional[str] = None) -> List[Dict[str, Any]]:
    with _conn() as c:
        q = "SELECT * FROM nav_adjustments" + (" WHERE date = ?" if day else "") + " ORDER BY id DESC"
        return [dict(r) for r in c.execute(q, (day,) if day else ())]
