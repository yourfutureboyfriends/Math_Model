"""Data health: every contracted series (source chain, units, frequency, release lag, range, freshness) with its last
resolution and provenance, per-source telemetry (calls, error rate, cache hit rate, latency, last success / error),
and the scheduled free-source monitor (api/source_monitor.py)."""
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
