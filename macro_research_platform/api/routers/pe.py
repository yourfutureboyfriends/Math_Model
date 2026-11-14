"""Private equity: the LBO workbench (company defaults from filings and live credit markets, the full analysis, the
Excel model), the deal pipeline (per fund), and fund mathematics (performance with PMEs, the carry waterfall)."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

router = APIRouter(tags=["private equity"])
READ = {"pm", "quant", "analyst", "risk", "viewer", "trader"}
WRITE = {"pm", "quant", "analyst", "trader"}


class _Respond(Exception):
    """Carries a ready response (structured error body) out of _run; converted in the route wrapper below."""

    def __init__(self, response):
        self.response = response


def _user(request: Request, roles=READ) -> str:
    from api.core.access import require_roles
    return require_roles(request, roles)["username"]


async def _run(fn, *a, **kw):
    from api.pe.lbo import LboError
    from api.pe.opportunities import Conflict
    from api.pe.registry.base import RegistryError
    try:
        return await asyncio.to_thread(fn, *a, **kw)
    except Conflict as e:
        from fastapi.responses import JSONResponse
        raise _Respond(JSONResponse({"detail": str(e), "code": e.code, "existing_id": e.existing_id,
                                     "current_version": e.current_version, "suggestions": e.suggestions}, status_code=409))
    except RegistryError as e:
        from fastapi.responses import JSONResponse
        headers = {"Retry-After": "60"} if e.code == "rate_limited" else None
        raise _Respond(JSONResponse({"detail": str(e), "code": e.code, "retryable": e.retryable},
                                    status_code=e.status, headers=headers))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except (LboError, ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, str(e))


class LboIn(BaseModel):
    inputs: Dict[str, Any]
    sources: Optional[Dict[str, str]] = None


class DealIn(BaseModel):
    inputs: Dict[str, Any]
    name: Optional[str] = Field(None, max_length=120)
    stage: Optional[str] = None
    sector: Optional[str] = Field(None, max_length=60)
    notes: Optional[str] = Field(None, max_length=4000)


class StageIn(BaseModel):
    stage: str


class NoteIn(BaseModel):
    text: str = Field(..., max_length=4000)


class Flow(BaseModel):
    date: str
    amount: float


class PerformanceIn(BaseModel):
    flows: List[Flow]
    nav: float = 0.0
    nav_date: Optional[str] = None
    index: Optional[str] = Field("^SP500TR", max_length=20)


class WaterfallIn(BaseModel):
    contributions: List[Flow]
    distributions: List[Flow]
    pref: float = Field(0.08, ge=0, le=0.5)
    carry: float = Field(0.20, ge=0, le=0.5)
    catch_up: float = Field(1.0, ge=0, le=1)
    compounding: bool = True


def _merge(inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Fill any field the client left out from the documented defaults."""
    from api.pe import lbo
    return {**lbo.default_inputs(), **(inputs or {})}


@router.get("/api/v1/pe/defaults")
async def pe_defaults(request: Request):
    """An illustrative, complete input set (each field documented in api/pe/lbo.py)."""
    _user(request)
    from api.pe import deals, lbo
    return {"inputs": lbo.default_inputs(), "stages": deals.STAGES}


@router.get("/api/v1/pe/credit")
async def pe_credit(request: Request, currency: str = Query("USD", max_length=3)):
    """Leveraged-finance pricing today: base rate, BB / B / CCC spreads, 5-year Treasury, high-yield yield."""
    _user(request)
    from api.pe import market
    return await _run(market.credit, currency)


@router.get("/api/v1/pe/company/{symbol}")
async def pe_company(symbol: str, request: Request, premium: float = Query(0.30, ge=0, le=1.5)):
    """A complete LBO input set for a listed company, with the source of every assumption."""
    _user(request)
    from api.pe import market
    return await _run(market.from_company, symbol, premium)


@router.post("/api/v1/pe/lbo")
async def pe_lbo(body: LboIn, request: Request):
    """Run the model: base / upside / downside, the weighted IRR, sensitivities, the max price at the hurdle, the
    EBITDA cushion."""
    _user(request)
    from api.pe import lbo
    return await _run(lbo.analyse, _merge(body.inputs))


@router.post("/api/v1/pe/lbo/excel")
async def pe_lbo_excel(body: LboIn, request: Request):
    """The deal as an investment-committee workbook (.xlsx)."""
    _user(request)
    from api.pe import excel, lbo
    result = await _run(lbo.analyse, _merge(body.inputs))
    data = await asyncio.to_thread(excel.build, result, body.sources)
    name = "".join(ch for ch in (body.inputs.get("name") or "deal") if ch.isalnum() or ch in " -_")[:60].strip() or "deal"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="LBO - {name}.xlsx"'})


