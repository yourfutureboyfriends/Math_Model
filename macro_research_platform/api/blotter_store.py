"""
Trade blotter store — fills, and the order fields on the trade-idea workflow.

`book_fill` updates the positions table AND records the trade in ONE transaction, using
average-cost accounting (api/calculations/blotter.py), so positions and the blotter can't
disagree. Multiple position rows for the same (book, symbol) are consolidated into one.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from api.calculations.blotter import apply_fill
from api.portfolio_store import _conn, init_db as _init_positions, init_ideas_db

_ORDER_COLUMNS = {"side": "TEXT", "quantity": "REAL", "approved_by": "TEXT",
                  "approval_note": "TEXT", "executed_trade_id": "INTEGER",
                  # what the order was based on (trade lifecycle / TCA vs the pre-trade estimate)
                  "assessment_id": "INTEGER", "pitch_id": "INTEGER", "assessment_link": "TEXT",
                  "model_id": "INTEGER",
                  # order terms (api/oms): type, prices, time in force, session and optional bracket legs
                  "order_type": "TEXT", "limit_price": "REAL", "stop_price": "REAL", "tif": "TEXT",
                  "session": "TEXT", "take_profit": "REAL", "stop_loss": "REAL",
                  # research → OMS hand-off: QNT-<deployment>-<inputs_asof>-<symbol> (unique; api/quant/oms_handoff.py)
                  "intent_id": "TEXT"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_init_lock = __import__("threading").Lock()
_initialized: set = set()          # database paths already migrated in this process


def init_db() -> None:
    """Idempotent and safe under concurrency: the check-then-ALTER migration used to race
    when two requests initialised at once ("duplicate column name")."""
    from api.portfolio_store import _db_path
    key = str(_db_path())
    if key in _initialized:
        return
    with _init_lock:
        if key in _initialized:
            return
        _init_db_locked()
        _initialized.add(key)


def _init_db_locked() -> None:
    import sqlite3 as _sqlite3
    _init_positions()
    init_ideas_db()
    with _conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                book TEXT NOT NULL,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                quantity REAL NOT NULL,
                price REAL NOT NULL,
                commission REAL DEFAULT 0,
                realized_pnl REAL DEFAULT 0,
                position_after REAL,
                avg_cost_after REAL,
                idea_id INTEGER,
                source TEXT,
                user TEXT
            )
            """
        )
        tcols = {r["name"] for r in conn.execute("PRAGMA table_info(trades)")}
        for col, typ in (("currency", "TEXT"), ("usd_per_unit", "REAL"), ("base_currency", "TEXT"),
                         ("base_per_usd", "REAL"), ("est_cost_bps", "REAL"), ("taxes", "REAL"), ("reference_price", "REAL"),
                         ("reversal_of", "INTEGER")):
            if col not in tcols:
                try:
                    conn.execute(f"ALTER TABLE trades ADD COLUMN {col} {typ}")
                except _sqlite3.OperationalError as e:
                    if "duplicate column" not in str(e):
                        raise
        existing = {r["name"] for r in conn.execute("PRAGMA table_info(pm_trade_ideas)")}
        for col, typ in _ORDER_COLUMNS.items():
            if col not in existing:
                try:
                    conn.execute(f"ALTER TABLE pm_trade_ideas ADD COLUMN {col} {typ}")
                except _sqlite3.OperationalError as e:   # another process added it first
                    if "duplicate column" not in str(e):
                        raise
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_ideas_intent ON pm_trade_ideas(intent_id) "
                     "WHERE intent_id IS NOT NULL")
        conn.commit()


def idea_by_intent(intent_id: str) -> Optional[Dict[str, Any]]:
    """The trade idea created for a research hand-off intent, or None."""
    init_db()
    with _conn() as conn:
        r = conn.execute("SELECT id FROM pm_trade_ideas WHERE intent_id = ?", (intent_id,)).fetchone()
    return get_idea(int(r["id"])) if r else None


