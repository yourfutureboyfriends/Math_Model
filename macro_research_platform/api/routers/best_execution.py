"""Best-execution review (api/best_execution.py).

  GET  /api/v1/best-execution                       reviews, the quarter due and the outlier thresholds (team)
  POST /api/v1/best-execution/{period}/prepare      capture or refresh a finished quarter's figures (PM or compliance)
  POST /api/v1/best-execution/{period}/explain      explain an outlier order (PM or compliance)
  POST /api/v1/best-execution/{period}/sign         compliance signs with its conclusion (not the preparer; frozen)
"""
import asyncio

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["best-execution"])
MEMBERS = {"pm", "analyst", "quant", "risk"}
KEEPERS = {"pm", "risk"}
PERIOD = r"^\d{4}-Q[1-4]$"


def _user(request: Request, roles=MEMBERS) -> dict:
    from api.core.access import require_roles
    return require_roles(request, roles)


async def _audit(user: str, action: str, text: str, after=None) -> None:
    from api import audit_store
    await asyncio.to_thread(lambda: audit_store.add_decision(action, text, user=user, target="best_execution", after_state=after))


def _err(e: Exception):
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    raise HTTPException(400, str(e))


class ExplainIn(BaseModel):
    order_id: int
    text: str = Field(..., min_length=1, max_length=2000)


class SignIn(BaseModel):
    conclusion: str = Field(..., min_length=1, max_length=4000)


@router.get("/api/v1/best-execution")
async def bestex_overview(request: Request):
    from api import best_execution as bx
    _user(request)
    return await asyncio.to_thread(bx.overview)


@router.post("/api/v1/best-execution/{period}/prepare")
async def bestex_prepare(request: Request, period: str = Path(..., pattern=PERIOD)):
    from api import best_execution as bx
    u = _user(request, KEEPERS)
    try:
        r = await asyncio.wait_for(asyncio.to_thread(bx.prepare, period, u["username"]), timeout=120)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "bestex_prepared", f"Best-execution review {period} prepared: {r['data']['orders']} orders, "
                 f"{len(r['data']['outliers'])} outliers", {"period": period})
    return r


@router.post("/api/v1/best-execution/{period}/explain")
async def bestex_explain(body: ExplainIn, request: Request, period: str = Path(..., pattern=PERIOD)):
    from api import best_execution as bx
    u = _user(request, KEEPERS)
    try:
        r = await asyncio.to_thread(bx.explain, period, body.order_id, body.text, u["username"])
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "bestex_outlier_explained", f"Best execution {period}: order #{body.order_id} explained",
                 {"period": period, "order_id": body.order_id})
    return r


@router.post("/api/v1/best-execution/{period}/sign")
async def bestex_sign(body: SignIn, request: Request, period: str = Path(..., pattern=PERIOD)):
    from api import best_execution as bx
    u = _user(request, {"risk"})
    try:
        r = await asyncio.to_thread(bx.sign, period, u["username"], body.conclusion)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "bestex_signed", f"Best-execution review {period} signed off", {"period": period})
    return r