# ── Deal pipeline (the current fund's database) ───────────────────────────────────────────────────────────────────
@router.get("/api/v1/pe/deals")
async def pe_deals(request: Request):
    _user(request)
    from api.pe import deals
    return {"deals": await _run(deals.list_deals), "stages": deals.STAGES}


@router.get("/api/v1/pe/deals/{deal_id}")
async def pe_deal(deal_id: int, request: Request):
    _user(request)
    from api.pe import deals
    return await _run(deals.get, deal_id)


async def _save(request: Request, body: DealIn, deal_id: Optional[int]):
    who = _user(request, WRITE)
    from api.pe import deals, lbo
    inputs = _merge(body.inputs)
    try:
        summary = deals.summarise(await asyncio.to_thread(lbo.analyse, inputs))
    except lbo.LboError:
        summary = None                                   # an unfinished case can still be saved
    return await _run(deals.save, who, inputs, summary, deal_id, body.name, body.stage, body.sector, body.notes)


@router.post("/api/v1/pe/deals")
async def pe_deal_create(body: DealIn, request: Request):
    return await _save(request, body, None)


@router.put("/api/v1/pe/deals/{deal_id}")
async def pe_deal_update(deal_id: int, body: DealIn, request: Request):
    return await _save(request, body, deal_id)


@router.post("/api/v1/pe/deals/{deal_id}/stage")
async def pe_deal_stage(deal_id: int, body: StageIn, request: Request):
    who = _user(request, WRITE)
    from api.pe import deals
    return await _run(deals.set_stage, who, deal_id, body.stage)


@router.post("/api/v1/pe/deals/{deal_id}/notes")
async def pe_deal_note(deal_id: int, body: NoteIn, request: Request):
    who = _user(request, WRITE)
    from api.pe import deals
    return await _run(deals.add_note, who, deal_id, body.text)


@router.delete("/api/v1/pe/deals/{deal_id}")
async def pe_deal_delete(deal_id: int, request: Request):
    _user(request, {"pm"})
    from api.pe import deals
    await _run(deals.delete, deal_id)
    return {"deleted": deal_id}


# ── Fund mathematics ──────────────────────────────────────────────────────────────────────────────────────────────
@router.post("/api/v1/pe/fund/performance")
async def pe_fund_performance(body: PerformanceIn, request: Request):
    """IRR, TVPI / DPI / RVPI and — against a public index — KS-PME, Direct Alpha and the Long-Nickels PME."""
    _user(request)
    from api.pe import fundmath
    flows = [f.model_dump() for f in body.flows]
    index = None
    if body.index:
        start = min(f["date"] for f in flows) if flows else None
        try:
            index = await asyncio.to_thread(fundmath.index_levels, body.index, start) if start else None
        except ValueError as e:
            raise HTTPException(400, str(e))
    out = await _run(fundmath.performance, flows, body.nav, body.nav_date, index)
    out["index_symbol"] = body.index
    return out


@router.post("/api/v1/pe/fund/waterfall")
async def pe_fund_waterfall(body: WaterfallIn, request: Request):
    """European distribution waterfall: return of capital, preferred return, GP catch-up, carried-interest split."""
    _user(request)
    from api.pe import fundmath
    return await _run(fundmath.waterfall, [c.model_dump() for c in body.contributions],
                      [d.model_dump() for d in body.distributions], body.pref, body.carry, body.catch_up, body.compounding)


# ── Comparables: trading comps, the fund's precedent transactions, and where a deal sits ─────────────────────────────
class PrecedentIn(BaseModel):
    date: str = Field(..., max_length=10)
    target: str = Field(..., max_length=120)
    acquirer: Optional[str] = Field(None, max_length=120)
    sector: Optional[str] = Field(None, max_length=80)
    region: Optional[str] = Field(None, max_length=40)
    currency: Optional[str] = Field(None, max_length=3)
    ev: float = Field(..., gt=0)
    ebitda: float = Field(..., gt=0)
    deal_type: Optional[str] = Field(None, max_length=40)
    source: str = Field(..., max_length=300)
    notes: Optional[str] = Field(None, max_length=2000)


@router.get("/api/v1/pe/comps/{symbol}")
async def pe_trading_comps(symbol: str, request: Request):
    """Listed peers' EV/EBITDA and its distribution."""
    _user(request)
    from api.pe import comps
    return await _run(comps.trading, symbol)


@router.get("/api/v1/pe/benchmark")
async def pe_benchmark(request: Request, entry: Optional[float] = Query(None, gt=0), exit: Optional[float] = Query(None, gt=0),
                       symbol: Optional[str] = Query(None, max_length=20), sector: Optional[str] = Query(None, max_length=80),
                       industry: Optional[float] = Query(None, gt=0)):
    """A deal's entry and exit multiples against trading comps, the fund's precedents and the industry."""
    _user(request)
    from api.pe import comps
    return await _run(comps.benchmark, entry, exit, symbol, sector, industry)


