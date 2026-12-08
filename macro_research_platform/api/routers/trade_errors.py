"""Trade-error log (api/trade_errors.py).

  GET  /api/v1/trade-errors                     the log, the policy and the year's summary (team members)
  POST /api/v1/trade-errors                     report an error (PM, analyst, quant or compliance)
  POST /api/v1/trade-errors/{id}/review         compliance confirms the cost and who bears it (not the reporter)
  POST /api/v1/trade-errors/{id}/reimbursement  record a payment to the fund (PM or compliance)
  POST /api/v1/trade-errors/{id}/close          compliance closes it (nothing may still be owed to the fund)
"""
import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["trade-errors"])
MEMBERS = {"pm", "analyst", "quant", "risk"}
COMPLIANCE = {"risk"}
DATE = r"^\d{4}-\d{2}-\d{2}$"


def _user(request: Request, roles=MEMBERS) -> dict:
    from api.core.access import require_roles
    return require_roles(request, roles)


async def _audit(user: str, action: str, text: str, after=None) -> None:
    from api import audit_store
    await asyncio.to_thread(lambda: audit_store.add_decision(action, text, user=user, target="trade_errors", after_state=after))


def _err(e: Exception):
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    raise HTTPException(400, str(e))


class ReportIn(BaseModel):
    trade_date: str = Field(..., pattern=DATE)
    kind: str = Field(..., max_length=30)
    cause: str = Field(..., max_length=30)
    description: str = Field(..., min_length=1, max_length=2000)
    cost: float
    symbol: Optional[str] = Field(None, max_length=20)
    order_id: Optional[int] = None
    correction: str = Field("", max_length=1000)


class ReviewIn(BaseModel):
    bearer: str = Field(..., max_length=20)
    note: str = Field(..., min_length=1, max_length=2000)
    confirmed_cost: Optional[float] = None


class ReimburseIn(BaseModel):
    amount: float = Field(..., gt=0)
    paid_on: str = Field(..., pattern=DATE)
    reference: str = Field(..., min_length=1, max_length=200)


@router.get("/api/v1/trade-errors")
async def trade_errors_overview(request: Request):
    from api import trade_errors as te
    _user(request)
    return await asyncio.to_thread(te.overview)


@router.post("/api/v1/trade-errors")
async def trade_error_report(request: Request, body: ReportIn):
    from api import trade_errors as te
    u = _user(request)
    try:
        e = await asyncio.to_thread(te.report, u["username"], body.trade_date, body.kind, body.cause, body.description,
                                    body.cost, body.symbol, body.order_id, body.correction)
    except (ValueError, PermissionError) as x:
        _err(x)
    await _audit(u["username"], "trade_error_reported", f"Trade error #{e['id']} reported: {e['kind_label']}, cost {e['cost']:,.2f}",
                 {"id": e["id"], "cost": e["cost"]})
    return e


@router.post("/api/v1/trade-errors/{eid}/review")
async def trade_error_review(eid: int, request: Request, body: ReviewIn):
    from api import trade_errors as te
    u = _user(request, COMPLIANCE)
    try:
        e = await asyncio.to_thread(te.review, eid, u["username"], body.bearer, body.note, body.confirmed_cost)
    except (ValueError, PermissionError) as x:
        _err(x)
    await _audit(u["username"], "trade_error_reviewed", f"Trade error #{eid} reviewed: borne by {e['bearer']}, cost {e['confirmed_cost']:,.2f}",
                 {"id": eid, "bearer": e["bearer"], "confirmed_cost": e["confirmed_cost"]})
    return e


@router.post("/api/v1/trade-errors/{eid}/reimbursement")
async def trade_error_reimburse(eid: int, request: Request, body: ReimburseIn):
    from api import trade_errors as te
    u = _user(request, {"pm", "risk"})
    try:
        e = await asyncio.to_thread(te.reimburse, eid, u["username"], body.amount, body.paid_on, body.reference)
    except (ValueError, PermissionError) as x:
        _err(x)
    await _audit(u["username"], "trade_error_reimbursed", f"Trade error #{eid}: {body.amount:,.2f} paid to the fund ({body.reference})",
                 {"id": eid, "reimbursed": e["reimbursed"]})
    return e


@router.post("/api/v1/trade-errors/{eid}/close")
async def trade_error_close(eid: int, request: Request):
    from api import trade_errors as te
    u = _user(request, COMPLIANCE)
    try:
        e = await asyncio.to_thread(te.close, eid, u["username"])
    except (ValueError, PermissionError) as x:
        _err(x)
    await _audit(u["username"], "trade_error_closed", f"Trade error #{eid} closed", {"id": eid})
    return e
