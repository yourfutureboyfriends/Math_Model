"""
Per-user tools for the Markets mode (application DB, own tables):

  * watchlists  [W]     named lists of any instruments
  * alerts      [ALRT]  price above/below, daily move up/down — checked every 5 minutes by
                        the scheduler (and on demand); a triggered alert is shown in the
                        terminal until seen
  * journal     [JRNL]  trades and ideas with thesis, entry/exit and outcome; P&L computed
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)
_ready = False
_lock = threading.Lock()
ALERT_KINDS = {"above": "Price rises above", "below": "Price falls below", "change_up": "Day's gain exceeds %", "change_down": "Day's loss exceeds %",
               "field_above": "Field rises above", "field_below": "Field falls below", "field_changes": "Field changes",
               "news_mentions": "News headline mentions", "screen_entry": "Saved screen gains stocks",
               "watchlist_event": "Watchlist stock in an event feed"}
SYSTEM_KINDS = ("screen_entry", "watchlist_event")   # raised by the system (screener and event-feed rebuilds), never by hand
FIELD_KINDS = ("field_above", "field_below", "field_changes")
MAX_WATCHLISTS, MAX_SYMBOLS, MAX_ALERTS = 30, 200, 200


def _conn() -> sqlite3.Connection:
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init() -> None:
    """Create the watchlist, note, alert and journal tables once per process."""
    global _ready
    if _ready:
        return
    with _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS mkt_watchlists (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, name TEXT NOT NULL,
                symbols TEXT NOT NULL DEFAULT '[]', created_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS mkt_alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, symbol TEXT NOT NULL,
                kind TEXT NOT NULL, value REAL NOT NULL, note TEXT, active INTEGER NOT NULL DEFAULT 1, created_at TEXT,
                triggered_at TEXT, triggered_price REAL, seen INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS mkt_journal (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, date TEXT NOT NULL,
                symbol TEXT, side TEXT NOT NULL, quantity REAL, entry REAL, exit REAL, exit_date TEXT, thesis TEXT, outcome TEXT,
                tags TEXT, status TEXT NOT NULL DEFAULT 'open', created_at TEXT, updated_at TEXT);
        """)
        from api import alert_outbox
        alert_outbox.init(c)                              # outbox table exists before any trigger transaction
        c.execute("CREATE TABLE IF NOT EXISTS team_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT NOT NULL, "
                  "target TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT)")
        if "shared" not in {r[1] for r in c.execute("PRAGMA table_info(mkt_watchlists)")}:
            c.execute("ALTER TABLE mkt_watchlists ADD COLUMN shared INTEGER NOT NULL DEFAULT 0")
        cols = {r[1] for r in c.execute("PRAGMA table_info(mkt_alerts)")}
        for col in ("baseline TEXT", "triggered_text TEXT"):
            if col.split()[0] not in cols:
                c.execute(f"ALTER TABLE mkt_alerts ADD COLUMN {col}")
        jcols = {r[1] for r in c.execute("PRAGMA table_info(mkt_journal)")}
        for col in ("premortem TEXT", "stop REAL", "target REAL", "confidence INTEGER", "review_date TEXT"):
            if col.split()[0] not in jcols:
                c.execute(f"ALTER TABLE mkt_journal ADD COLUMN {col}")
    _ready = True


def _clean_symbols(symbols: List[str]) -> List[str]:
    from api.quant.data import clean_symbols
    ok, bad = clean_symbols(symbols)
    if bad:
        raise ValueError(f"Invalid symbol(s): {', '.join(bad[:5])}")
    return ok[:MAX_SYMBOLS]


