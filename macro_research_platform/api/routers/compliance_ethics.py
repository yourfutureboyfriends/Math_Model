"""Code-of-ethics reports (api/ethics.py) and the expert-call log (api/expert_calls.py).

  GET  /api/v1/compliance/ethics/mine              what I owe, my reports, the attestation text
  GET  /api/v1/compliance/ethics/prefill?quarter=  my pre-cleared trades in a quarter, to start the report from
  POST /api/v1/compliance/ethics                   file (or refile, until reviewed) a report
  GET  /api/v1/compliance/ethics/overview          compliance: everyone's obligations and the reports to review
  POST /api/v1/compliance/ethics/{id}/review       compliance reviews a report (not their own)

  POST /api/v1/compliance/expert-calls             log a call (MNPI yes/unsure restricts the companies at once)
  GET  /api/v1/compliance/expert-calls             mine; compliance sees all
  POST /api/v1/compliance/expert-calls/{id}/review compliance reviews a call (not their own)

  GET  /api/v1/compliance/conflicts                the conflicts register and gifts log (all for compliance, else own)
  POST /api/v1/compliance/conflicts                raise a conflict
  POST /api/v1/compliance/conflicts/{id}/assess    compliance records its controls, owner and next review
  POST /api/v1/compliance/conflicts/{id}/close     compliance closes it
  POST /api/v1/compliance/gifts                    log a gift or hospitality given or received
  POST /api/v1/compliance/gifts/{id}/approve|decline  compliance decides one above the approval level

  GET  /api/v1/compliance/breaches                 the breaches register and unrecorded hard-limit breaches
  POST /api/v1/compliance/breaches                 record a breach (optionally from a limit event)
  POST /api/v1/compliance/breaches/{id}/assess     compliance: severity, reportable or not and why, remediation and due date
  POST /api/v1/compliance/breaches/{id}/notify     compliance records the notification to the regulator
  POST /api/v1/compliance/breaches/{id}/close      compliance closes it once put right

  GET  /api/v1/compliance/calendar                 every obligation across the registers: overdue, due, up to date

  GET  /api/v1/compliance/annual-report            prepared annual reports and the current year to date
  GET  /api/v1/compliance/annual-report/{year}[/page]  one report (and its printable page)
  POST /api/v1/compliance/annual-report/{year}/prepare      compliance compiles the year with its conclusions
  POST /api/v1/compliance/annual-report/{year}/acknowledge  the PM acknowledges it (not the preparer); frozen

  GET  /api/v1/compliance/complaints               the investor complaints register (PM and compliance)
  POST /api/v1/compliance/complaints               record a complaint
  POST /api/v1/compliance/complaints/{id}/acknowledge   compliance acknowledges it (within 5 business days)
  POST /api/v1/compliance/complaints/{id}/close    compliance closes it with the final response and outcome (within 8 weeks)
"""
import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["compliance"])
STAFF = {"pm", "quant", "analyst", "risk", "trader"}


def _user(request: Request, roles=None) -> dict:
    from api.core.access import require_roles
    return require_roles(request, roles or (STAFF | {"viewer"}))


def _is_compliance(u: dict) -> bool:
    return u.get("role") in ("risk", "admin")


async def _audit(user: str, action: str, text: str, target: str, after=None) -> None:
    from api import audit_store
    await asyncio.to_thread(lambda: audit_store.add_decision(action, text, user=user, target=target, after_state=after))


def _err(e: Exception):
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    if isinstance(e, LookupError):
        raise HTTPException(404, str(e))
    raise HTTPException(400, str(e))


class ReportIn(BaseModel):
    kind: str = Field(..., pattern="^(initial_holdings|annual_holdings|quarterly_transactions|annual_attestation)$")
    period: str = Field(..., max_length=20)
    body: Dict[str, Any]


class NoteIn(BaseModel):
    note: str = Field("", max_length=1000)


