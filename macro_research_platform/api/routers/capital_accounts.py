"""Investor capital accounts (api/capital_accounts.py). Investor identities are confidential: the PM, compliance and
administrators only.

  GET  /api/v1/capital                              the register, balances, pending flows, the check against NAV
  POST /api/v1/capital/investors                    add an investor (PM or compliance)
  POST /api/v1/capital/flows                        record a subscription or redemption (PM or compliance)
  POST /api/v1/capital/flows/{id}/approve|reject    compliance decides a flow (not the person who recorded it)
  POST /api/v1/capital/issue                        compliance issues a month's statements (frozen; months in order)
  GET  /api/v1/capital/investors/{id}/statement     an investor's capital statement (?month=YYYY-MM)
  GET  /api/v1/capital/investors/{id}/statement/page  the same as a printable page
  POST|DELETE /api/v1/capital/investors/{id}/login   give or remove an investor's portal login (api/investor_portal.py)
  POST /api/v1/capital/classes                       create a share class (fees, minimums)
  POST /api/v1/capital/classes/{id}/open|close       open or close a class to new investors
  PUT  /api/v1/capital/classes/{id}/terms            change a class's fees (only before money is invested in it)
  POST /api/v1/capital/investors/{id}/class          put an investor in a class (only before it has invested)
"""
import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(tags=["capital"])
KEEPERS = {"pm", "risk"}
MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"


def _user(request: Request, roles=KEEPERS) -> dict:
    from api.core.access import require_roles
    return require_roles(request, roles)


async def _audit(user: str, action: str, text: str, after=None) -> None:
    from api import audit_store
    await asyncio.to_thread(lambda: audit_store.add_decision(action, text, user=user, target="capital_accounts", after_state=after))


def _err(e: Exception):
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    raise HTTPException(400, str(e))


class InvestorIn(BaseModel):
    name: str = Field(..., max_length=200)
    reference: Optional[str] = Field(None, max_length=100)
    management: Optional[float] = None
    performance: Optional[float] = None
    hurdle: Optional[float] = None
    class_id: Optional[int] = None


class ClassIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    management: Optional[float] = None
    performance: Optional[float] = None
    hurdle: Optional[float] = None
    min_initial: Optional[float] = Field(None, ge=0)
    min_additional: Optional[float] = Field(None, ge=0)


class ClassTermsIn(BaseModel):
    management: Optional[float] = None
    performance: Optional[float] = None
    hurdle: Optional[float] = None


class AssignIn(BaseModel):
    class_id: Optional[int] = None


class FlowIn(BaseModel):
    investor_id: int
    kind: str = Field(..., pattern="^(subscription|redemption)$")
    month: str = Field(..., pattern=MONTH)
    amount: Optional[float] = None
    note: str = Field("", max_length=500)


class DecideIn(BaseModel):
    note: str = Field("", max_length=500)


@router.get("/api/v1/capital")
async def capital_overview(request: Request):
    from api import capital_accounts as ca, funds, investor_portal as ip
    _user(request)
    o = await asyncio.wait_for(asyncio.to_thread(ca.overview), timeout=60)
    logins = await asyncio.to_thread(ip.logins_for_fund, funds.current())
    for i in o["investors"]:
        i["login"] = logins.get(i["id"])                # the investor's portal login, if it has one
    return o


@router.post("/api/v1/capital/classes")
async def capital_add_class(request: Request, body: ClassIn):
    """Create a share class: its fees and minimum first / later subscriptions (PM or compliance)."""
    from api import capital_accounts as ca
    u = _user(request)
    try:
        k = await asyncio.to_thread(ca.add_class, body.name, u["username"], body.management, body.performance, body.hurdle,
                                    body.min_initial, body.min_additional)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "share_class_added", f"Share class '{k['name']}' created", k)
    return k


@router.post("/api/v1/capital/classes/{class_id}/{state}")
async def capital_class_state(class_id: int, state: str, request: Request):
    """Open or close a class to new investors."""
    from api import capital_accounts as ca
    if state not in ("open", "close"):
        raise HTTPException(404, "use /open or /close")
    u = _user(request)
    try:
        k = await asyncio.to_thread(ca.set_class_open, class_id, state == "open")
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "share_class_" + ("opened" if state == "open" else "closed"), f"Share class '{k['name']}' {state}d to new investors", k)
    return k


@router.put("/api/v1/capital/classes/{class_id}/terms")
async def capital_class_terms(class_id: int, request: Request, body: ClassTermsIn):
    """Change a class's fees — only while no money is invested in it."""
    from api import capital_accounts as ca
    u = _user(request)
    try:
        k = await asyncio.to_thread(ca.update_class_terms, class_id, body.management, body.performance, body.hurdle)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "share_class_terms_changed", f"Share class '{k['name']}' terms changed", k)
    return k