# ── Watchlists ───────────────────────────────────────────────────────────────
def list_watchlists(owner: str) -> List[Dict[str, Any]]:
    """A user's watchlists."""
    init()
    with _conn() as c:
        rows = c.execute("SELECT * FROM mkt_watchlists WHERE owner = ? ORDER BY id", (owner,)).fetchall()
    out = [{**dict(r), "symbols": json.loads(r["symbols"]), "shared": bool(r["shared"])} for r in rows]
    if not out:                                   # a starter list so the screen is never empty
        out = [create_watchlist(owner, "My watchlist", ["SPY", "QQQ", "^VIX", "EURUSD=X", "GC=F", "BTC-USD"])]
    with _conn() as c:                            # colleagues' shared lists, read-only
        others = c.execute("SELECT * FROM mkt_watchlists WHERE owner != ? AND shared = 1 ORDER BY owner, id", (owner,)).fetchall()
    out += [{**dict(r), "symbols": json.loads(r["symbols"]), "shared": True, "read_only": True, "shared_by": r["owner"]}
            for r in others]
    return out


def create_watchlist(owner: str, name: str, symbols: List[str]) -> Dict[str, Any]:
    """Create a watchlist."""
    init()
    name = (name or "").strip()[:60] or "Watchlist"
    syms = _clean_symbols(symbols or [])
    with _conn() as c:
        if c.execute("SELECT COUNT(*) FROM mkt_watchlists WHERE owner = ?", (owner,)).fetchone()[0] >= MAX_WATCHLISTS:
            raise ValueError(f"At most {MAX_WATCHLISTS} watchlists.")
        cur = c.execute("INSERT INTO mkt_watchlists (owner, name, symbols, created_at, updated_at) VALUES (?,?,?,?,?)",
                        (owner, name, json.dumps(syms), _now(), _now()))
        wid = cur.lastrowid
    return {"id": wid, "owner": owner, "name": name, "symbols": syms}


def update_watchlist(owner: str, wid: int, name: Optional[str], symbols: Optional[List[str]],
                     shared: Optional[bool] = None) -> Dict[str, Any]:
    """Rename a watchlist or change its symbols."""
    init()
    with _conn() as c:
        r = c.execute("SELECT * FROM mkt_watchlists WHERE id = ? AND owner = ?", (wid, owner)).fetchone()
        if not r:
            raise LookupError("Watchlist not found.")
        new_name = (name.strip()[:60] if name is not None else r["name"]) or r["name"]
        syms = _clean_symbols(symbols) if symbols is not None else json.loads(r["symbols"])
        sh = int(bool(shared)) if shared is not None else r["shared"]
        c.execute("UPDATE mkt_watchlists SET name = ?, symbols = ?, shared = ?, updated_at = ? WHERE id = ?",
                  (new_name, json.dumps(syms), sh, _now(), wid))
    return {"id": wid, "owner": owner, "name": new_name, "symbols": syms, "shared": bool(sh)}


# ── Team notes: kept in the current fund's own database (api/team.py) ─────
MAX_NOTE = 2000


def list_notes(target: str, limit: int = 100) -> List[Dict[str, Any]]:
    """Notes on a panel or symbol in the current fund (threads flattened, newest thread first)."""
    from api import team
    return team.flat_list(target, limit)


def add_note(author: str, target: str, text: str) -> Dict[str, Any]:
    """Add a note in the current fund."""
    from api import team
    if len((text or "").strip()) > MAX_NOTE:
        raise ValueError(f"Notes are limited to {MAX_NOTE} characters.")
    if not (target or "").strip() or not (text or "").strip():
        raise ValueError("A note needs a target and text.")
    n = team.post(author, target, text)
    return {k: n[k] for k in ("id", "author", "target", "text", "created_at")}


def delete_note(author: str, nid: int) -> None:
    """Delete one of your notes (the record of who and when is kept)."""
    from api import team
    team.delete(author, nid)


def delete_watchlist(owner: str, wid: int) -> None:
    """Delete one of your watchlists."""
    init()
    with _conn() as c:
        if not c.execute("DELETE FROM mkt_watchlists WHERE id = ? AND owner = ?", (wid, owner)).rowcount:
            raise LookupError("Watchlist not found.")


QUOTE_SOURCE = "Yahoo Finance daily bars (today's bar is a delayed, in-progress price until the close)"
QUOTE_CACHE_SECONDS = 60