class CallIn(BaseModel):
    held_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    network: str = Field("", max_length=120)
    expert_role: str = Field(..., max_length=200)
    expert_employer: str = Field("", max_length=200)
    employer_status: str = Field(..., pattern="^(current|former|none)$")
    symbols: List[str] = Field(default_factory=lambda: [], max_length=20)
    topic: str = Field("", max_length=300)
    attendees: List[str] = Field(default_factory=lambda: [], max_length=10)
    chaperone: Optional[str] = Field(None, max_length=60)
    reminder_given: bool = False
    mnpi: str = Field(..., pattern="^(yes|no|unsure)$")
    notes: str = Field(..., max_length=6000)


# ── code of ethics ────────────────────────────────────────────────────────
@router.get("/api/v1/compliance/ethics/mine")
async def ethics_mine(request: Request):
    from api import ethics
    u = _user(request)
    return {"obligations": await asyncio.to_thread(ethics.status_for, u["username"]),
            "reports": await asyncio.to_thread(ethics.reports, u["username"]), "attestation": ethics.ATTESTATION}


@router.get("/api/v1/compliance/ethics/prefill")
async def ethics_prefill(request: Request, quarter: str = Query(..., pattern=r"^\d{4}-Q[1-4]$")):
    from api import ethics
    u = _user(request)
    return {"transactions": await asyncio.to_thread(ethics.prefill_transactions, u["username"], quarter)}


@router.post("/api/v1/compliance/ethics")
async def ethics_file(request: Request, body: ReportIn):
    from api import ethics
    u = _user(request, STAFF)
    try:
        r = await asyncio.to_thread(ethics.file, u["username"], body.kind, body.period, body.body)
    except (ValueError, TypeError, PermissionError) as e:
        _err(e)
    await _audit(u["username"], "ethics_report_filed", f"{r['label']} ({r['period']}) filed" + (f" — {len(r['flags'])} flag(s)" if r["flags"] else ""),
                 "ethics", {"id": r["id"], "flags": r["flags"]})
    return r


@router.get("/api/v1/compliance/ethics/overview")
async def ethics_overview(request: Request):
    from api import ethics
    _user(request, {"risk"})
    return await asyncio.to_thread(ethics.overview)


@router.post("/api/v1/compliance/ethics/{rid}/review")
async def ethics_review(request: Request, rid: int, body: NoteIn):
    from api import ethics
    u = _user(request, {"risk"})
    try:
        r = await asyncio.to_thread(ethics.review, rid, u["username"], body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "ethics_report_reviewed", f"{r['label']} ({r['period']}) of {r['username']} reviewed", "ethics",
                 {"id": rid, "note": body.note[:200]})
    return r


# ── expert calls ──────────────────────────────────────────────────────────
@router.post("/api/v1/compliance/expert-calls")
async def call_log(request: Request, body: CallIn):
    from api import expert_calls as ec
    u = _user(request, STAFF)
    try:
        c = await asyncio.to_thread(ec.log, u["username"], body.model_dump())
    except (ValueError, TypeError) as e:
        _err(e)
    await _audit(u["username"], "expert_call_logged", f"Expert call #{c['id']} ({c['held_on']}): MNPI {c['mnpi']}"
                 + (f"; restricted {', '.join(c['restricted'])}" if c["restricted"] else ""), f"expert-call:{c['id']}",
                 {"flags": c["flags"], "restricted": c["restricted"]})
    if _is_compliance(u):
        return c
    return {k: v for k, v in c.items() if k != "flags"} | {"restricted_count": len(c["restricted"])}


@router.get("/api/v1/compliance/expert-calls")
async def call_list(request: Request, unreviewed: bool = False):
    from api import expert_calls as ec
    u = _user(request)
    if _is_compliance(u):
        return {"calls": await asyncio.to_thread(ec.listing, None, unreviewed), "compliance": True, "reminder": ec.REMINDER}
    return {"calls": await asyncio.to_thread(ec.listing, u["username"]), "compliance": False, "reminder": ec.REMINDER}


@router.post("/api/v1/compliance/expert-calls/{cid}/review")
async def call_review(request: Request, cid: int, body: NoteIn):
    from api import expert_calls as ec
    u = _user(request, {"risk"})
    try:
        c = await asyncio.to_thread(ec.review, cid, u["username"], body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "expert_call_reviewed", f"Expert call #{cid} reviewed", f"expert-call:{cid}", {"note": body.note[:200]})
    return c


