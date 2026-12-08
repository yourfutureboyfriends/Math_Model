"""Macro workspace API: what changed, snapshots, model cards, forecast evidence, monitoring, scenarios, hand-offs.

All routes sit under /api/v1/workflows/macro/workspace so the auth middleware treats reads as signed-in reads and the
X-Fund header selects the fund. Snapshots are platform-wide model outputs (public market/macro data); rules,
scenarios and hand-offs are scoped to fund AND owner.
"""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from api.routers.workflows import call, scope

router = APIRouter(prefix="/api/v1/workflows/macro/workspace", tags=["macro-workspace"])


@router.get("/overview")
async def overview(request: Request, compare: str = Query("previous", max_length=64)):
    """What changed since the comparison point: 'previous', 'snapshot:<id>' or an ISO timestamp with timezone."""
    fund, owner = scope(request)
    from api import macro_workspace as mw
    view = await call(mw.overview, compare)
    # Reading the overview never evaluates rules (the scheduler does); it reports the schedule's state.
    view["monitor"] = await call(mw.schedule_get, fund, owner)
    return view


class ScheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    interval_minutes: int = Field(60, ge=5, le=1440)


@router.get("/monitor")
async def monitor(request: Request):
    """Schedule, state (scheduled / paused / overdue / failing / stale_input / no_snapshot) and the last 20 runs."""
    fund, owner = scope(request)
    from api import macro_workspace as mw
    return await call(mw.schedule_get, fund, owner)


@router.post("/monitor")
async def monitor_set(body: ScheduleIn, request: Request):
    """Enable or pause scheduled monitoring for this account/fund."""
    fund, owner = scope(request)
    from api import macro_workspace as mw
    return await call(mw.schedule_set, fund, owner, body.enabled, body.interval_minutes)


@router.get("/snapshots")
async def snapshots(request: Request, limit: int = Query(200, ge=1, le=1000)):
    scope(request)
    from api import macro_workspace as mw
    return await call(mw.snapshot_list, limit)


@router.get("/snapshots/{sid}")
async def snapshot(sid: int, request: Request):
    scope(request)
    from api import macro_workspace as mw
    s = await call(mw.snapshot, sid)
    if not s:
        raise HTTPException(404, "Snapshot not found")
    return s


@router.get("/models")
async def models(request: Request):
    scope(request)
    from api import macro_workspace as mw
    return {"models": mw.MODEL_CARDS, "model_version": await call(mw.model_version),
            "material_thresholds": mw.MATERIAL, "units": mw.OUTPUT_UNITS}


@router.get("/evidence/nowcast")
async def nowcast_evidence(request: Request, target_vintage: Literal["first", "latest"] = "first"):
    """Server-recorded nowcasts beside BEA real GDP (ALFRED first or latest vintage)."""
    scope(request)
    from api import macro_workspace as mw

    def realized():
        from api.config import FRED_API_KEY
        if not FRED_API_KEY:
            # No substitute: official first-release GDP comes only from ALFRED vintages.
            return None, "FRED_API_KEY is not configured: official BEA first-release (and latest) GDP vintages are unavailable, so every quarter stays pending"
        try:
            from api.providers.alfred import revision_comparison
            comp = revision_comparison("A191RL1Q225SBEA", start="2026-01-01")
        except Exception as e:           # ALFRED unavailable → every quarter stays pending, and we say why
            return None, str(e)[:160]
        out = {}
        for o in comp.get("observations", []):
            y, m = int(o["period"][:4]), int(o["period"][5:7])
            q = f"{y}Q{(m - 1) // 3 + 1}"
            v = o["first_value"] if target_vintage == "first" else o["latest_value"]
            d = o["first_vintage_date"] if target_vintage == "first" else o["latest_vintage_date"]
            out[q] = {"value": v, "vintage_date": d, "series": "A191RL1Q225SBEA"}
        return out, None
    real, err = await call(realized)
    result = await call(mw.nowcast_evidence, real, target_vintage)
    return {**result, "realized_source": "ALFRED A191RL1Q225SBEA", "realized_error": err}


class RuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(None, max_length=64)
    kind: Literal["release", "revision", "threshold", "model_state", "source_overdue"]
    params: dict = Field(default_factory=dict)
    cooldown_minutes: int = Field(360, ge=0, le=10080)
    enabled: bool = True


