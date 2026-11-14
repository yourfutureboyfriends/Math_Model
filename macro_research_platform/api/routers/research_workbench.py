"""Connected workbench APIs: verified account/fund scope for every operation."""
from datetime import date
from typing import Literal
import uuid
from fastapi import APIRouter, Request, Query
from pydantic import BaseModel, ConfigDict, Field
from api.routers.workflows import call, scope
from api.workflows import store, workbench

router = APIRouter(prefix="/api/v1/workflows/workbench", tags=["research-workbench"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reference(Strict):
    id: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1)


class CompanyRef(Strict):
    jurisdiction: str = Field(pattern=r"^[A-Za-z]{2}$")
    registry: str = Field(pattern=r"^(companies_house|manual)$")
    number: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9-]+$")
    source_url: str | None = Field(None, max_length=1500)


class Case(Strict):
    title: str = Field(min_length=1, max_length=160)
    symbol: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9.^=_-]*$")
    company: CompanyRef | None = None                    # a private company: registry identity, no ticker
    review_reason: str = Field("", max_length=1000)
    thesis: str = Field(min_length=1, max_length=10000)
    expectations: str = Field("", max_length=5000)
    catalyst: str = Field("", max_length=5000)
    invalidation: str = Field(min_length=1, max_length=5000)
    assumptions: str = Field("", max_length=10000)
    risk_review: str = Field("", max_length=10000)
    decision: str = Field("", max_length=5000)
    outcome: str = Field("", max_length=5000)
    review_date: date | None = None
    status: Literal["draft", "reviewed", "closed"] = "draft"
    evidence: list[Reference] = Field(default_factory=list, max_length=100)
    expected_version: int = Field(0, ge=0)


@router.get("/cases")
async def cases(request: Request):
    fund, owner = scope(request)
    return {"cases": await call(workbench.cases, fund, owner)}


@router.put("/cases/{rid}")
async def save_case(rid: str, body: Case, request: Request):
    fund, owner = scope(request)
    return await call(workbench.save_case, fund, owner, rid, body.model_dump(mode="json"))


@router.get("/briefing")
async def briefing(request: Request):
    fund, owner = scope(request)
    positions = []; note = None
    try:
        from api.routers.book import portfolio_positions_v1
        book = await portfolio_positions_v1()
        positions = book.get("positions", [])
        note = f"Direct invested weights, not NAV weights; priced {book.get('priced_at') or 'at an unknown time'}. {book.get('currency') or 'Currency unknown'}."
    except Exception:
        note = "Portfolio exposure could not be loaded; weights remain unknown. Priority still uses review status and linked cases."
    return await call(workbench.briefing, fund, owner, positions, note)


class Document(Strict):
    symbol: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9.^=_-]+$")
    title: str = Field(min_length=1, max_length=160)
    document_type: Literal["annual", "quarterly", "transcript", "release", "other"]
    source: str = Field(min_length=1, max_length=160)
    source_url: str = Field(min_length=8, max_length=2000)
    period_end: date | None = None
    published_at: str | None = Field(None, max_length=64)
    text: str = Field(min_length=1, max_length=120000)


@router.post("/documents")
async def document(body: Document, request: Request):
    fund, owner = scope(request)
    return await call(workbench.capture_document, fund, owner, body.model_dump(mode="json"))


class Compare(Strict):
    left_id: str = Field(min_length=1, max_length=128)
    right_id: str = Field(min_length=1, max_length=128)
    query: str = Field("", max_length=200)


@router.post("/documents/compare")
async def compare(body: Compare, request: Request):
    fund, owner = scope(request)
    return await call(workbench.compare_documents, fund, owner, **body.model_dump())


@router.get("/replay")
async def replay(request: Request, cutoff: str = Query(..., max_length=64), symbol: str | None = Query(None, max_length=64)):
    fund, owner = scope(request)
    return await call(workbench.historical_snapshot, fund, owner, cutoff, symbol)


class Fill(Strict):
    symbol: str = Field(min_length=1, max_length=64)
    side: Literal["BUY", "SELL"]
    quantity: float = Field(gt=0, allow_inf_nan=False)
    expected_price: float | None = Field(None, gt=0, allow_inf_nan=False)
    arrival_price: float | None = Field(None, gt=0, allow_inf_nan=False)
    fill_price: float = Field(gt=0, allow_inf_nan=False)
    fees: float | None = Field(None, ge=0, allow_inf_nan=False)
    financing: float | None = Field(None, ge=0, allow_inf_nan=False)
    borrow_cost: float | None = Field(None, ge=0, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    fx_to_base: float | None = Field(None, gt=0, allow_inf_nan=False)
    fx_at: str | None = Field(None, max_length=64)
    decision_at: str = Field(max_length=64)
    fill_at: str = Field(max_length=64)
    source_url: str = Field(min_length=8, max_length=2000)


class Execution(Strict):
    record_type: Literal["paper", "broker_import"]
    base_currency: str = Field(pattern=r"^[A-Z]{3}$")
    fills: list[Fill] = Field(min_length=1, max_length=500)


@router.post("/execution-review")
async def execution(body: Execution, request: Request):
    fund, owner = scope(request)
    inputs = body.model_dump()
    result = await call(workbench.execution_review, inputs)
    row = await call(store.put, fund, owner, "execution:" + str(uuid.uuid4()), "reconciliation",
                     {"kind": "execution_review", "inputs": inputs, "result": result})
    return {**result, "record_id": row["id"], "version": row["version"]}


@router.get("/coverage")
async def coverage(request: Request):
    fund, owner = scope(request)
    return await call(workbench.coverage, fund, owner)


@router.get("/bundle")
async def bundle(request: Request):
    fund, owner = scope(request)
    return await call(workbench.bundle, fund, owner)


@router.get("/archive-jobs")
async def archive_jobs(request: Request):
    fund, owner = scope(request)
    from api.workflows import archive_jobs as jobs
    return {"jobs": await call(jobs.list_jobs, fund, owner)}


@router.post("/archive-jobs")
async def create_archive_job(request: Request):
    fund, owner = scope(request)
    from api.workflows import archive_jobs as jobs
    return await call(jobs.create, fund, owner)


@router.post("/archive-jobs/{rid}/advance")
async def advance_archive_job(rid: str, request: Request):
    fund, owner = scope(request)
    from api.workflows import archive_jobs as jobs
    return await call(jobs.advance, fund, owner, rid)


@router.get("/records/{rid}/versions/{version}")
async def evidence_version(rid: str, version: int, request: Request):
    """Deep link to one exact, immutable evidence version (with checksum and integrity report)."""
    fund, owner = scope(request)
    return await call(workbench.evidence_version, fund, owner, rid, version)


@router.get("/records/{rid}/compare")
async def compare_versions(rid: str, request: Request, a: int = Query(ge=1), b: int = Query(ge=1)):
    """Before/after of two versions of one record, field by field."""
    fund, owner = scope(request)
    return await call(workbench.compare_versions, fund, owner, rid, a, b)


@router.get("/cases/{rid}/changes")
async def case_changes(rid: str, request: Request):
    """What changed since this case was last reviewed (a review trigger, not a verdict)."""
    fund, owner = scope(request)
    return await call(workbench.case_changes, fund, owner, rid)


@router.get("/cases/{rid}/package")
async def case_package(rid: str, request: Request):
    """Downloadable research package: assumptions, pinned evidence versions, source links and recorded decisions."""
    fund, owner = scope(request)
    return await call(workbench.case_package, fund, owner, rid)
