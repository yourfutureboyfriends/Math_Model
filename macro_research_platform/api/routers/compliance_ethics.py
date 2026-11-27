"""Code-of-ethics reports (api/ethics.py) and the expert-call log (api/expert_calls.py).

  GET  /api/v1/compliance/ethics/mine              what I owe, my reports, the attestation text
  GET  /api/v1/compliance/ethics/prefill?quarter=  my pre-cleared trades in a quarter, to start the report from
  POST /api/v1/compliance/ethics                   file (or refile, until reviewed) a report
  GET  /api/v1/compliance/ethics/overview          compliance: everyone's obligations and the reports to review
  POST /api/v1/compliance/ethics/{id}/review       compliance reviews a report (not their own)

  POST /api/v1/compliance/expert-calls             log a call (MNPI yes/unsure restricts the companies at once)
  GET  /api/v1/compliance/expert-calls             mine; compliance sees all
  POST /api/v1/compliance/expert-calls/{id}/review compliance reviews a call (not their own)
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
