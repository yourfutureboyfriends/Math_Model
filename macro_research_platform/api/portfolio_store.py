"""
Portfolio positions store — SQLite persistence for held positions.

Pure persistence: create/read/update/delete position records across one or more
"books" (e.g. Macro, Equity L/S). Market values / P&L are computed at read time from
live prices in the API layer, not stored, so they never go stale in the DB.
"""
from __future__ import annotations

import sqlite3
from api.core.app_db import connect as connect_db
import logging
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)

_COLUMNS = ["symbol", "asset_class", "quantity", "avg_cost", "entry_date", "book", "strategy_bucket",
            "cost_usd_per_unit", "multiplier", "instrument_meta"]


def _db_path() -> str:
    """The current fund's database (api/funds.py: each fund keeps its own positions, orders, NAV, settings, pitches
    and audit log; the original database is the 'main' fund)."""
    from api import funds
    return funds.db_path()


def _conn() -> sqlite3.Connection:
    conn = connect_db(_db_path(), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the positions table in the current fund's database."""
    with _conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                asset_class TEXT DEFAULT 'Equity',
                quantity REAL NOT NULL,
                avg_cost REAL NOT NULL,
                entry_date TEXT,
                book TEXT DEFAULT 'Macro',
                strategy_bucket TEXT,
                created_at TEXT,
                updated_at TEXT,
                entry_date_assumed INTEGER DEFAULT 0
            )
            """
        )
        # USD per unit of the quote currency at cost (weighted over fills): cost basis in any base currency
        cols = {r[1] for r in conn.execute("PRAGMA table_info(positions)")}
        if "cost_usd_per_unit" not in cols:
            try:
                conn.execute("ALTER TABLE positions ADD COLUMN cost_usd_per_unit REAL")
            except Exception as e:                                             # another process added it first
                if "duplicate column" not in str(e):
                    raise
        # 1 when entry_date was not supplied and was stamped with the load date. Pre-existing rows default to 0,
        # so a date fabricated before this column existed is indistinguishable from a real one.
        # broker contract identity (account-scoped): conid, account, listing exchange, contract currency, and the unit
        # avg_cost is stored in (e.g. GBp) — written by a broker import or an explicit, validated mapping
        for col, typ in (("cost_basis_known", "INTEGER DEFAULT 1"), ("broker_contract_id", "TEXT"), ("broker_account", "TEXT"),
                         ("contract_exchange", "TEXT"), ("contract_currency", "TEXT"), ("price_unit", "TEXT"),
                         ("multiplier", "REAL DEFAULT 1.0"), ("instrument_meta", "TEXT")):
            if col not in cols:
                try:
                    conn.execute(f"ALTER TABLE positions ADD COLUMN {col} {typ}")
                except Exception as e:
                    if "duplicate column" not in str(e):
                        raise
        if "entry_date_assumed" not in cols:
            try:
                conn.execute("ALTER TABLE positions ADD COLUMN entry_date_assumed INTEGER DEFAULT 0")
            except Exception as e:
                if "duplicate column" not in str(e):
                    raise
        conn.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(data: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for c in _COLUMNS:
        if c in data and data[c] is not None:
            out[c] = data[c]
    if "symbol" in out:
        out["symbol"] = str(out["symbol"]).strip().upper()
    for num in ("quantity", "avg_cost", "multiplier"):
        if num in out:
            out[num] = float(out[num])
    if "instrument_meta" in out and isinstance(out["instrument_meta"], dict):
        import json as _j
        out["instrument_meta"] = _j.dumps(out["instrument_meta"])
    return out


def _hydrate(row) -> Dict[str, Any]:
    d = dict(row)
    if d.get("multiplier") is None:
        d["multiplier"] = 1.0
    raw_meta = d.get("instrument_meta")
    if isinstance(raw_meta, str) and raw_meta.strip():
        import json as _j
        try:
            d["instrument_meta"] = _j.loads(raw_meta)
        except Exception:
            pass
    return d


def list_positions(book: Optional[str] = None) -> List[Dict[str, Any]]:
    """Positions, optionally for one book."""
    init_db()
    with _conn() as conn:
        if book and book.lower() not in ("firm", "all"):
            rows = conn.execute("SELECT * FROM positions WHERE book = ? ORDER BY id", (book,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM positions ORDER BY id").fetchall()
    return [_hydrate(r) for r in rows]


def add_position(data: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and add a position.

    Raises:
        ValueError: invalid fields.
    """
    init_db()
    d = _clean(data)
    if not d.get("symbol") or "quantity" not in d or "avg_cost" not in d:
        raise ValueError("symbol, quantity and avg_cost are required")
    d.setdefault("asset_class", "Equity")
    d.setdefault("book", "Macro")
    # A position loaded without an opening date still needs one, so it gets the load date — but flagged, since
    # that date cannot show the position predates anything (a split's ex-date, a long-term holding period).
    assumed = 0 if str(d.get("entry_date") or "").strip() else 1
    d.setdefault("entry_date", datetime.now(timezone.utc).date().isoformat())
    now = _now()
    cols = list(d.keys()) + ["created_at", "updated_at", "entry_date_assumed"]
    vals = list(d.values()) + [now, now, assumed]
    placeholders = ",".join("?" for _ in cols)
    with _conn() as conn:
        cur = conn.execute(f"INSERT INTO positions ({','.join(cols)}) VALUES ({placeholders})", vals)
        conn.commit()
        row = conn.execute("SELECT * FROM positions WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _hydrate(row)


def add_positions_bulk(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Add several positions; returns how many were added and the errors by row."""
    added, errors = 0, []
    for i, item in enumerate(items):
        try:
            add_position(item)
            added += 1
        except Exception as e:
            errors.append({"row": i, "error": str(e)[:120]})
    return {"added": added, "errors": errors}


def update_position(pos_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Change a position's fields; None when it doesn't exist."""
    init_db()
    d = _clean(data)
    if not d:
        return get_position(pos_id)
    d["updated_at"] = _now()
    if str(d.get("entry_date") or "").strip():
        d["entry_date_assumed"] = 0                    # a real opening date supersedes the stamped one
    sets = ",".join(f"{k} = ?" for k in d)
    with _conn() as conn:
        conn.execute(f"UPDATE positions SET {sets} WHERE id = ?", list(d.values()) + [pos_id])
        conn.commit()
    return get_position(pos_id)


def get_position(pos_id: int) -> Optional[Dict[str, Any]]:
    """One position, or None."""
    with _conn() as conn:
        row = conn.execute("SELECT * FROM positions WHERE id = ?", (pos_id,)).fetchone()
    return _hydrate(row) if row else None


def delete_position(pos_id: int) -> bool:
    """Delete a position; False when it doesn't exist."""
    init_db()
    with _conn() as conn:
        cur = conn.execute("DELETE FROM positions WHERE id = ?", (pos_id,))
        conn.commit()
        return cur.rowcount > 0


def list_books() -> List[str]:
    """The names of the books that hold positions."""
    init_db()
    with _conn() as conn:
        rows = conn.execute("SELECT DISTINCT book FROM positions ORDER BY book").fetchall()
    return [r["book"] for r in rows if r["book"]]


# ─────────────────────────────────────────────────────────────────────────────
# Trade ideas — lifecycle-tracked suggestions (Phase 6)
# ─────────────────────────────────────────────────────────────────────────────
import json as _json

IDEA_STATES = ["Proposed", "Under Review", "Approved", "Executed", "Closed", "Rejected"]
# an order ticket that has ended: Executed (filled), Closed (cancelled / expired with nothing filled, or a closed
# idea), Rejected (refused by risk or the PM, with the reason in its history)
FINAL_ORDER_STATES = ("Executed", "Closed", "Rejected")
_relabelled: set = set()


def init_ideas_db() -> None:
    """Create the trade-ideas table in the current fund's database."""
    with _conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pm_trade_ideas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                direction TEXT DEFAULT 'LONG',
                thesis TEXT,
                conviction TEXT DEFAULT 'MEDIUM',
                state TEXT DEFAULT 'Proposed',
                rationale TEXT,
                suggested_size REAL,
                book TEXT DEFAULT 'Macro',
                created_by TEXT,
                created_at TEXT,
                updated_at TEXT,
                state_history TEXT
            )
            """
        )
        # Rejections used to be recorded as "Closed" with a "Rejected: <reason>" note: give them their own state
        # (once per database; the history is left as it was)
        path = _db_path()
        if path not in _relabelled:
            conn.execute("""UPDATE pm_trade_ideas SET state = 'Rejected' WHERE state = 'Closed'
                            AND state_history LIKE '%"state": "Closed"%"note": "Rejected: %'""")
            _relabelled.add(path)
        conn.commit()


def list_trade_ideas(state: Optional[str] = None) -> List[Dict[str, Any]]:
    """Trade ideas, optionally in one state."""
    init_ideas_db()
    with _conn() as conn:
        if state:
            rows = conn.execute("SELECT * FROM pm_trade_ideas WHERE state = ? ORDER BY id DESC", (state,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM pm_trade_ideas ORDER BY id DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["state_history"] = _json.loads(d.get("state_history") or "[]")
        except Exception:
            d["state_history"] = []
        out.append(d)
    return out


def add_trade_idea(data: Dict[str, Any], user: str = "system") -> Dict[str, Any]:
    """Add a trade idea in its first state."""
    init_ideas_db()
    symbol = str(data.get("symbol", "")).strip().upper()
    if not symbol:
        raise ValueError("symbol is required")
    direction = str(data.get("direction", "LONG")).upper()
    dup = None
    if data.get("side") is None and data.get("quantity") is None and not data.get("allow_duplicate"):
        # the same open idea twice (a double click) is one idea — orders (side + quantity) are never merged
        with _conn() as conn:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(pm_trade_ideas)")}
            order_filter = " AND side IS NULL AND quantity IS NULL" if {"side", "quantity"} <= cols else ""
            dup = conn.execute("SELECT * FROM pm_trade_ideas WHERE symbol = ? AND direction = ? AND state IN "
                               "('Proposed', 'Under Review', 'Approved')" + order_filter + " ORDER BY id DESC LIMIT 1",
                               (symbol, direction)).fetchone()
    if dup is not None:
        d = dict(dup); d["state_history"] = _json.loads(d["state_history"] or "[]"); d["duplicate"] = True
        return d
    now = _now()
    hist = [{"state": "Proposed", "at": now, "by": user}]
    row = {
        "symbol": symbol,
        "direction": direction,
        "thesis": data.get("thesis"),
        "conviction": str(data.get("conviction", "MEDIUM")).upper(),
        "state": "Proposed",
        "rationale": data.get("rationale"),
        "suggested_size": float(data["suggested_size"]) if data.get("suggested_size") is not None else None,
        "book": data.get("book", "Macro"),
        "created_by": user,
        "created_at": now, "updated_at": now,
        "state_history": _json.dumps(hist),
    }
    cols = list(row.keys())
    with _conn() as conn:
        cur = conn.execute(f"INSERT INTO pm_trade_ideas ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                           list(row.values()))
        conn.commit()
        r = conn.execute("SELECT * FROM pm_trade_ideas WHERE id = ?", (cur.lastrowid,)).fetchone()
    d = dict(r); d["state_history"] = _json.loads(d["state_history"])
    return d


def transition_trade_idea(idea_id: int, new_state: str, user: str = "system",
                          note: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Move a trade idea to a new state, appending to its history; None when it doesn't exist.

    Raises:
        ValueError: unknown state.
    """
    if new_state not in IDEA_STATES:
        raise ValueError(f"invalid state '{new_state}'")
    init_ideas_db()
    with _conn() as conn:
        r = conn.execute("SELECT * FROM pm_trade_ideas WHERE id = ?", (idea_id,)).fetchone()
        if not r:
            return None
        try:
            hist = _json.loads(r["state_history"] or "[]")
        except Exception:
            hist = []
        hist.append({"state": new_state, "at": _now(), "by": user, "note": note})
        conn.execute("UPDATE pm_trade_ideas SET state = ?, updated_at = ?, state_history = ? WHERE id = ?",
                     (new_state, _now(), _json.dumps(hist), idea_id))
        conn.commit()
        r2 = conn.execute("SELECT * FROM pm_trade_ideas WHERE id = ?", (idea_id,)).fetchone()
    d = dict(r2); d["state_history"] = _json.loads(d["state_history"])
    return d


def delete_trade_idea(idea_id: int) -> bool:
    """Delete a trade idea; False when it doesn't exist."""
    init_ideas_db()
    with _conn() as conn:
        cur = conn.execute("DELETE FROM pm_trade_ideas WHERE id = ?", (idea_id,))
        conn.commit()
        return cur.rowcount > 0