def quotes(symbols: List[str]) -> List[Dict[str, Any]]:
    """Last price, day change and a 1-month sparkline for many instruments in one download."""
    import pandas as pd
    import yfinance as yf
    from api.marketdata.core import _cached
    syms = _clean_symbols(symbols)            # same cap as a watchlist (MAX_SYMBOLS), so no row is left unquoted
    if not syms:
        return []

    def fetch():
        from datetime import datetime, timezone
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            df = yf.download(syms, period="1mo", interval="1d", auto_adjust=False, group_by="ticker", progress=False, threads=True)
        except Exception as e:
            raise RuntimeError(f"Quotes unavailable: {e}")
        out = []
        for s in syms:
            try:
                c = (df[s] if isinstance(df.columns, pd.MultiIndex) else df)["Close"].dropna()
            except Exception:
                c = pd.Series(dtype=float)
            if not s.endswith("-USD") and isinstance(c.index, pd.DatetimeIndex):   # weekend prints (junk on thin FX pairs); crypto trades 7 days
                c = c[c.index.dayofweek < 5]
            if len(c) == 0:
                out.append({"symbol": s, "price": None, "feed": None, "fetched_at": fetched_at})
                continue
            last, prev1 = float(c.iloc[-1]), (float(c.iloc[-2]) if len(c) > 1 else None)
            if s.endswith("=X"):                       # FX: previous close from the ECB fixing, level validated
                from api.marketdata.core import fx_last_prev
                if fx := fx_last_prev(s, c):
                    last, prev1 = fx[0], fx[1]
            # feed: a daily bar carries a date only (no trade time); fetched_at is when we asked the provider, which
            # with the cache can be up to QUOTE_CACHE_SECONDS before the response.
            out.append({"symbol": s, "price": last, "date": c.index[-1].strftime("%Y-%m-%d"), "source": QUOTE_SOURCE,
                        "feed": "daily_bar", "price_time": None, "fetched_at": fetched_at,
                        "change_1d": last / prev1 - 1 if prev1 else None,
                        "change_1m": float(c.iloc[-1] / c.iloc[0] - 1) if len(c) > 1 else None,
                        "spark": [round(float(x), 6) for x in c]})
        if out and all(r.get("price") is None for r in out):
            # Every symbol empty is a provider failure (Yahoo rate-limits with empty frames), not "no quotes": raise so
            # it is reported as unavailable (HTTP 503) and not cached as a valid empty answer.
            raise RuntimeError("Quotes unavailable: the provider returned no data for any symbol (it may be rate-limiting); "
                               "try again shortly")
        return out
    out = [dict(r) for r in _cached(f"quotes:{','.join(syms)}", QUOTE_CACHE_SECONDS, fetch)]
    live_at = None
    try:
        from api.marketdata.core import crypto_overlay
        from api.providers import crypto_live
        live_src = crypto_overlay(out)
        live_at = crypto_live.last_fetched_at()
    except Exception:
        live_src = None
    for r in out:                                   # say which rows are a live exchange price rather than the daily bar
        if r.get("live"):
            r["source"] = (live_src or "live exchange price") + "; the provider gives no trade time, so the time shown is when it was fetched"
            r["feed"] = "live_spot"
            r["price_time"] = live_at
            r["fetched_at"] = live_at or r.get("fetched_at")
            if live_at:
                r["date"] = live_at[:10]            # UTC date of the live fetch, not yesterday's bar
    return out


# ── Alerts ───────────────────────────────────────────────────────────────────
def list_alerts(owner: str) -> List[Dict[str, Any]]:
    """A user's alerts."""
    init()
    with _conn() as c:
        rows = c.execute("SELECT * FROM mkt_alerts WHERE owner = ? ORDER BY active DESC, id DESC", (owner,)).fetchall()
    from api.marketdata import field_alerts as fa
    return [{**dict(r), "label": ALERT_KINDS.get(r["kind"], r["kind"]),
             "value_text": fa.format_value(r["symbol"], r["value"]) if r["kind"] in ("field_above", "field_below") else None,
             "field_label": (fa.field_label(r["symbol"]) if r["kind"] in FIELD_KINDS else
                             f"News: “{r['symbol'][5:]}”" if r["kind"] == "news_mentions" else
                             "Fundamental screen" if r["kind"] == "screen_entry" else
                             "Event feeds" if r["kind"] == "watchlist_event" else None)} for r in rows]


