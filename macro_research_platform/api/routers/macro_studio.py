"""
FastAPI router for Macro Discretionary Studio:
Enables macro portfolio managers to input theses, tilt systematic models,
generate trades, stage them to the blotter, and track human alpha attribution.
"""
from __future__ import annotations

import asyncio
from uuid import UUID
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from api.macro_studio import engine, attribution, pilot
from api.macro_studio.models import (
    GeneratedTradeIdea,
    MacroStudioReport,
    MacroThesis,
    MacroThesisCreate,
    TiltAllocation,
)

router = APIRouter(prefix="/api/v1/macro-studio", tags=["macro-studio"])


def _user_and_fund(request: Request) -> Tuple[str, str]:
    from api.funds import CURRENT
    fund = request.headers.get("X-Fund") or CURRENT.get() or "main"
    try:
        from api.core.access import current_user
        u = current_user(request)
        user = u["username"] if u else "macro_pm"
    except Exception:
        user = "macro_pm"
    return user, fund


@router.get("/baseline")
async def get_baseline(request: Request):
    """Get active macroeconomic regime and baseline risk parity asset allocation."""
    regime_key, regime_desc, growth_s, infl_s = engine.get_current_regime()
    baseline = engine.REGIME_BASELINES.get(regime_key, engine.REGIME_BASELINES[engine.DEFAULT_REGIME])
    return {
        "regime": regime_key.upper(),
        "description": regime_desc,
        "growth_score": growth_s,
        "inflation_score": infl_s,
        "baseline_weights": baseline,
        "proxies": engine.PROXIES,
        "governance_limits": engine.ASSET_CLASS_GOVERNANCE,
    }


@router.get("/theses", response_model=List[MacroThesis])
async def list_theses(request: Request, include_archived: bool = Query(False)):
    """List macro discretionary theses with live invalidation evaluations."""
    _, fund = _user_and_fund(request)
    return await asyncio.to_thread(engine.list_theses, fund, include_archived)


@router.post("/theses", response_model=MacroThesis)
async def create_thesis(body: MacroThesisCreate, request: Request):
    """Submit a new macro discretionary thesis with hard invalidation criteria."""
    user, fund = _user_and_fund(request)
    try:
        return await asyncio.to_thread(engine.add_thesis, body, user, fund)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/theses/{thesis_id}/archive")
async def archive_thesis(thesis_id: str, request: Request):
    """Archive an existing macro thesis."""
    _, fund = _user_and_fund(request)
    success = await asyncio.to_thread(engine.archive_thesis, thesis_id, fund)
    if not success:
        raise HTTPException(status_code=404, detail="Thesis not found")
    return {"status": "ARCHIVED", "id": thesis_id}


@router.delete("/theses/{thesis_id}")
async def delete_thesis(thesis_id: str, request: Request):
    """Delete a macro thesis."""
    _, fund = _user_and_fund(request)
    success = await asyncio.to_thread(engine.delete_thesis, thesis_id, fund)
    if not success:
        raise HTTPException(status_code=404, detail="Thesis not found")
    return {"status": "DELETED", "id": thesis_id}


@router.get("/report", response_model=MacroStudioReport)
async def get_report(request: Request):
    """Complete Macro Studio report: regime baseline, active theses, tilted weights, and proposed trades."""
    _, fund = _user_and_fund(request)
    return await asyncio.to_thread(engine.build_studio_report, fund)


class StageBlotterRequest(BaseModel):
    trades: Optional[List[GeneratedTradeIdea]] = None


@router.post("/stage-blotter")
async def stage_blotter(body: StageBlotterRequest, request: Request):
    """Commit proposed trade ideas into the order management blotter (pm_trade_ideas)."""
    user, fund = _user_and_fund(request)
    if body.trades:
        trades = body.trades
    else:
        # Build report and stage all proposed trades
        rep = await asyncio.to_thread(engine.build_studio_report, fund)
        trades = rep.proposed_trades

    if not trades:
        return {"status": "NO_TRADES", "message": "No trades to stage — portfolio matches target weights", "staged": []}

    staged = await asyncio.to_thread(engine.stage_to_blotter, trades, user, fund)
    return {
        "status": "STAGED",
        "staged_count": len(staged),
        "staged": staged,
        "message": f"Successfully staged {len(staged)} order(s) to Trade Blotter",
    }


@router.get("/alpha-attribution")
async def get_attribution(request: Request):
    """Calculate and return human discretionary alpha vs systematic baseline performance."""
    _, fund = _user_and_fund(request)
    return await asyncio.to_thread(attribution.calculate_alpha_attribution, fund)


@router.get("/uk-events")
def uk_events():
    return pilot.events()


@router.post("/uk-events/{token}")
def record_uk_event(token: UUID, body: pilot.Entry, request: Request):
    try:
        pilot.append(body, token, _user_and_fund(request)[0])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"saved": True}


@router.get("/gilt-mark")
def get_gilt_mark(closing: bool = False):
    from requests import RequestException
    from api.macro_studio.gilt_marks import gilt_mark
    try:
        return gilt_mark(closing)
    except (RequestException, ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
        raise HTTPException(503, "IGLT.L mark unavailable from Yahoo Finance. Enter a sourced observation.") from exc


@router.get("/uk-opening-snapshots")
def uk_opening_snapshots():
    return pilot.opening_snapshots()
