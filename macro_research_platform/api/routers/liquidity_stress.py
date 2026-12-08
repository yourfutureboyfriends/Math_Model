"""Liquidity stress test (api/liquidity_stress.py). PM and compliance only: the scenarios name the largest investors.

  GET  /api/v1/risk/liquidity-stress           the test on today's book and investor register, plus recorded runs
  POST /api/v1/risk/liquidity-stress/record    compliance records today's run with its conclusion
"""
import asyncio
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["liquidity-stress"])


def _user(request: Request, roles=("pm", "risk")) -> dict:
    from api.core.access import require_roles
    return require_roles(request, set(roles))


async def _current() -> Dict[str, Any]:
    from api import capital_accounts as ca, fund_store, governance as gov, liquidity, liquidity_stress as ls, portfolio_store
    from api.routers import fund as fund_router
    raw = await asyncio.to_thread(portfolio_store.list_positions, None)
    settings = await asyncio.to_thread(fund_store.get_settings)
    state = await fund_router._book_state(raw, settings, include_liquidity=False, include_factors=False)
    positions = [{"symbol": p["symbol"], "quantity": p.get("quantity"), "market_value": p.get("market_value")}
                 for p in state.get("positions") or [] if p.get("market_value") is not None]
    gate = asyncio.Semaphore(4)

    async def adv(sym: str):
        async with gate:
            return sym, await asyncio.to_thread(liquidity.average_daily_volume, sym)
    vols = dict(await asyncio.gather(*(adv(s) for s in {str(p["symbol"]).upper() for p in positions})))
    try:
        reg = await asyncio.wait_for(asyncio.to_thread(ca.overview), timeout=60)
        balances = [{"name": i["name"], "balance": i["balance"]} for i in reg["investors"]]
    except Exception:                                                          # noqa: BLE001 — no register: flat scenarios only
        balances = []
    paper = (await asyncio.to_thread(gov.settings)).get("stage") not in gov.LIVE_STAGES
    return ls.run(positions, state.get("cash") or 0.0, state.get("nav") or 0.0, vols, balances, paper)


class RecordIn(BaseModel):
    note: str = Field(..., min_length=1, max_length=4000)


@router.get("/api/v1/risk/liquidity-stress")
async def liquidity_stress(request: Request):
    from api import liquidity_stress as ls
    _user(request)
    try:
        r = await asyncio.wait_for(_current(), timeout=150)
    except asyncio.TimeoutError:
        raise HTTPException(504, "The stress test took too long (a data source is slow) — try again.")
    return {**r, "history": await asyncio.to_thread(ls.history)}


@router.post("/api/v1/risk/liquidity-stress/record")
async def liquidity_stress_record(request: Request, body: RecordIn):
    from api import audit_store, liquidity_stress as ls
    u = _user(request, ("risk",))
    try:
        r = await asyncio.wait_for(_current(), timeout=150)
        rec = await asyncio.to_thread(ls.record, r, u["username"], body.note)
    except asyncio.TimeoutError:
        raise HTTPException(504, "The stress test took too long — try again.")
    except ValueError as e:
        raise HTTPException(400, str(e))
    await asyncio.to_thread(lambda: audit_store.add_decision("liquidity_stress_recorded", f"Liquidity stress test recorded: {rec['overall']}",
                                                             user=u["username"], target="liquidity_stress", after_state=rec))
    return rec