# ── conflicts register and gifts & hospitality (api/conflicts.py) ─────────────
class ConflictIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    category: str = Field(..., max_length=40)
    parties: str = Field(..., min_length=1, max_length=500)
    description: str = Field(..., min_length=1, max_length=2000)


class AssessIn(BaseModel):
    controls: str = Field(..., min_length=1, max_length=2000)
    owner: str = Field(..., min_length=1, max_length=100)
    next_review: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: str = Field("", max_length=1000)


class GiftIn(BaseModel):
    on_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    direction: str = Field(..., pattern="^(received|given)$")
    kind: str = Field(..., pattern="^(gift|hospitality)$")
    counterparty: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=500)
    value: float = Field(..., ge=0)


@router.get("/api/v1/compliance/conflicts")
async def conflicts_overview(request: Request):
    """The conflicts register and the gifts & hospitality log: everything for compliance, your own entries otherwise."""
    from api import conflicts as cf
    u = _user(request)
    comp = _is_compliance(u)
    return {**await asyncio.to_thread(cf.overview, None if comp else u["username"]), "compliance": comp}


@router.post("/api/v1/compliance/conflicts")
async def conflict_raise(request: Request, body: ConflictIn):
    from api import conflicts as cf
    u = _user(request, STAFF)
    try:
        k = await asyncio.to_thread(cf.raise_conflict, u["username"], body.title, body.category, body.parties, body.description)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "conflict_raised", f"Conflict #{k['id']} raised: {k['title']}", f"conflict:{k['id']}")
    return k


@router.post("/api/v1/compliance/conflicts/{cid}/assess")
async def conflict_assess(request: Request, cid: int, body: AssessIn):
    """Compliance records how a conflict is managed (first assessment or a periodic review)."""
    from api import conflicts as cf
    u = _user(request, {"risk"})
    try:
        k = await asyncio.to_thread(cf.assess, cid, u["username"], body.controls, body.owner, body.next_review, body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "conflict_assessed", f"Conflict #{cid} managed; next review {k['next_review']}", f"conflict:{cid}")
    return k


@router.post("/api/v1/compliance/conflicts/{cid}/close")
async def conflict_close(request: Request, cid: int, body: NoteIn):
    from api import conflicts as cf
    u = _user(request, {"risk"})
    try:
        k = await asyncio.to_thread(cf.close_conflict, cid, u["username"], body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "conflict_closed", f"Conflict #{cid} closed", f"conflict:{cid}")
    return k


@router.post("/api/v1/compliance/gifts")
async def gift_log(request: Request, body: GiftIn):
    from api import conflicts as cf
    u = _user(request, STAFF)
    try:
        g = await asyncio.to_thread(cf.log_gift, u["username"], body.on_date, body.direction, body.kind, body.counterparty,
                                    body.description, body.value)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "gift_logged", f"Gift/hospitality #{g['id']} {g['direction']} ({g['status']})", f"gift:{g['id']}")
    return g


@router.post("/api/v1/compliance/gifts/{gid}/{decision}")
async def gift_decide(request: Request, gid: int, decision: str, body: NoteIn):
    from api import conflicts as cf
    if decision not in ("approve", "decline"):
        raise HTTPException(404, "use /approve or /decline")
    u = _user(request, {"risk"})
    try:
        g = await asyncio.to_thread(cf.decide_gift, gid, u["username"], decision == "approve", body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "gift_" + g["status"], f"Gift/hospitality #{gid} {g['status']}", f"gift:{gid}")
    return g


# ── compliance breaches register (api/breaches.py) ────────────────────────────
class BreachIn(BaseModel):
    kind: str = Field(..., max_length=30)
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=2000)
    occurred_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    discovered_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    impact: str = Field("", max_length=1000)
    cost: Optional[float] = Field(None, ge=0)
    cause: str = Field("", max_length=1000)
    limit_event_id: Optional[int] = None


class BreachAssessIn(BaseModel):
    severity: str = Field(..., pattern="^(minor|material|significant)$")
    reportable: bool
    basis: str = Field(..., min_length=1, max_length=2000)
    remediation: str = Field(..., min_length=1, max_length=2000)
    remediation_due: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")


