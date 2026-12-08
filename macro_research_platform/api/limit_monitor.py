"""
Risk-limit monitor: an append-only history of limit status transitions (OK / WARN / BREACH / N/A) with the value,
thresholds and NAV at the time, and acknowledgement by a risk user.

`observe(evaluation, nav, source)` is called whenever limits are evaluated (the /api/v1/risk/limits read, the daily
fund snapshot). It writes a row only when a metric's status differs from the last recorded one, so the table is the
book's breach history, not a poll log. Entering WARN or BREACH raises an alert through api/notify (when configured).
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from api.portfolio_store import _conn

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_ready: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db() -> None:
    from api.portfolio_store import _db_path
    key = str(_db_path())
    if key in _ready:
        return
    with _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS risk_limit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, metric TEXT NOT NULL, label TEXT, from_status TEXT,
                to_status TEXT NOT NULL, value REAL, soft REAL, hard REAL, unit TEXT, nav REAL, source TEXT,
                at TEXT NOT NULL, ack_by TEXT, ack_at TEXT, ack_note TEXT);
            CREATE INDEX IF NOT EXISTS ix_limit_events_metric ON risk_limit_events(metric, id);
        """)
        c.commit()
    _ready.add(key)


def _last_status(c) -> Dict[str, str]:
    q = ("SELECT e.metric, e.to_status FROM risk_limit_events e JOIN (SELECT metric, MAX(id) AS id FROM "
         "risk_limit_events GROUP BY metric) m ON e.id = m.id")
    return {r["metric"]: r["to_status"] for r in c.execute(q)}


def observe(evaluation: Dict[str, Any], nav: Optional[float], source: str) -> List[Dict[str, Any]]:
    """Record status transitions in `evaluation` (the output of evaluate_limits); returns the new events."""
    init_db()
    new = []
    with _lock, _conn() as c:
        last = _last_status(c)
        for r in evaluation.get("limits") or []:
            prev = last.get(r["metric"])
            if prev == r["status"] or (prev is None and r["status"] == "OK"):
                continue                                   # unchanged, or first sight of a healthy limit
            row = {"metric": r["metric"], "label": r.get("label"), "from_status": prev, "to_status": r["status"],
                   "value": r.get("value"), "soft": r.get("soft"), "hard": r.get("hard"), "unit": r.get("unit"),
                   "nav": nav, "source": source, "at": _now()}
            cur = c.execute("INSERT INTO risk_limit_events (metric, label, from_status, to_status, value, soft, hard, "
                            "unit, nav, source, at) VALUES (:metric, :label, :from_status, :to_status, :value, :soft, "
                            ":hard, :unit, :nav, :source, :at)", row)
            new.append({"id": cur.lastrowid, **row})
        c.commit()
    for e in new:
        if e["to_status"] in ("WARN", "BREACH"):
            try:
                from api import notify
                if any(notify.channels().values()):
                    notify.deliver("Risk limits", f"Risk limit {e['to_status']}: {e['label']} {e['value']} vs soft "
                                                  f"{e['soft']} / hard {e['hard']} ({e['unit']}); was "
                                                  f"{e['from_status'] or 'unrecorded'}")
            except Exception as ex:                       # noqa: BLE001 — the history row is the record
                logger.info("[limits] alert not sent: %s", ex)
    return new


def history(limit: int = 200, metric: Optional[str] = None) -> List[Dict[str, Any]]:
    init_db()
    with _conn() as c:
        if metric:
            rows = c.execute("SELECT * FROM risk_limit_events WHERE metric = ? ORDER BY id DESC LIMIT ?", (metric, limit))
        else:
            rows = c.execute("SELECT * FROM risk_limit_events ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]


def acknowledge(event_id: int, user: str, note: Optional[str]) -> Optional[Dict[str, Any]]:
    """Acknowledge an event once; returns the row, or None if unknown. A second acknowledgement is refused (ValueError)."""
    init_db()
    with _lock, _conn() as c:
        r = c.execute("SELECT * FROM risk_limit_events WHERE id = ?", (event_id,)).fetchone()
        if not r:
            return None
        if r["ack_by"]:
            raise ValueError(f"already acknowledged by {r['ack_by']} at {r['ack_at']}")
        c.execute("UPDATE risk_limit_events SET ack_by = ?, ack_at = ?, ack_note = ? WHERE id = ?",
                  (user, _now(), note, event_id))
        c.commit()
        return dict(c.execute("SELECT * FROM risk_limit_events WHERE id = ?", (event_id,)).fetchone())


def dumps(x: Any) -> str:
    return json.dumps(x, default=str)


def run_intraday_risk_check(
    evaluation: Dict[str, Any],
    nav: Optional[float],
    margin_summary: Optional[Dict[str, Any]] = None,
    max_margin_to_equity: Optional[float] = None,
    rates_risk: Optional[Dict[str, Any]] = None,
    max_dv01_pct_nav: Optional[float] = None,
    auto_halt_on_hard_breach: bool = False,
    user: str = "risk_monitor",
    source: str = "intraday_monitor",
) -> Dict[str, Any]:
    """Evaluate intraday book limits (standard risk limits + optional margin-to-equity & DV01 limits),
    persist transitions via `observe()`, and optionally trigger an automatic execution halt on hard breach."""
    limits = list(evaluation.get("limits") or [])
    if margin_summary is not None:
        m2e = margin_summary.get("margin_to_equity")
        if max_margin_to_equity is not None and m2e is not None:
            soft_m = 0.80 * float(max_margin_to_equity)
            status = "BREACH" if m2e > float(max_margin_to_equity) else ("WARN" if m2e > soft_m else "OK")
            limits.append({
                "metric": "margin_to_equity", "label": "Margin-to-Equity",
                "status": status, "value": round(float(m2e), 4),
                "soft": round(soft_m, 4), "hard": round(float(max_margin_to_equity), 4), "unit": "ratio",
            })
        if margin_summary.get("margin_call_breach"):
            limits.append({
                "metric": "margin_call", "label": "Maintenance Margin Call",
                "status": "BREACH", "value": margin_summary.get("free_collateral_buffer"),
                "soft": 0.0, "hard": 0.0, "unit": "base_ccy",
            })
    if rates_risk is not None and max_dv01_pct_nav is not None and nav and nav > 0:
        dv01_ratio = abs(float(rates_risk.get("total_dv01") or 0.0)) / float(nav)
        soft_d = 0.80 * float(max_dv01_pct_nav)
        status = "BREACH" if dv01_ratio > float(max_dv01_pct_nav) else ("WARN" if dv01_ratio > soft_d else "OK")
        limits.append({
            "metric": "dv01_pct_nav", "label": "Portfolio DV01 (% NAV)",
            "status": status, "value": round(dv01_ratio, 6),
            "soft": round(soft_d, 6), "hard": round(float(max_dv01_pct_nav), 6), "unit": "pct_nav",
        })

    combined = {**evaluation, "limits": limits}
    events = observe(combined, nav, source=source)
    breaches = [r for r in limits if r.get("status") == "BREACH"]
    halted = False
    if breaches and auto_halt_on_hard_breach:
        from api import governance as gov
        if not gov.active_halt():
            names = ", ".join(f"{b['metric']}={b.get('value')}" for b in breaches[:5])
            gov.start_halt("risk_limit_breach", f"Intraday hard limit breach: {names}", user=user)
            halted = True
    return {
        "checked_at": _now(),
        "source": source,
        "breach_count": len(breaches),
        "breaches": breaches,
        "new_events": events,
        "auto_halted": halted,
    }