def create_alert(owner: str, symbol: str, kind: str, value: float, note: Optional[str] = None) -> Dict[str, Any]:
    """Create an alert on a price, change, field or news keyword."""
    init()
    if kind not in ALERT_KINDS or kind in SYSTEM_KINDS:
        raise ValueError(f"kind must be one of {', '.join(k for k in ALERT_KINDS if k not in SYSTEM_KINDS)}")
    if kind in FIELD_KINDS or kind == "news_mentions":
        return _create_field_alert(owner, (symbol or "").strip(), kind, value, note)
    sym = _clean_symbols([symbol])[0] if symbol else None
    if not sym:
        raise ValueError("Symbol required.")
    if kind in ("change_up", "change_down") and not 0 < value <= 100:
        raise ValueError("Move threshold must be between 0 and 100%.")
    if kind in ("above", "below") and value <= 0:
        raise ValueError("Price level must be positive.")
    if kind in ("above", "below"):       # a level that's already met would fire on the next check
        try:
            px = next((x.get("price") for x in quotes([sym]) if x["symbol"] == sym), None)
        except Exception:
            px = None
        if px is not None and fires(kind, value, px, None):
            raise ValueError(f"{sym} is already {'at or above' if kind == 'above' else 'at or below'} {value:g} "
                             f"(last {px:,.4g}) — the alert would fire immediately.")
    with _conn() as c:
        if c.execute("SELECT COUNT(*) FROM mkt_alerts WHERE owner = ? AND active = 1", (owner,)).fetchone()[0] >= MAX_ALERTS:
            raise ValueError(f"At most {MAX_ALERTS} active alerts.")
        cur = c.execute("INSERT INTO mkt_alerts (owner, symbol, kind, value, note, created_at) VALUES (?,?,?,?,?,?)",
                        (owner, sym, kind, float(value), (note or "")[:200], _now()))
        aid = cur.lastrowid
    return next(a for a in list_alerts(owner) if a["id"] == aid)


def _create_field_alert(owner: str, field: str, kind: str, value: float, note: Optional[str]) -> Dict[str, Any]:
    from api.marketdata import field_alerts as fa
    baseline = None
    if kind == "news_mentions":
        if not 2 <= len(field) <= 60:
            raise ValueError("Give a keyword or phrase of 2–60 characters.")
        field, value, baseline = f"news:{field.lower()}", 0.0, _now()
    else:
        if not fa.valid_field(field):
            raise ValueError("Unknown field — pick one from the list, or use fred:SERIES_ID or fund:SYMBOL:metric "
                             "(a company in the fundamental screener and one of its metrics).")
        cur = fa.value(field)
        if kind == "field_changes":
            if cur is None:
                raise ValueError(f"{fa.field_label(field)} can't be read right now — try again shortly.")
            baseline, value = str(cur), 0.0
        else:
            if fa.field_type(field) != "number":
                raise ValueError(f"{fa.field_label(field)} is text — use 'Field changes'.")
            if cur is not None and ((kind == "field_above" and cur >= value) or (kind == "field_below" and cur <= value)):
                raise ValueError(f"{fa.field_label(field)} is already {fa.format_value(field, cur)} — the alert would fire immediately.")
    with _conn() as c:
        if c.execute("SELECT COUNT(*) FROM mkt_alerts WHERE owner = ? AND active = 1", (owner,)).fetchone()[0] >= MAX_ALERTS:
            raise ValueError(f"At most {MAX_ALERTS} active alerts.")
        cur_ = c.execute("INSERT INTO mkt_alerts (owner, symbol, kind, value, note, created_at, baseline) VALUES (?,?,?,?,?,?,?)",
                         (owner, field, kind, float(value), (note or "")[:200], _now(), baseline))
        aid = cur_.lastrowid
    return next(a for a in list_alerts(owner) if a["id"] == aid)