class BreachNotifyIn(BaseModel):
    notified_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    reference: str = Field(..., min_length=1, max_length=200)


@router.get("/api/v1/compliance/breaches")
async def breaches_overview(request: Request):
    """The breaches register and unrecorded hard-limit breaches (the team; it holds no personal or investor data)."""
    from api import breaches as br
    u = _user(request)
    return {**await asyncio.to_thread(br.overview), "compliance": _is_compliance(u)}


@router.post("/api/v1/compliance/breaches")
async def breach_record(request: Request, body: BreachIn):
    from api import breaches as br
    u = _user(request, STAFF)
    try:
        b = await asyncio.to_thread(br.record, u["username"], body.kind, body.title, body.description, body.occurred_on,
                                    body.discovered_on, body.impact, body.cost, body.cause, body.limit_event_id)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "breach_recorded", f"Breach #{b['id']} recorded: {b['title']}", f"breach:{b['id']}")
    return b


@router.post("/api/v1/compliance/breaches/{bid}/assess")
async def breach_assess(request: Request, bid: int, body: BreachAssessIn):
    from api import breaches as br
    u = _user(request, {"risk"})
    try:
        b = await asyncio.to_thread(br.assess, bid, u["username"], body.severity, body.reportable, body.basis, body.remediation, body.remediation_due)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "breach_assessed", f"Breach #{bid}: {b['severity']}, " + ("reportable" if b["reportable"] else "not reportable"),
                 f"breach:{bid}", {"severity": b["severity"], "reportable": b["reportable"]})
    return b


@router.post("/api/v1/compliance/breaches/{bid}/notify")
async def breach_notify(request: Request, bid: int, body: BreachNotifyIn):
    from api import breaches as br
    u = _user(request, {"risk"})
    try:
        b = await asyncio.to_thread(br.notify, bid, u["username"], body.notified_on, body.reference)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "breach_notified", f"Breach #{bid}: regulator notified {b['notified_on']} ({b['notification_ref']})", f"breach:{bid}")
    return b


@router.post("/api/v1/compliance/breaches/{bid}/close")
async def breach_close(request: Request, bid: int, body: NoteIn):
    from api import breaches as br
    u = _user(request, {"risk"})
    try:
        b = await asyncio.to_thread(br.close, bid, u["username"], body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "breach_closed", f"Breach #{bid} closed", f"breach:{bid}")
    return b


# ── compliance calendar (api/compliance_calendar.py) ───────────────────────────
@router.get("/api/v1/compliance/calendar")
async def compliance_calendar(request: Request):
    """Every compliance obligation and open item across the registers: overdue, due, up to date (PM and compliance)."""
    from api import compliance_calendar as cc
    _user(request, {"pm", "risk"})
    cal = await asyncio.wait_for(asyncio.to_thread(cc.calendar), timeout=90)
    return {**cal, "reminders": await asyncio.to_thread(cc.reminder_status)}


# ── annual compliance report (api/compliance_report.py) ───────────────────────
class ReportPrepareIn(BaseModel):
    conclusions: str = Field(..., min_length=1, max_length=8000)


@router.get("/api/v1/compliance/annual-report")
async def annual_reports(request: Request):
    """Prepared annual reports, and the current year compiled to date (PM and compliance)."""
    from api import compliance_report as cr
    from datetime import date
    _user(request, {"pm", "risk"})
    return {"reports": await asyncio.to_thread(cr.listing),
            "current": await asyncio.wait_for(asyncio.to_thread(cr.compile_year, date.today().year), timeout=90)}


@router.get("/api/v1/compliance/annual-report/{year}")
async def annual_report(request: Request, year: int):
    from api import compliance_report as cr
    _user(request, {"pm", "risk"})
    r = await asyncio.to_thread(cr.get, year)
    if not r:
        raise HTTPException(404, f"no report prepared for {year}")
    return r


@router.get("/api/v1/compliance/annual-report/{year}/page")
async def annual_report_page(request: Request, year: int):
    from fastapi.responses import HTMLResponse
    from api import compliance_report as cr, fund_store
    _user(request, {"pm", "risk"})
    r = await asyncio.to_thread(cr.get, year)
    if not r:
        raise HTTPException(404, f"no report prepared for {year}")
    fund = (await asyncio.to_thread(fund_store.get_settings)).get("fund_name") or "The Fund"
    return HTMLResponse(cr.render(r, fund))


