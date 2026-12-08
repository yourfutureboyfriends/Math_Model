"""AAII sentiment weeks entered by hand (api/aaii_store.py) — aaii.com blocks automated downloads.

  GET  /api/v1/sentiment/aaii/weeks   the weeks held (downloaded earlier or entered), newest first, and the summary
  POST /api/v1/sentiment/aaii/weeks   add or correct weeks: {"rows": [{date, bullish, neutral, bearish}]} in percent,
                                      or {"paste": "11/26/2026 38.2% 30.1% 31.7%\n…"} copied from aaii.com's table
"""
import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["sentiment"])


class WeeksIn(BaseModel):
    rows: List[Dict[str, Any]] = Field(default_factory=lambda: [], max_length=520)
    paste: Optional[str] = Field(None, max_length=60_000)


@router.get("/api/v1/sentiment/aaii/weeks")
async def aaii_weeks(request: Request):
    from api import aaii_store
    from api.core.access import require_roles
    require_roles(request, {"pm", "quant", "analyst", "risk", "viewer", "trader"})
    rows = await asyncio.to_thread(aaii_store.weeks)
    return {"weeks": list(reversed(rows)), "summary": aaii_store.summary(rows, "held on the platform") if rows else None}


@router.post("/api/v1/sentiment/aaii/weeks")
async def aaii_enter(request: Request, body: WeeksIn):
    from api import aaii_store, audit_store
    from api.core.access import require_roles
    from api.marketdata.core import _cache, _lock
    u = require_roles(request, {"pm", "quant", "analyst", "risk"})
    try:
        rows = list(body.rows) + (aaii_store.parse_paste(body.paste) if body.paste else [])
        if not rows:
            raise ValueError("no weeks given")
        n = await asyncio.to_thread(aaii_store.save, rows, "manual", u["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    with _lock:                                                    # the next read rebuilds from the store
        _cache.pop("free:aaii", None)
    dates = sorted(str(r.get("date"))[:10] for r in rows)
    await asyncio.to_thread(lambda: audit_store.add_decision(
        "aaii_weeks_entered", f"AAII sentiment: {n} week(s) entered by hand ({dates[0]} … {dates[-1]})",
        user=u["username"], target="aaii"))
    return {"saved": n, "weeks": len(await asyncio.to_thread(aaii_store.weeks))}
