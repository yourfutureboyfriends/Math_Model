"""Operational diagnostics: persisted observation windows (api/ops_summary.py). Members may read; nothing here writes."""
import asyncio

from fastapi import APIRouter, Query, Request

router = APIRouter(tags=["ops"])


@router.get("/api/v1/ops/summary")
async def ops_summary(request: Request, limit: int = Query(96, ge=1, le=500)):
    """Current window plus recent persisted windows, with process restarts made explicit."""
    from api.core.access import require_roles
    require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})
    from api import ops_summary as o
    return await asyncio.to_thread(o.history, limit)
