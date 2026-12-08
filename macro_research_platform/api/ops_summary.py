"""Durable, bounded operational summaries built on the process-local telemetry (api/workflows/telemetry.py).

Every flush writes ONE row describing an observation window of this process: when the process started, the window's
start and end, route latency summaries (route templates only), provider availability / refusal counters, cache
behaviour, scheduled-collection outcomes, alert-delivery states and coverage facts. Rows are never merged across
processes, so a restart starts a new observation window and is visible as such. No secrets, user content or raw query
strings are stored: route keys are FastAPI templates and counters have fixed names.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

PROCESS_ID = uuid.uuid4().hex[:12]
PROCESS_STARTED = datetime.now(timezone.utc).isoformat(timespec="seconds")
_window_from = PROCESS_STARTED
_last_counts: Dict[str, int] = {}
MAX_ROWS = 2000                          # ≈ 3 weeks at one row per 15 minutes


def _db() -> sqlite3.Connection:
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS ops_windows (id INTEGER PRIMARY KEY AUTOINCREMENT, process_id TEXT NOT NULL, "
              "process_started TEXT NOT NULL, window_from TEXT NOT NULL, window_to TEXT NOT NULL, data TEXT NOT NULL)")
    return c


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def collect() -> Dict[str, Any]:
    """The current window's figures (no persistence)."""
    from api.workflows import telemetry
    snap = telemetry.snapshot()
    counters = snap["counters"]
    delta = {k: v - _last_counts.get(k, 0) for k, v in counters.items()}
    providers = {k.split(".", 1)[1]: v for k, v in delta.items() if k.startswith("provider.")}
    cache = {k: v for k, v in delta.items() if k.startswith("market_cache.") or k.startswith("registry_cache.")}
    out: Dict[str, Any] = {
        "routes": [{k: r[k] for k in ("route", "requests", "errors_5xx", "errors_4xx", "p50_ms", "p95_ms", "sample_count")}
                   for r in snap["routes"][:40]],
        "route_note": "Lifetime of this process (not just this window); p50/p95 over the latest 512 requests per route.",
        "stages": snap["stages"], "providers": providers, "cache": cache}
    try:
        from api.marketdata.usertools import _conn
        from api import alert_outbox
        c = _conn()
        try:
            out["alert_deliveries"] = alert_outbox.summary(c)
        finally:
            c.close()
    except Exception as e:                                          # noqa: BLE001
        out["alert_deliveries"] = {"error": type(e).__name__}
    try:
        from api.ml import operations
        rec = next((s for s in operations.schedule_status() if s["id"] == "data_receipts"), None)
        out["collection"] = {"outcomes": [o.get("outcome") for o in (rec or {}).get("outcomes", [])[:8]],
                             "waiting": bool((rec or {}).get("waiting") and not rec["waiting"].get("resolved_at"))}
    except Exception as e:                                          # noqa: BLE001
        out["collection"] = {"error": type(e).__name__}
    try:
        from api.pe.registry.companies_house import ADAPTER, _cache
        out["coverage"] = {"private_registries_configured": [ADAPTER.jurisdiction] if ADAPTER.configured() else [],
                           "registry_cache": {"hits": _cache.hits, "misses": _cache.misses}}
    except Exception as e:                                          # noqa: BLE001
        out["coverage"] = {"error": type(e).__name__}
    return out


def flush() -> Dict[str, Any]:
    """Persist the current window and start the next one."""
    global _window_from, _last_counts
    from api.workflows import telemetry
    data = collect()
    to = _now()
    c = _db()
    try:
        c.execute("INSERT INTO ops_windows(process_id,process_started,window_from,window_to,data) VALUES(?,?,?,?,?)",
                  (PROCESS_ID, PROCESS_STARTED, _window_from, to, json.dumps(data, default=str)))
        c.execute("DELETE FROM ops_windows WHERE id <= (SELECT MAX(id) FROM ops_windows) - ?", (MAX_ROWS,))
        c.commit()
    finally:
        c.close()
    _window_from = to
    _last_counts = dict(telemetry.snapshot()["counters"])
    return {"process_id": PROCESS_ID, "window_to": to}


def history(limit: int = 96) -> Dict[str, Any]:
    c = _db()
    try:
        rows = [dict(r) for r in c.execute("SELECT * FROM ops_windows ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),))]
    finally:
        c.close()
    for r in rows:
        r["data"] = json.loads(r["data"])
    processes: List[Dict[str, str]] = []
    for r in reversed(rows):
        if not processes or processes[-1]["process_id"] != r["process_id"]:
            processes.append({"process_id": r["process_id"], "started": r["process_started"], "first_window": r["window_from"]})
    return {"current": {"process_id": PROCESS_ID, "process_started": PROCESS_STARTED, "window_from": _window_from,
                        "window_to": _now(), **collect()},
            "windows": rows, "restarts": processes,
            "note": "Each row is one observation window of one process. A new process id means the API restarted and its "
                    "counters started again; windows are never merged across restarts. Not a multi-day reliability verdict."}
