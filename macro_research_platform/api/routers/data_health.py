"""Data health: every contracted series (source chain, units, frequency, release lag, range, freshness) with its last
resolution and provenance, per-source telemetry (calls, error rate, cache hit rate, latency, last success / error),
and the scheduled free-source monitor (api/source_monitor.py)."""
from api.core.app_db import connect as connect_db
import asyncio

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(tags=["data"])


@router.get("/api/v1/data/health")
async def data_health():
    """Read-only: nothing is fetched; series show their last resolution (null until first resolved)."""
    from api import data_layer, source_monitor
    snap = data_layer.snapshot()
    try:
        monitor = source_monitor.status()
    except Exception as e:                                         # noqa: BLE001 — shown as unavailable
        monitor = {"error": str(e)[:200]}
    return {**snap, "monitor": monitor}


@router.post("/api/v1/data/health/resolve")
async def data_health_resolve(request: Request):
    """Resolve every contracted series now (walks each source chain; signed-in users only)."""
    from api import data_layer
    from api.core.access import require_roles
    require_roles(request, {"admin", "pm", "risk", "analyst", "quant"})
    results = {}
    for sid in data_layer.CONTRACTS:
        try:
            results[sid] = await asyncio.wait_for(asyncio.to_thread(data_layer.get, sid, 0), timeout=90)
        except asyncio.TimeoutError:
            raise HTTPException(504, f"{sid}: sources did not answer within 90 s")
    return data_layer.snapshot()


@router.get("/api/ready")
async def ready():
    """Readiness for traffic (503 when not ready): the application database answers a query and is writable, the
    processed macro dataset is loaded, and the backup directory has free space. Liveness is /api/health."""
    import os
    import shutil
    import sqlite3
    import time as _t
    from fastapi.responses import JSONResponse
    checks = {}

    def _db():
        from api.core.app_db import app_db_path
        c = connect_db(app_db_path(), timeout=2)
        try:
            c.execute("SELECT 1").fetchone()
            c.execute("BEGIN IMMEDIATE"); c.execute("ROLLBACK")      # write lock obtainable (not read-only / locked)
        finally:
            c.close()
    t0 = _t.perf_counter()
    try:
        await asyncio.wait_for(asyncio.to_thread(_db), timeout=5)
        checks["database"] = {"ok": True, "ms": round((_t.perf_counter() - t0) * 1000, 1)}
    except Exception as e:                                         # noqa: BLE001 — reported
        checks["database"] = {"ok": False, "error": str(e)[:200]}
    try:
        from api.main import load_processed_data
        df = await asyncio.to_thread(load_processed_data)
        checks["macro_dataset"] = {"ok": df is not None and len(df) > 0, "rows": 0 if df is None else int(len(df))}
    except Exception as e:                                         # noqa: BLE001
        checks["macro_dataset"] = {"ok": False, "error": str(e)[:200]}
    try:
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backups")
        free = shutil.disk_usage(base if os.path.isdir(base) else os.path.dirname(base)).free
        checks["disk"] = {"ok": free > 500 * 2**20, "free_mb": int(free / 2**20)}
    except Exception as e:                                         # noqa: BLE001
        checks["disk"] = {"ok": False, "error": str(e)[:200]}
    ok = all(c["ok"] for c in checks.values())
    return JSONResponse({"ready": ok, "checks": checks}, status_code=200 if ok else 503)


@router.get("/api/v1/data/institutional-feeds")
async def institutional_feeds_status():
    """Readiness status of the five institutional macro/multi-asset data domains (licensed vs. free_official vs. unconfigured)."""
    from api.providers import institutional_feeds
    return institutional_feeds.status()


@router.post("/api/v1/data/institutional-feeds/bootstrap-free")
async def institutional_feeds_bootstrap_free(request: Request):
    """Register the five verified free official public-data adapters (ALFRED/Philly+ECB SPF, DTCC FOREX/NY Fed/BIS,
    EIA/vintage curves, CBOE Vol/archive, SEC Form 25) without overriding any licensed vendor provider."""
    from api.core.access import require_roles
    from api.providers.free_institutional_adapters import register_free_official_providers
    require_roles(request, {"admin", "pm", "risk", "quant"})
    return register_free_official_providers()