def _check_field_alert(a: Dict[str, Any], cache: Dict[str, Any]):
    """(fired, value, text) for one field / news alert."""
    from api.marketdata import field_alerts as fa
    f, kind = a["symbol"], a["kind"]
    if kind == "news_mentions":
        hits = fa.news_hits(f[5:], a.get("baseline") or a["created_at"])
        return (bool(hits), None, f"News: {hits[0]['title']} ({hits[0].get('source')})" if hits else None)
    if f not in cache:
        cache[f] = fa.value(f)
    v = cache[f]
    if v is None:
        return False, None, None
    label, fmt, ctx = fa.field_label(f), (lambda x: fa.format_value(f, x)), fa.context(f)
    if kind == "field_changes":
        return (str(v) != (a.get("baseline") or ""), v if isinstance(v, (int, float)) else None,
                f"{label} changed: {a.get('baseline')} → {v}{ctx}")
    if kind == "field_above" and v >= a["value"]:
        return True, v, f"{label} rose to {fmt(v)} (above {fmt(a['value'])}){ctx}"
    if kind == "field_below" and v <= a["value"]:
        return True, v, f"{label} fell to {fmt(v)} (below {fmt(a['value'])}){ctx}"
    return False, v, None


def delete_alert(owner: str, aid: int) -> None:
    """Delete one of your alerts."""
    init()
    with _conn() as c:
        if not c.execute("DELETE FROM mkt_alerts WHERE id = ? AND owner = ?", (aid, owner)).rowcount:
            raise LookupError("Alert not found.")


def mark_seen(owner: str) -> int:
    """Mark a user's triggered alerts as seen; returns how many."""
    init()
    with _conn() as c:
        return c.execute("UPDATE mkt_alerts SET seen = 1 WHERE owner = ? AND triggered_at IS NOT NULL AND seen = 0", (owner,)).rowcount


def triggered_unseen(owner: str) -> List[Dict[str, Any]]:
    """A user's triggered alerts not yet seen."""
    return [a for a in list_alerts(owner) if a["triggered_at"] and not a["seen"]]


def fires(kind: str, value: float, price: Optional[float], change: Optional[float]) -> bool:
    """Whether an alert of `kind` fires at this price / change (above, below, change up / down)."""
    if kind == "above":
        return price is not None and price >= value
    if kind == "below":
        return price is not None and price <= value
    if kind == "change_up":
        return change is not None and change * 100 >= value
    if kind == "change_down":
        return change is not None and -change * 100 >= value
    return False


def _outbox(c, a, text) -> None:
    from api import alert_outbox
    alert_outbox.enqueue(c, a["id"], a["owner"], f"Alert: {text}" + (f" — {a['note']}" if a.get("note") else ""))


def alert_deliveries(owner: str) -> Dict[str, Any]:
    """This user's external delivery record per alert, plus whether external delivery applies to them at all."""
    from api import alert_outbox
    init()
    with _conn() as c:
        rows = alert_outbox.for_owner(c, owner)
    return {"deliveries": rows, "policy": alert_outbox.permitted_channels(owner),
            "note": "Delivery is at-least-once: a destination may receive a repeat after a crash; each message carries its delivery id."}