@router.get("/api/v1/pe/precedents")
async def pe_precedents(request: Request, sector: Optional[str] = Query(None, max_length=80)):
    _user(request)
    from api.pe import comps
    return {"precedents": await _run(comps.list_precedents, sector)}


@router.post("/api/v1/pe/precedents")
async def pe_precedent_add(body: PrecedentIn, request: Request):
    who = _user(request, WRITE)
    from api.pe import comps
    return await _run(comps.add_precedent, who, body.model_dump())


@router.delete("/api/v1/pe/precedents/{pid}")
async def pe_precedent_delete(pid: int, request: Request):
    _user(request, WRITE)
    from api.pe import comps
    await _run(comps.delete_precedent, pid)
    return {"deleted": pid}


@router.get("/api/v1/pe/macro")
async def pe_macro(request: Request, currency: str = Query("USD", max_length=3)):
    """The macro and credit backdrop for a buyout: regimes, recession probability, spreads vs their 10-year range."""
    _user(request)
    from api.pe import market
    return await _run(market.macro_context, currency)


# Sourcing is broader than buyout underwriting: direct equity, funds and property.
class OpportunityIn(BaseModel):
    kind: str = Field(..., pattern='^(company|fund|property)$')
    name: str = Field(..., min_length=1, max_length=160)
    subtype: str = Field('', max_length=40)
    country: str = Field('', max_length=80)
    sector: str = Field('', max_length=100)
    currency: str = Field('USD', pattern='^[A-Z]{3}$')
    stage: str = Field('Research', max_length=40)
    source_url: str = Field('', max_length=1500)
    as_of: Optional[str] = Field(None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    nav_date: Optional[str] = Field(None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    notes: str = Field('', max_length=8000)
    checks: List[str] = Field(default_factory=list, max_length=20)
    values: Dict[str, Optional[float]] = Field(default_factory=dict)
    # Private-company identity (jurisdiction + registry + number; never a ticker) and its registry evidence.
    identity: Optional[Dict[str, str]] = None
    registry_snapshot: Optional[Dict[str, Any]] = None
    deal_status: str = Field('identified', pattern='^(identified|qualified|sale_process|fundraising|documented)$')
    deal_evidence: List[Dict[str, Any]] = Field(default_factory=list, max_length=20)
    expected_version: Optional[int] = Field(None, ge=1)
    request_id: Optional[str] = Field(None, pattern=r'^[A-Za-z0-9-]{8,64}$')
    qualification: Dict[str, Optional[str]] = Field(default_factory=dict)
    value_sources: Dict[str, Dict[str, Optional[str]]] = Field(default_factory=dict)
    duplicate_resolution: Optional[Dict[str, Any]] = None


def _bounded(snapshot):
    import json as _json
    if snapshot is not None and len(_json.dumps(snapshot)) > 200_000:
        raise HTTPException(400, 'Registry evidence snapshot is too large (200 KB limit).')


@router.get('/api/v1/pe/registry/coverage')
async def pe_registry_coverage(request: Request):
    """Sources by jurisdiction: discovery vs lookup, filters, financial/ownership coverage, configuration and health."""
    _user(request)
    from api.pe.registry import service
    from api.pe.registry.companies_house import ADAPTER
    out = await _run(service.coverage)
    out["adapters"] = {"GB": ADAPTER.setup()}            # kept for the UK-specific route's clients
    return out


@router.get('/api/v1/pe/registry/providers/{provider}/search')
async def pe_registry_provider_search(request: Request, provider: str, country: str = Query(..., pattern=r'^([A-Za-z]{2}|\*)$'),
                                      name: str = Query('', max_length=160), number: str = Query('', max_length=30),
                                      location: str = Query('', max_length=120), industry: str = Query('', max_length=20),
                                      status: str = Query('active', pattern='^(active|any)$'),
                                      form: str = Query('private', pattern='^(private|any)$'),
                                      incorporated_from: Optional[str] = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
                                      incorporated_to: Optional[str] = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
                                      employees_min: Optional[int] = Query(None, ge=0, le=1_000_000),
                                      include: str = Query('private_evidence', max_length=120),
                                      start: int = Query(0, ge=0, le=10000), size: int = Query(20, ge=1, le=100)):
    """One source, one country: private-company discovery. Never falls back to listed-stock data."""
    _user(request)
    from api.pe.registry import service
    inc = [x for x in include.split(',') if x in ('private_evidence', 'private_subsidiary', 'private_group_member', 'public_company', 'unknown')] or ['private_evidence']
    filters = {"name": name, "number": number, "location": location, "industry": industry, "status": status, "form": form,
               "incorporated_from": incorporated_from, "incorporated_to": incorporated_to, "employees_min": employees_min}
    try:
        return await _run(service.search, provider, country, filters, start, size, inc)
    except _Respond as r:
        return r.response


@router.get('/api/v1/pe/registry/providers/{provider}/company/{number}')
async def pe_registry_provider_company(request: Request, provider: str, number: str):
    """A company profile in the common model, with each classification's evidence and the source's own fields."""
    _user(request)
    from api.pe.registry import service
    try:
        return await _run(service.profile, provider, number)
    except _Respond as r:
        return r.response


@router.get('/api/v1/pe/registry/{jurisdiction}/search')
async def pe_registry_search(request: Request, jurisdiction: str, name: str = Query('', max_length=160),
                             number: str = Query('', max_length=12), location: str = Query('', max_length=120),
                             sic: str = Query('', max_length=120), status: str = Query('', max_length=200),
                             types: str = Query('', max_length=400),
                             incorporated_from: Optional[str] = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
                             incorporated_to: Optional[str] = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
                             start: int = Query(0, ge=0, le=5000), size: int = Query(20, ge=1, le=100)):
    """Search an official company register (private-company discovery). Never falls back to a stock screener."""
    _user(request)
    adapter = _adapter(jurisdiction)
    split = lambda v: [x.strip() for x in v.split(',') if x.strip()]
    filters = {"name": name, "number": number, "location": location, "sic": split(sic), "status": split(status),
               "types": split(types), "incorporated_from": incorporated_from, "incorporated_to": incorporated_to}
    try:
        return await _run(adapter.search, filters, start, size)
    except _Respond as r:
        return r.response


@router.get('/api/v1/pe/registry/{jurisdiction}/company/{number}')
async def pe_registry_company(request: Request, jurisdiction: str, number: str):
    """A company profile with registry evidence: legal form, status, SIC, filings, control and charges."""
    _user(request)
    adapter = _adapter(jurisdiction)
    try:
        return await _run(adapter.profile, number)
    except _Respond as r:
        return r.response


def _adapter(jurisdiction: str):
    from api.pe.registry.companies_house import ADAPTER
    if jurisdiction.upper() != ADAPTER.jurisdiction:
        raise HTTPException(404, f"No registry adapter for {jurisdiction.upper()[:2]}. Add a manual company record "
                                 "with a source link to its official registration.")
    return ADAPTER


@router.get('/api/v1/pe/sourcing/catalogue')
async def pe_sourcing_catalogue(request: Request):
    _user(request)
    from api.pe.opportunities import catalogue
    return catalogue()


@router.get('/api/v1/pe/opportunities')
async def pe_opportunities(request: Request, kind: str = Query(...,pattern='^(company|fund|property)$')):
    _user(request)
    from api.pe.opportunities import list_opportunities
    return {'opportunities':await _run(list_opportunities,kind)}


@router.post('/api/v1/pe/opportunities/analyse')
async def pe_opportunity_analyse(body: OpportunityIn, request: Request):
    _user(request)
    from api.pe.opportunities import analyse
    return await _run(analyse,body.kind,body.values,body.subtype,body.as_of,body.nav_date,body.checks)


def _save_args(body: OpportunityIn):
    _bounded(body.registry_snapshot)
    d = body.model_dump()
    return d, d.pop('expected_version'), d.pop('request_id'), d.pop('duplicate_resolution')


@router.post('/api/v1/pe/opportunities')
async def pe_opportunity_create(body: OpportunityIn, request: Request):
    """Create. With a request_id the call is idempotent: a repeat returns the record the first call created."""
    who=_user(request,WRITE)
    from api.pe.opportunities import save
    d, _, rid, dup = _save_args(body)
    try:
        return await _run(save,who,d,None,None,rid,dup)
    except _Respond as r:
        return r.response


@router.get('/api/v1/pe/opportunities/by-request/{request_id}')
async def pe_opportunity_by_request(request_id: str, request: Request):
    """Reconcile an uncertain save: did the create with this request id reach the server? 404 = it did not."""
    _user(request)
    from api.pe.opportunities import by_request
    return await _run(by_request, request_id)


@router.put('/api/v1/pe/opportunities/{opportunity_id}')
async def pe_opportunity_update(opportunity_id: int, body: OpportunityIn, request: Request):
    """Update with optimistic concurrency: send expected_version; a stale version gets 409 with the current one."""
    who=_user(request,WRITE)
    from api.pe.opportunities import save
    d, ver, _, _ = _save_args(body)
    try:
        return await _run(save,who,d,opportunity_id,ver)
    except _Respond as r:
        return r.response