@router.get("/rules")
async def rules(request: Request):
    fund, owner = scope(request)
    from api import macro_workspace as mw
    return {"rules": await call(mw.rules, fund, owner)}


@router.post("/rules")
async def rule_save(body: RuleIn, request: Request):
    fund, owner = scope(request)
    from api import macro_workspace as mw
    return await call(mw.rule_save, fund, owner, body.model_dump())


@router.delete("/rules/{rid}")
async def rule_delete(rid: str, request: Request):
    fund, owner = scope(request)
    from api import macro_workspace as mw
    await call(mw.rule_delete, fund, owner, rid)
    return {"deleted": rid}


@router.post("/rules/evaluate")
async def rules_evaluate(request: Request):
    """'Check now': one recorded manual run (same dedupe and cooldown as scheduled runs)."""
    fund, owner = scope(request)
    from api import macro_workspace as mw
    run = await call(mw.run_once, fund, owner)
    return {**run, "delivery": "in-app inbox only (workflow events); no external messages are sent by these rules"}


class Shock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(min_length=2, max_length=40)
    magnitude: float = Field(allow_inf_nan=False)
    units: str | None = Field(None, max_length=10)
    assumed_10y_passthrough_bp: float | None = Field(None, allow_inf_nan=False, ge=-500, le=500)


class ScenarioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(None, max_length=64)
    expected_version: int = Field(0, ge=0)
    name: str = Field(min_length=3, max_length=120)
    horizon: str = Field(min_length=1, max_length=60)
    baseline_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    transmission_assumptions: str = Field(min_length=10, max_length=4000)
    shocks: list[Shock] = Field(min_length=1, max_length=12)
    notes: str | None = Field(None, max_length=2000)


@router.get("/scenarios")
async def scenarios(request: Request):
    fund, owner = scope(request)
    from api import macro_workspace as mw
    return {"scenarios": await call(mw.scenarios, fund, owner),
            "supported": {k: {"units": v[1], "description": v[2]} for k, v in mw.SUPPORTED.items()},
            "unsupported": {k: {"units": v[0], "reason": v[1]} for k, v in mw.UNSUPPORTED.items()}}


@router.post("/scenarios")
async def scenario_save(body: ScenarioIn, request: Request):
    fund, owner = scope(request)
    from api import macro_workspace as mw
    raw = body.model_dump()
    version = raw.pop("expected_version")
    return await call(mw.scenario_save, fund, owner, raw, version)


@router.post("/scenarios/{sid}/run")
async def scenario_run(sid: str, request: Request):
    fund, owner = scope(request)
    from api import macro_workspace as mw
    payload = await call(mw.scenario_get, fund, owner, sid)
    try:
        return await mw.scenario_run(payload)
    except ValueError as e:
        raise HTTPException(422, str(e))


class HandoffIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["overview", "scenario"]
    title: str = Field(min_length=5, max_length=200)
    note: str | None = Field(None, max_length=5000)
    compare: str | None = Field(None, max_length=64)
    scenario_id: str | None = Field(None, max_length=64)
    trade_idea_id: str | None = Field(None, max_length=128)


@router.post("/handoff")
async def handoff(body: HandoffIn, request: Request):
    """Attach the Macro view or a scenario to a research note (workflow 'thesis' record). Never creates orders."""
    fund, owner = scope(request)
    from api import macro_workspace as mw
    return await call(mw.handoff, fund, owner, body.model_dump())


class TradingDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handoff_key: str = Field(min_length=8, max_length=64)
    source: Literal["overview", "scenario"]
    scenario_id: str | None = Field(None, max_length=64)
    compare: str | None = Field(None, max_length=64)
    symbol: str = Field(min_length=1, max_length=32)
    direction: Literal["LONG", "SHORT"]
    thesis: str = Field(min_length=10, max_length=4000)
    invalidation: str = Field(min_length=10, max_length=2000)
    acknowledge_stale: bool = False


@router.post("/handoff/trading-draft")
async def trading_draft(body: TradingDraftIn, request: Request):
    """Create (idempotently) a PROPOSED trade idea from a Macro view or scenario, for review in the existing workflow."""
    fund, owner = scope(request)
    from api import macro_workspace as mw
    return await call(mw.trading_draft, fund, owner, body.model_dump())