def check_alerts() -> Dict[str, Any]:
    """Evaluate every active alert against the latest prices (all users)."""
    init()
    with _lock:
        with _conn() as c:
            active = [dict(r) for r in c.execute("SELECT * FROM mkt_alerts WHERE active = 1").fetchall()]
        if not active:
            return {"checked": 0, "triggered": 0}
        price_alerts = [a for a in active if a["kind"] in ("above", "below", "change_up", "change_down")]
        q = {x["symbol"]: x for x in quotes(sorted({a["symbol"] for a in price_alerts}))} if price_alerts else {}
        fired, delivered, cache = 0, [], {}
        with _conn() as c:
            for a in active:
                if a in price_alerts:
                    x = q.get(a["symbol"]) or {}
                    if fires(a["kind"], a["value"], x.get("price"), x.get("change_1d")):
                        text = f"{a['symbol']} {ALERT_KINDS[a['kind']].lower()} {a['value']:g} (last {x.get('price'):,.4g})"
                        c.execute("UPDATE mkt_alerts SET active = 0, triggered_at = ?, triggered_price = ?, triggered_text = ?, seen = 0 WHERE id = ?",
                                  (_now(), x.get("price"), text, a["id"]))
                        _outbox(c, a, text)                       # same transaction as the trigger
                        fired += 1
                        delivered.append((a, text))
                    continue
                try:
                    ok, v, text = _check_field_alert(a, cache)
                except Exception as e:
                    logger.debug("[alerts] field %s: %s", a["symbol"], e)
                    continue
                if ok:
                    c.execute("UPDATE mkt_alerts SET active = 0, triggered_at = ?, triggered_price = ?, triggered_text = ?, seen = 0 WHERE id = ?",
                              (_now(), v, text, a["id"]))
                    _outbox(c, a, text)
                    fired += 1
                    delivered.append((a, text))
        # External delivery happens after the trigger is committed, from the durable outbox (retried, leased).
        if delivered:
            try:
                from api import alert_outbox
                alert_outbox.dispatch(_conn)
            except Exception as e:                                # noqa: BLE001 — the alerts are already recorded
                logger.warning("[alerts] outbox dispatch failed: %s", type(e).__name__)
        if fired:
            logger.info("[alerts] %d alert(s) triggered", fired)
        return {"checked": len(active), "triggered": fired}


# ── Journal ──────────────────────────────────────────────────────────────────
SIDES = ("long", "short", "idea")
J_FIELDS = ("date", "symbol", "side", "quantity", "entry", "exit", "exit_date", "thesis", "outcome", "tags", "status",
            "premortem", "stop", "target", "confidence", "review_date")


def _journal_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    pnl = pct = None
    if d["entry"] and d["exit"] is not None and d["side"] in ("long", "short"):
        sign = 1 if d["side"] == "long" else -1
        pct = sign * (d["exit"] / d["entry"] - 1)
        pnl = sign * (d["exit"] - d["entry"]) * (d["quantity"] or 0) if d["quantity"] else None
    d["return_pct"], d["pnl"] = pct, pnl
    d["reward_risk"] = None
    if d.get("entry") and d.get("stop") and d.get("target") and d["side"] in ("long", "short"):
        risk, reward = abs(d["entry"] - d["stop"]), abs(d["target"] - d["entry"])
        d["reward_risk"] = reward / risk if risk else None
    d["review_due"] = bool(d["status"] == "open" and d.get("review_date") and d["review_date"] <= datetime.now().strftime("%Y-%m-%d"))
    d["tags"] = [t for t in (d["tags"] or "").split(",") if t]
    return d


def list_journal(owner: str) -> Dict[str, Any]:
    """A user's journal entries."""
    init()
    with _conn() as c:
        rows = [_journal_row(r) for r in c.execute("SELECT * FROM mkt_journal WHERE owner = ? ORDER BY date DESC, id DESC", (owner,)).fetchall()]
    closed = [r for r in rows if r["return_pct"] is not None]
    wins = [r for r in closed if r["return_pct"] > 0]
    stats = {"entries": len(rows), "closed": len(closed), "open": sum(1 for r in rows if r["status"] == "open"),
             "win_rate": len(wins) / len(closed) if closed else None,
             "avg_return": sum(r["return_pct"] for r in closed) / len(closed) if closed else None,
             "avg_win": sum(r["return_pct"] for r in wins) / len(wins) if wins else None,
             "avg_loss": (sum(r["return_pct"] for r in closed if r["return_pct"] <= 0) / max(1, len(closed) - len(wins))) if len(closed) > len(wins) else None,
             "total_pnl": sum(r["pnl"] for r in closed if r["pnl"] is not None) if any(r["pnl"] is not None for r in closed) else None,
             "reviews_due": sum(1 for r in rows if r["review_due"]),
             "with_premortem": sum(1 for r in rows if (r.get("premortem") or "").strip())}
    # calibration: do the trades you were more confident in actually win more often?
    calib = []
    for lvl in range(1, 6):
        g = [r for r in closed if r.get("confidence") == lvl]
        if g:
            calib.append({"confidence": lvl, "trades": len(g), "win_rate": sum(1 for r in g if r["return_pct"] > 0) / len(g),
                          "avg_return": sum(r["return_pct"] for r in g) / len(g)})
    stats["calibration"] = calib
    return {"entries": rows, "stats": stats}


