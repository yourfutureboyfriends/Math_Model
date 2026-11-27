"""LP factsheet (api/factsheet.py).

  GET  /api/v1/factsheet?month=YYYY-MM       the month's factsheet (issued if it has been, else a draft)
  GET  /api/v1/factsheet/page?month=YYYY-MM  the same as a printable A4 page (HTML; print to PDF)
  GET  /api/v1/factsheet/profile             the fund profile (objective, strategy, terms, service providers)
  PUT  /api/v1/factsheet/profile             change it (PM)
  POST /api/v1/factsheet/commentary          write the month's commentary (PM or analyst; clears any approval)
  POST /api/v1/factsheet/issue               compliance approves the commentary and issues the factsheet (frozen)
"""
import asyncio
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(tags=["factsheet"])
READERS = {"pm", "quant", "analyst", "risk", "viewer", "trader"}
MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"


def _user(request: Request, roles=READERS) -> dict:
    from api.core.access import require_roles
    return require_roles(request, roles)


class CommentaryIn(BaseModel):
    month: str = Field(..., pattern=MONTH)
    text: str = Field(..., max_length=6000)


class IssueIn(BaseModel):
    month: str = Field(..., pattern=MONTH)


async def _audit(user: str, action: str, text: str, after=None) -> None:
    from api import audit_store
    await asyncio.to_thread(lambda: audit_store.add_decision(action, text, user=user, target="factsheet", after_state=after))


async def _build(month: Optional[str]) -> Dict[str, Any]:
    from api import factsheet as fs
    try:
        return await asyncio.wait_for(asyncio.to_thread(fs.build, month), timeout=180)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except asyncio.TimeoutError:
        raise HTTPException(504, "Building the factsheet took too long (a price source is slow) — try again.")


@router.get("/api/v1/factsheet")
async def get_factsheet(request: Request, month: Optional[str] = Query(None, pattern=MONTH)):
    _user(request)
    return await _build(month)


@router.get("/api/v1/factsheet/page", response_class=HTMLResponse)
async def factsheet_page(request: Request, month: Optional[str] = Query(None, pattern=MONTH)):
    from api import factsheet as fs
    _user(request)
    return HTMLResponse(fs.render_html(await _build(month)))


@router.get("/api/v1/factsheet/profile")
async def get_profile(request: Request):
    from api import factsheet as fs
    _user(request)
    return await asyncio.to_thread(fs.profile)


@router.put("/api/v1/factsheet/profile")
async def put_profile(request: Request, body: Dict[str, Any]):
    from api import factsheet as fs
    u = _user(request, {"pm"})
    try:
        out = await asyncio.to_thread(fs.set_profile, body)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    await _audit(u["username"], "factsheet_profile_updated", f"Factsheet profile updated: {', '.join(sorted(body))}", body)
    return out


@router.post("/api/v1/factsheet/commentary")
async def post_commentary(request: Request, body: CommentaryIn):
    from api import factsheet as fs
    u = _user(request, {"pm", "analyst"})
    try:
        c = await asyncio.to_thread(fs.write_commentary, body.month, body.text, u["username"])
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    await _audit(u["username"], "factsheet_commentary", f"Factsheet commentary for {body.month} written")
    return c


@router.post("/api/v1/factsheet/issue")
async def issue(request: Request, body: IssueIn):
    """Compliance (risk) approves the month's commentary and issues the factsheet; its figures are frozen."""
    from api import factsheet as fs
    u = _user(request, {"risk"})
    data = await _build(body.month)
    if data.get("status") == "issued":
        raise HTTPException(409, f"the {body.month} factsheet is already issued")
    try:
        out = await asyncio.to_thread(fs.approve_and_issue, body.month, u["username"], data)
    except PermissionError as e:
        raise HTTPException(403 if "four-eyes" in str(e) else 409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    await _audit(u["username"], "factsheet_issued", f"Factsheet for {body.month} approved and issued",
                 {"month": body.month, "month_return": out["performance"]["month"]["fund"]})
    return out
