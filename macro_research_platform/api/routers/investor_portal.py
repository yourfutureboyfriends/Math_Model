"""Investor portal (api/investor_portal.py) — for investor logins only; the middleware keeps them here.

  GET /api/v1/investor/me                       the investor's fund, name, issued statement months, latest figures
  GET /api/v1/investor/statement?month=          its own issued statement for a month
  GET /api/v1/investor/statement/page?month=     the same as a printable page
"""
import asyncio

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["investor"])
MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"


def _investor(request: Request) -> str:
    from api.core.access import current_user
    from api.investor_portal import ROLE
    u = current_user(request)
    if not u:
        raise HTTPException(401, "Authentication required")
    if u.get("role") != ROLE:
        raise HTTPException(403, "The investor portal is for investor logins")
    return u["username"]


def _err(e: Exception):
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    raise HTTPException(404, str(e))


@router.get("/api/v1/investor/me")
async def investor_me(request: Request):
    from api import investor_portal as ip
    who = _investor(request)
    try:
        return await asyncio.to_thread(ip.home, who)
    except (ValueError, PermissionError) as e:
        _err(e)


@router.get("/api/v1/investor/statement")
async def investor_statement(request: Request, month: str = Query(..., pattern=MONTH)):
    from api import investor_portal as ip
    who = _investor(request)
    try:
        return await asyncio.to_thread(ip.statement, who, month)
    except (ValueError, PermissionError) as e:
        _err(e)


@router.get("/api/v1/investor/statement/page", response_class=HTMLResponse)
async def investor_statement_page(request: Request, month: str = Query(..., pattern=MONTH)):
    from api import investor_portal as ip
    who = _investor(request)
    try:
        return HTMLResponse(await asyncio.to_thread(ip.statement_page, who, month))
    except (ValueError, PermissionError) as e:
        _err(e)