def _validate_journal(d: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: d.get(k) for k in J_FIELDS if k in d}
    if "side" in out and out["side"] not in SIDES:
        raise ValueError("side must be long, short or idea")
    if out.get("symbol"):
        out["symbol"] = _clean_symbols([out["symbol"]])[0]
    for k in ("quantity", "entry", "exit", "stop", "target"):
        if out.get(k) in ("", None):
            out[k] = None
        elif k in out:
            out[k] = float(out[k])
            if out[k] < 0:
                raise ValueError(f"{k} cannot be negative")
    if "confidence" in out:
        c = out["confidence"]
        out["confidence"] = None if c in ("", None) else int(c)
        if out["confidence"] is not None and not 1 <= out["confidence"] <= 5:
            raise ValueError("confidence must be 1 to 5")
    if out.get("review_date") == "":
        out["review_date"] = None
    for k in ("thesis", "outcome", "premortem"):
        if k in out and out[k] is not None:
            out[k] = str(out[k])[:4000]
    if "tags" in out:
        t = out["tags"]
        out["tags"] = ",".join(x.strip()[:30] for x in (t if isinstance(t, list) else str(t or "").split(",")) if x.strip())[:300]
    if out.get("status") not in (None, "open", "closed"):
        raise ValueError("status must be open or closed")
    if "exit" in out and out["exit"] is not None and "status" not in out:
        out["status"] = "closed"
    if out.get("exit") is not None and not d.get("exit_date"):     # closing a trade dates it, unless given
        out["exit_date"] = datetime.now().strftime("%Y-%m-%d")
    return out


def create_journal(owner: str, d: Dict[str, Any]) -> Dict[str, Any]:
    """Add a journal entry."""
    init()
    v = _validate_journal(d)
    v.setdefault("date", datetime.now().strftime("%Y-%m-%d"))
    v.setdefault("side", "idea")
    v.setdefault("status", "open")
    cols = list(v)
    with _conn() as c:
        cur = c.execute(f"INSERT INTO mkt_journal (owner, {', '.join(cols)}, created_at, updated_at) VALUES (?, {', '.join('?' * len(cols))}, ?, ?)",
                        (owner, *[v[k] for k in cols], _now(), _now()))
        jid = cur.lastrowid
        return _journal_row(c.execute("SELECT * FROM mkt_journal WHERE id = ?", (jid,)).fetchone())


def update_journal(owner: str, jid: int, d: Dict[str, Any]) -> Dict[str, Any]:
    """Edit a journal entry."""
    init()
    v = _validate_journal(d)
    if not v:
        raise ValueError("Nothing to update.")
    with _conn() as c:
        if not c.execute("SELECT 1 FROM mkt_journal WHERE id = ? AND owner = ?", (jid, owner)).fetchone():
            raise LookupError("Journal entry not found.")
        c.execute(f"UPDATE mkt_journal SET {', '.join(f'{k} = ?' for k in v)}, updated_at = ? WHERE id = ?", (*v.values(), _now(), jid))
        return _journal_row(c.execute("SELECT * FROM mkt_journal WHERE id = ?", (jid,)).fetchone())


def delete_journal(owner: str, jid: int) -> None:
    """Delete a journal entry."""
    init()
    with _conn() as c:
        if not c.execute("DELETE FROM mkt_journal WHERE id = ? AND owner = ?", (jid, owner)).rowcount:
            raise LookupError("Journal entry not found.")