def book_fill(book: str, symbol: str, signed_qty: float, price: float, commission: float,
              user: str, source: str = "simulated", idea_id: Optional[int] = None,
              asset_class: Optional[str] = None, fx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Apply a fill to the book and record it, in one transaction. Returns the trade row.

    fx: {currency, usd_per_unit, base_currency, base_per_usd, est_cost_bps, taxes, reference_price} — the fill's
    currency and rates (amounts on the row stay in the listing's currency; totals convert with them)."""
    init_db()
    with _conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = book_fill_in(conn, book, symbol, signed_qty, price, commission, user, source, idea_id, asset_class, fx)
        conn.commit()
    return row


def _write_position(conn, rows, book: str, symbol: str, new_qty: float, new_avg: float, cost_rate,
                    cost_known: int, asset_class: Optional[str]) -> None:
    """Write the consolidated (book, symbol) position IN PLACE: the first row keeps its id and every identity column
    (broker contract id, account, exchange, currency, price unit, entry date); duplicate rows are folded into it; a
    flat position is deleted. Re-inserting a fresh row on each fill would drop identity columns it doesn't name."""
    if rows and abs(new_qty) > 1e-12:
        keep_id = rows[0]["id"]
        if len(rows) > 1:
            conn.execute(f"DELETE FROM positions WHERE id IN ({','.join('?' * (len(rows) - 1))})", [r["id"] for r in rows[1:]])
        conn.execute("UPDATE positions SET quantity = ?, avg_cost = ?, updated_at = ?, cost_usd_per_unit = ?, "
                     "cost_basis_known = ? WHERE id = ?", (new_qty, round(new_avg, 6), _now(), cost_rate, cost_known, keep_id))
    elif rows:
        conn.execute("DELETE FROM positions WHERE book = ? AND UPPER(symbol) = ?", (book, symbol))
    elif abs(new_qty) > 1e-12:
        conn.execute(
            "INSERT INTO positions (symbol, asset_class, quantity, avg_cost, entry_date, book, created_at, updated_at, "
            "cost_usd_per_unit, cost_basis_known) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (symbol, asset_class or "Equity", new_qty, round(new_avg, 6), datetime.now().date().isoformat(), book,
             _now(), _now(), cost_rate, cost_known))


def book_fill_in(conn, book: str, symbol: str, signed_qty: float, price: float, commission: float,
                 user: str, source: str = "simulated", idea_id: Optional[int] = None,
                 asset_class: Optional[str] = None, fx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """book_fill inside a transaction the caller owns (it neither begins nor commits), so the order management
    system can record an execution, its ledger effect and the order's state change atomically."""
    symbol = symbol.strip().upper()
    side = "BUY" if signed_qty > 0 else "SELL"
    rows = conn.execute("SELECT * FROM positions WHERE book = ? AND UPPER(symbol) = ?",
                        (book, symbol)).fetchall()
    qty = sum(float(r["quantity"]) for r in rows)
    avg = (sum(float(r["quantity"]) * float(r["avg_cost"]) for r in rows) / qty) if qty else 0.0
    new_qty, new_avg, realized = apply_fill(qty, avg, signed_qty, price)

    keep = dict(rows[0]) if rows else {}
    fx = fx or {}
    # USD-per-unit at cost: weighted over additions; unchanged when reducing; reset when the position flips
    old_rate = keep.get("cost_usd_per_unit")
    fill_rate = fx.get("usd_per_unit")
    if qty == 0 or (qty > 0) != (new_qty > 0):
        cost_rate = fill_rate
    elif abs(new_qty) > abs(qty) and fill_rate and old_rate:
        cost_rate = (abs(qty) * old_rate + abs(signed_qty) * fill_rate) / abs(new_qty)
    else:
        cost_rate = old_rate or fill_rate
    flipped = qty == 0 or (qty > 0) != (new_qty > 0)
    # an unknown cost basis stays unknown while the position is only added to / reduced; a fresh or flipped one is known
    known = 1 if flipped or keep.get("cost_basis_known") is None else int(keep.get("cost_basis_known"))
    _write_position(conn, rows, book, symbol, new_qty, new_avg, cost_rate, known, asset_class)
    cur = conn.execute(
        "INSERT INTO trades (ts, book, symbol, side, quantity, price, commission, realized_pnl, "
        "position_after, avg_cost_after, idea_id, source, user, currency, usd_per_unit, base_currency, "
        "base_per_usd, est_cost_bps, taxes, reference_price) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fx.get("ts") or _now(), book, symbol, side, abs(signed_qty), price, commission, round(realized, 2),
         new_qty, round(new_avg, 6), idea_id, source, user, fx.get("currency"), fill_rate,
         fx.get("base_currency"), fx.get("base_per_usd"), fx.get("est_cost_bps"), fx.get("taxes"),
         fx.get("reference_price")))
    trade_id = cur.lastrowid
    if idea_id is not None:
        # the order's first fill stays its executed_trade_id (later partial fills are linked through oms_executions)
        conn.execute("UPDATE pm_trade_ideas SET executed_trade_id = COALESCE(executed_trade_id, ?) WHERE id = ?",
                     (trade_id, idea_id))
    if os.environ.get("POST_CASH_ON_FILL") == "1":
        try:
            from api import multi_asset_accounting as maa
            ccy = str(fx.get("currency") or "USD").upper()
            mult = float(fx.get("multiplier") or 1.0)
            ac = (asset_class or keep.get("asset_class") or "Equity").lower()
            # Futures settle MTM via daily variation margin, not full notional on fill; only fees hit cash immediately
            notional_cash = 0.0 if ac == "future" else -float(signed_qty) * float(price) * mult
            cash_delta = notional_cash - abs(float(commission or 0.0)) - abs(float(fx.get("taxes") or 0.0))
            maa.post_cash_in(conn, ccy, cash_delta)
        except Exception:
            pass
    row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    return dict(row)


def _signed(t: Dict[str, Any]) -> float:
    return float(t["quantity"]) * (1 if t["side"] == "BUY" else -1)


def _state_before(t: Dict[str, Any]) -> tuple:
    """(qty, avg_cost) of the position just before trade row `t`, from the row's own after-state."""
    s, p = _signed(t), float(t["price"])
    qa, aa, r = float(t["position_after"] or 0), float(t["avg_cost_after"] or 0), float(t["realized_pnl"] or 0)
    qb = qa - s
    if abs(qb) < 1e-12:
        return 0.0, 0.0
    if (qb > 0) == (s > 0):                                   # the fill added to the position
        return qb, (qa * aa - s * p) / qb
    if abs(qa) > 1e-12 and (qa > 0) == (qb > 0):              # partial close: average cost unchanged
        return qb, aa
    closed = min(abs(qb), abs(s))                             # closed out (or flipped): recover it from the realised P&L
    return qb, p - r / (closed * (1 if qb > 0 else -1))


def reverse_fill_in(conn, trade_id: int, user: str, source: str) -> Dict[str, Any]:
    """Reverse blotter trade `trade_id` (a busted execution) inside the caller's transaction.

    The position is REPLAYED: start from the state just before the busted fill and re-apply every later effective fill
    of the same book and symbol (earlier busts excluded). The result replaces the position, and one explicit reversal row
    is written — opposite side, the original's quantity and price, minus its commission and taxes, and realised P&L equal
    to (replayed realised − realised recorded since the busted fill), with `reversal_of` pointing at the original.
    History is not rewritten; the books end exactly as if the busted fill had never happened, even when later fills,
    fees and partial closes exist. Position rows edited by hand after the fill are not visible to the replay."""
    from api.calculations.blotter import apply_fill
    t = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    if not t:
        raise ValueError("trade not found")
    t = dict(t)
    if t.get("reversal_of") is not None:
        raise ValueError("a reversal row can't be busted")
    if conn.execute("SELECT 1 FROM trades WHERE reversal_of = ?", (trade_id,)).fetchone():
        raise ValueError("trade already reversed")
    book, symbol = t["book"], str(t["symbol"]).upper()
    seg = [dict(r) for r in conn.execute("SELECT * FROM trades WHERE book = ? AND UPPER(symbol) = ? AND id > ? ORDER BY id",
                                         (book, symbol, trade_id))]
    reversed_ids = {r["reversal_of"] for r in seg if r.get("reversal_of") is not None}
    reversed_ids |= {r["reversal_of"] for r in conn.execute(
        "SELECT reversal_of FROM trades WHERE reversal_of IS NOT NULL AND book = ? AND UPPER(symbol) = ?", (book, symbol))}
    if any(r["reversal_of"] < trade_id for r in seg if r.get("reversal_of") is not None):
        # an EARLIER fill was busted after this one was booked: this row's recorded state is pre-correction, so the replay
        # would start from a wrong base. Refused rather than computed wrongly.
        raise ValueError("an earlier fill of this position was busted after this one was booked: reverse the later fills "
                         "first (or rebuild the position)")
    q, a = _state_before(t)
    replayed_realized = 0.0
    for x in seg:
        if x.get("reversal_of") is not None or x["id"] in reversed_ids:
            continue
        q, a, r = apply_fill(q, a, _signed(x), float(x["price"]))
        replayed_realized += r
    recorded = float(t["realized_pnl"] or 0) + sum(float(x["realized_pnl"] or 0) for x in seg)
    delta = replayed_realized - recorded
    rows = conn.execute("SELECT * FROM positions WHERE book = ? AND UPPER(symbol) = ?", (book, symbol)).fetchall()
    keep = dict(rows[0]) if rows else {}
    _write_position(conn, rows, book, symbol, q, a, keep.get("cost_usd_per_unit") or t.get("usd_per_unit"),
                    int(keep["cost_basis_known"]) if keep.get("cost_basis_known") is not None else 1, keep.get("asset_class"))
    cur = conn.execute(
        "INSERT INTO trades (ts, book, symbol, side, quantity, price, commission, realized_pnl, position_after, "
        "avg_cost_after, idea_id, source, user, currency, usd_per_unit, base_currency, base_per_usd, est_cost_bps, taxes, "
        "reference_price, reversal_of) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (_now(), book, symbol, "SELL" if _signed(t) > 0 else "BUY", float(t["quantity"]), float(t["price"]),
         -float(t["commission"] or 0), round(delta, 6), q, round(a, 6), None, source, user,
         t.get("currency"), t.get("usd_per_unit"), t.get("base_currency"), t.get("base_per_usd"), None,
         -float(t["taxes"] or 0) if t.get("taxes") is not None else None, t.get("reference_price"), trade_id))
    return dict(conn.execute("SELECT * FROM trades WHERE id = ?", (cur.lastrowid,)).fetchone())


def list_trades(limit: Optional[int] = None, book: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fills from the blotter, newest first, optionally for one book."""
    init_db()
    q, args = "SELECT * FROM trades", []
    if book:
        q += " WHERE book = ?"
        args.append(book)
    q += " ORDER BY id DESC"
    if limit:
        q += f" LIMIT {int(limit)}"
    with _conn() as conn:
        return [dict(r) for r in conn.execute(q, args)]


def set_order_fields(idea_id: int, **fields) -> None:
    """Update order columns on a trade idea (unknown fields are ignored)."""
    init_db()
    cols = {k: v for k, v in fields.items() if k in _ORDER_COLUMNS}
    if not cols:
        return
    with _conn() as conn:
        conn.execute(f"UPDATE pm_trade_ideas SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                     [*cols.values(), idea_id])
        conn.commit()


def get_idea(idea_id: int) -> Optional[Dict[str, Any]]:
    """One trade idea / order by id with its decoded history, or None."""
    init_db()
    with _conn() as conn:
        r = conn.execute("SELECT * FROM pm_trade_ideas WHERE id = ?", (idea_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    try:
        d["state_history"] = json.loads(d.get("state_history") or "[]")
    except ValueError:
        d["state_history"] = []
    return d