@router.post("/api/v1/compliance/annual-report/{year}/prepare")
async def annual_report_prepare(request: Request, year: int, body: ReportPrepareIn):
    """Compliance compiles the year and writes its conclusions (re-preparing refreshes a draft)."""
    from api import compliance_report as cr
    u = _user(request, {"risk"})
    try:
        r = await asyncio.wait_for(asyncio.to_thread(cr.prepare, year, u["username"], body.conclusions), timeout=120)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "compliance_report_prepared", f"Annual compliance report {year} prepared", f"compliance-report:{year}")
    return r


@router.post("/api/v1/compliance/annual-report/{year}/acknowledge")
async def annual_report_acknowledge(request: Request, year: int, body: NoteIn):
    """The PM acknowledges the report for the governing body (not the preparer); it is then frozen."""
    from api import compliance_report as cr
    u = _user(request, {"pm"})
    try:
        r = await asyncio.to_thread(cr.acknowledge, year, u["username"], body.note)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "compliance_report_acknowledged", f"Annual compliance report {year} acknowledged", f"compliance-report:{year}")
    return r


# ── investor complaints (api/complaints.py) ──────────────────────────────────
class ComplaintIn(BaseModel):
    received_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    complainant: str = Field(..., min_length=1, max_length=200)
    channel: str = Field(..., max_length=20)
    category: str = Field(..., max_length=30)
    summary: str = Field(..., min_length=1, max_length=2000)
    investor_id: Optional[int] = None


class ComplaintAckIn(BaseModel):
    acknowledged_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    handler: str = Field(..., min_length=1, max_length=100)


class ComplaintCloseIn(BaseModel):
    final_response_on: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    outcome: str = Field(..., pattern="^(upheld|partly_upheld|rejected)$")
    response: str = Field(..., min_length=1, max_length=2000)
    root_cause: str = Field(..., min_length=1, max_length=1000)
    redress: Optional[float] = Field(None, ge=0)


@router.get("/api/v1/compliance/complaints")
async def complaints_overview(request: Request):
    """The complaints register (PM and compliance: complaints name investors)."""
    from api import complaints as cp
    u = _user(request, {"pm", "risk"})
    return {**await asyncio.to_thread(cp.overview), "compliance": _is_compliance(u)}


@router.post("/api/v1/compliance/complaints")
async def complaint_record(request: Request, body: ComplaintIn):
    from api import complaints as cp
    u = _user(request, {"pm", "risk"})
    try:
        k = await asyncio.to_thread(cp.record, u["username"], body.received_on, body.complainant, body.channel, body.category,
                                    body.summary, body.investor_id)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "complaint_recorded", f"Complaint #{k['id']} recorded ({k['category']})", f"complaint:{k['id']}")
    return k


@router.post("/api/v1/compliance/complaints/{cid}/acknowledge")
async def complaint_acknowledge(request: Request, cid: int, body: ComplaintAckIn):
    from api import complaints as cp
    u = _user(request, {"risk"})
    try:
        k = await asyncio.to_thread(cp.acknowledge, cid, u["username"], body.acknowledged_on, body.handler)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "complaint_acknowledged", f"Complaint #{cid} acknowledged {k['acknowledged_on']}", f"complaint:{cid}")
    return k


@router.post("/api/v1/compliance/complaints/{cid}/close")
async def complaint_close(request: Request, cid: int, body: ComplaintCloseIn):
    from api import complaints as cp
    u = _user(request, {"risk"})
    try:
        k = await asyncio.to_thread(cp.close, cid, u["username"], body.final_response_on, body.outcome, body.response, body.root_cause, body.redress)
    except Exception as e:                                                     # noqa: BLE001
        _err(e)
    await _audit(u["username"], "complaint_closed", f"Complaint #{cid} closed: {k['outcome']}", f"complaint:{cid}",
                 {"outcome": k["outcome"], "redress": k["redress"]})
    return k
