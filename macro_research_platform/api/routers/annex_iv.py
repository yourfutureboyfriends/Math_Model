"""AIFMD Annex IV draft return (api/annex_iv.py). PM and compliance only (it includes investor concentration).

  GET  /api/v1/regulatory/annex-iv                   prepared returns, and a live preview compiled from today's data
  GET  /api/v1/regulatory/annex-iv/{period}          one prepared return (its frozen data once approved)
  POST /api/v1/regulatory/annex-iv/{period}/prepare  compile and save a finished period's draft (PM or compliance)
  POST /api/v1/regulatory/annex-iv/{period}/approve  compliance approves it for filing (not the preparer); frozen
"""
import asyncio
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["regulatory"])
PERIOD = r"^\d{4}(-H[12]|-Q[1-4])?$"


def _user(request: Request, roles=("pm", "risk")) -> dict:
    from api.core.access import require_roles
    return require_roles(request, set(roles))


async def _compile(period: str) -> Dict[str, Any]:
    from api import annex_iv as ax, capital_accounts as ca, fund_store, funds, liquidity, portfolio_store
    from api.routers import fund as fund_router
    raw = await asyncio.to_thread(portfolio_store.list_positions, None)
    settings = await asyncio.to_thread(fund_store.get_settings)
    state = await fund_router._book_state(raw, settings, include_liquidity=False, include_factors=False)
    positions = [{"symbol": p["symbol"], "quantity": p.get("quantity"), "market_value": p.get("market_value"),
                  "asset_class": p.get("asset_class")} for p in state.get("positions") or [] if p.get("market_value") is not None]
    gate = asyncio.Semaphore(4)

    async def adv(sym: str):
        async with gate:
            return sym, await asyncio.to_thread(liquidity.average_daily_volume, sym)
    vols = dict(await asyncio.gather(*(adv(s) for s in {str(p["symbol"]).upper() for p in positions})))
    try:
        reg = await asyncio.wait_for(asyncio.to_thread(ca.overview), timeout=60)
        balances = [{"name": i["name"], "balance": i["balance"]} for i in reg["investors"]]
    except Exception:                                                          # noqa: BLE001 — reported as a gap
        balances = []
    f = funds.get(funds.current()) or {}
    fund = {"name": settings.get("fund_name") or f.get("name") or funds.current(), "currency": (settings.get("base_currency") or "USD").upper()}
    return ax.compile_return(period, fund, positions, state.get("cash") or 0.0, state.get("nav") or 0.0, vols, balances)


def _err(e: Exception):
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    raise HTTPException(400, str(e))


class ApproveIn(BaseModel):
    note: str = Field(..., min_length=1, max_length=4000)


@router.get("/api/v1/regulatory/annex-iv")
async def annex_iv_overview(request: Request):
    from api import annex_iv as ax
    from datetime import date
    _user(request)
    try:
        preview = await asyncio.wait_for(_compile(str(date.today().year)), timeout=150)
    except asyncio.TimeoutError:
        preview = None
    return {"returns": await asyncio.to_thread(ax.listing), "preview": preview}


@router.get("/api/v1/regulatory/annex-iv/{period}")
async def annex_iv_get(request: Request, period: str = Path(..., pattern=PERIOD)):
    from api import annex_iv as ax
    _user(request)
    r = await asyncio.to_thread(ax.get, period)
    if not r:
        raise HTTPException(404, f"no return prepared for {period}")
    return r


@router.post("/api/v1/regulatory/annex-iv/{period}/prepare")
async def annex_iv_prepare(request: Request, period: str = Path(..., pattern=PERIOD)):
    from api import annex_iv as ax, audit_store
    u = _user(request)
    try:
        ax.period_end(period)
        data = await asyncio.wait_for(_compile(period), timeout=150)
        r = await asyncio.to_thread(ax.prepare, period, u["username"], data)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Compiling the return took too long — try again.")
    except (ValueError, PermissionError) as e:
        _err(e)
    await asyncio.to_thread(lambda: audit_store.add_decision("annex_iv_prepared", f"Annex IV return {period} prepared",
                                                             user=u["username"], target="annex_iv", after_state={"period": period}))
    return r


@router.post("/api/v1/regulatory/annex-iv/{period}/approve")
async def annex_iv_approve(body: ApproveIn, request: Request, period: str = Path(..., pattern=PERIOD)):
    from api import annex_iv as ax, audit_store
    u = _user(request, ("risk",))
    try:
        r = await asyncio.to_thread(ax.approve, period, u["username"], body.note)
    except (ValueError, PermissionError) as e:
        _err(e)
    await asyncio.to_thread(lambda: audit_store.add_decision("annex_iv_approved", f"Annex IV return {period} approved for filing",
                                                             user=u["username"], target="annex_iv", after_state={"period": period}))
    return r