@router.post("/api/v1/capital/investors/{investor_id}/class")
async def capital_assign_class(investor_id: int, request: Request, body: AssignIn):
    """Put an investor in a class (or none) — only before its first approved subscription."""
    from api import capital_accounts as ca
    u = _user(request)
    try:
        i = await asyncio.to_thread(ca.assign_class, investor_id, body.class_id)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "investor_class_set", f"Investor #{investor_id} put in class {i.get('class_name') or '(none)'}",
                 {"investor_id": investor_id, "class_id": body.class_id})
    return i


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)


@router.post("/api/v1/capital/investors/{investor_id}/login")
async def capital_link_login(investor_id: int, request: Request, body: LoginIn):
    """Give an investor portal access: link an investor login (created by an administrator) to this investor."""
    from api import funds, investor_portal as ip
    u = _user(request)
    try:
        r = await asyncio.to_thread(ip.link, funds.current(), investor_id, body.username, u["username"])
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "investor_login_linked", f"Investor #{investor_id} given portal access as '{r['username']}'", r)
    return r


@router.delete("/api/v1/capital/investors/{investor_id}/login")
async def capital_unlink_login(investor_id: int, request: Request):
    """Remove an investor's portal access."""
    from api import funds, investor_portal as ip
    u = _user(request)
    try:
        await asyncio.to_thread(ip.unlink, funds.current(), investor_id)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "investor_login_unlinked", f"Investor #{investor_id}: portal access removed", {"investor_id": investor_id})
    return {"ok": True}


@router.post("/api/v1/capital/investors")
async def capital_add_investor(request: Request, body: InvestorIn):
    from api import capital_accounts as ca
    u = _user(request)
    try:
        r = await asyncio.to_thread(ca.add_investor, body.name, u["username"], body.reference, body.management, body.performance,
                                    body.hurdle, body.class_id)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "investor_added", f"Investor #{r['id']} added to the register", {"id": r["id"]})
    return r


@router.post("/api/v1/capital/flows")
async def capital_record_flow(request: Request, body: FlowIn):
    from api import capital_accounts as ca
    u = _user(request)
    try:
        r = await asyncio.to_thread(ca.record_flow, body.investor_id, body.kind, body.month, body.amount, u["username"], body.note)
    except (ValueError, PermissionError) as e:
        _err(e)
    amt = "the whole account" if r["amount"] is None else f"{r['amount']:,.2f}"
    await _audit(u["username"], "capital_flow_recorded", f"{r['kind'].title()} of {amt} for investor #{r['investor_id']} "
                 f"dealt {r['month']} recorded — waiting for compliance", {"id": r["id"]})
    return r


async def _decide(request: Request, flow_id: int, body: DecideIn, approve: bool):
    from api import capital_accounts as ca
    u = _user(request, {"risk"})
    try:
        r = await asyncio.to_thread(ca.decide_flow, flow_id, u["username"], approve, body.note)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], f"capital_flow_{r['status']}", f"{r['kind'].title()} #{r['id']} (investor #{r['investor_id']}, "
                 f"{r['month']}) {r['status']}", {"id": r["id"], "status": r["status"]})
    return r


@router.post("/api/v1/capital/flows/{flow_id}/approve")
async def capital_approve(request: Request, flow_id: int, body: DecideIn = DecideIn()):
    return await _decide(request, flow_id, body, True)


@router.post("/api/v1/capital/flows/{flow_id}/reject")
async def capital_reject(request: Request, flow_id: int, body: DecideIn = DecideIn()):
    return await _decide(request, flow_id, body, False)


async def _statement(investor_id: int, month: Optional[str]):
    from api import capital_accounts as ca
    try:
        return await asyncio.wait_for(asyncio.to_thread(ca.statement, investor_id, month), timeout=60)
    except ValueError as e:
        raise HTTPException(404 if "no such" in str(e) else 400, str(e))


@router.get("/api/v1/capital/investors/{investor_id}/statement")
async def capital_statement(request: Request, investor_id: int, month: Optional[str] = Query(None, pattern=MONTH)):
    _user(request)
    return await _statement(investor_id, month)


@router.get("/api/v1/capital/investors/{investor_id}/statement/page", response_class=HTMLResponse)
async def capital_statement_page(request: Request, investor_id: int, month: Optional[str] = Query(None, pattern=MONTH)):
    from api import capital_accounts as ca
    _user(request)
    return HTMLResponse(ca.render_statement(await _statement(investor_id, month)))


class IssueIn(BaseModel):
    month: str = Field(..., pattern=MONTH)


@router.post("/api/v1/capital/issue")
async def capital_issue(request: Request, body: IssueIn):
    from api import capital_accounts as ca
    u = _user(request, {"risk"})
    try:
        r = await asyncio.wait_for(asyncio.to_thread(ca.issue, body.month, u["username"]), timeout=120)
    except (ValueError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "capital_statements_issued", f"Capital statements for {r['month']} issued "
                 f"({r['statements']} investor(s)); frozen", r)
    return r
