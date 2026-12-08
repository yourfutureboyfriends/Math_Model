"""Macro extras: Fed watch (FOMC statement redline, dissents, tone), world central-bank watch, FINRA margin debt, the ops monitor and screen usage."""
import asyncio
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter()


@router.get("/api/v1/mkt/fedwatch")
async def fed_watch():
    """What changed in the latest FOMC statement versus the previous one, dissents, and a lexicon tone score for recent
    statements and speeches (federalreserve.gov)."""
    from api.marketdata import fedwatch
    from api.marketdata.core import Upstream
    try:
        return await asyncio.to_thread(fedwatch.fedwatch)
    except Upstream as e:
        raise HTTPException(503, str(e))


@router.get("/api/v1/mkt/cbwatch")
async def cb_watch():
    """Recent speeches, decisions and minutes from the Fed, ECB, BoE, BoJ, BoC and RBA, each scored hawkish or dovish
    with the same phrase list, plus each bank's 30-day tone against the prior 60 days (each bank's own RSS feeds)."""
    from api.marketdata import cbwatch
    from api.marketdata.core import Upstream
    try:
        return await asyncio.to_thread(cbwatch.cbwatch)
    except Upstream as e:
        raise HTTPException(503, str(e))


@router.get("/api/v1/mkt/margin-debt")
async def margin_debt():
    """FINRA customer margin debt and free credit balances, monthly since 1997, with year-on-year growth."""
    from api.marketdata import freedata
    from api.marketdata.core import Upstream
    try:
        return await asyncio.to_thread(freedata.margin_debt)
    except Upstream as e:
        raise HTTPException(503, str(e))


@router.get("/api/v1/ops/monitor")
async def ops_monitor():
    """Feed state, open data incidents, the last accuracy audit and recent events (for alerts and due diligence)."""
    from api import ops_monitor as ops
    return await asyncio.to_thread(ops.summary)


@router.get("/api/v1/models/recession/challenger")
async def recession_challenger():
    """The machine-learning challenger to the headline recession model: today's shadow forecast with what drove it,
    its walk-forward record against the headline, its live record and why it is (not) eligible for promotion."""
    from api.models_ml.recession_challenger import get_challenger
    return await asyncio.to_thread(get_challenger)


@router.get("/api/v1/ops/archive")
async def ops_archive():
    """Point-in-time archive: stored file vintages (e.g. the Fed's EBP) and the daily commodity-curve history."""
    from api import vintage_archive as va
    return await asyncio.to_thread(va.status)


class UsageIn(BaseModel):
    events: List[Dict[str, Any]] = Field(default_factory=list, max_length=500)
    known: List[Dict[str, Any]] = Field(default_factory=list, max_length=2000)


@router.post("/api/v1/usage")
async def usage_record(body: UsageIn, request: Request):
    """Screen views from the browser (batched): which panels and functions are actually read."""
    from api import usage
    from api.core import web
    u = web.user(request, None)
    return await asyncio.to_thread(usage.record, u["username"], body.events, body.known)


@router.get("/api/v1/usage/summary")
async def usage_summary(request: Request, days: int = Query(90, ge=7, le=730)):
    """Views per screen over `days`, screens never viewed, and how concentrated use is."""
    from api import usage
    from api.core import web
    web.user(request, None)
    return await asyncio.to_thread(usage.summary, days)


# ── ML engine (api/ml): every forecasting task, its champion, its network challenger and the knowledge scanner ──
@router.get("/api/v1/ml/tasks")
async def ml_tasks(request: Request):
    """Each task's current signal (champion until a network is promoted), record and data checks — without weights.
    Tasks not yet computed this month report ready: false (they compute on first open or at the 07:00 UTC job)."""
    from api.core import web
    from api.ml import engine
    web.user(request, None)
    return {"tasks": await asyncio.to_thread(engine.summary)}


@router.get("/api/v1/ml/tasks/{name}")
async def ml_task(name: str, request: Request):
    """One task in full: signal, champion and network (with weights for the visualizer), attributions, checks,
    walk-forward record, live record and promotion status. If not yet trained this month, returns
    {training: true} at once and trains in the background — poll until available."""
    from api.core import web
    from api.ml import engine
    web.user(request, None)
    d = await asyncio.to_thread(engine.request, name)   # never fits: serves the published result, queues a durable fit if needed
    if d.get("reason") == "unknown task":
        raise HTTPException(404, f"Unknown ML task '{name}'")
    return d


@router.post("/api/v1/ml/tasks/refresh")
async def ml_tasks_refresh(request: Request):
    """Operator refresh of every native task model: one durable native_fit job (pm/quant). An active fit is returned
    instead of starting a second one; the last valid results keep serving until the new ones publish."""
    from api.core import web
    from api.ml import engine
    u = web.user(request, ("pm", "quant"))
    res = await asyncio.to_thread(engine.ensure_fit, u["username"], "manual", True)
    return {"created": res.get("created"), "job": res.get("job"), "reason": res.get("reason")}


@router.get("/api/v1/ml/tasks/{name}/history")
async def ml_task_history(name: str, request: Request):
    """Every model's recalibrated walk-forward forecast by month with the outcome (timeline, ROC, reliability)."""
    from api.core import web
    from api.ml import engine
    web.user(request, None)
    d = await asyncio.to_thread(engine.history, name)
    if d is None:
        raise HTTPException(409, "Not trained yet this month — open the task first")
    return d


@router.get("/api/v1/ml/tasks/{name}/inputs")
async def ml_task_inputs(name: str, request: Request):
    """The task's core inputs month by month with the outcome, for replaying through the network in the browser."""
    import asyncio
    from fastapi import HTTPException
    from api.core import web
    from api.ml import engine
    web.user(request, None)
    out = await asyncio.to_thread(engine.input_history, name)
    if out is None:
        raise HTTPException(404, "No input history for this task")
    return out


@router.get("/api/v1/ml/registry")
async def ml_registry(request: Request):
    """Model registry and operations: stages, promotions, retrain log, latest forecasts."""
    from api.core import web
    from api.ml import engine
    web.user(request, None)
    return await asyncio.to_thread(engine.registry)


@router.post("/api/v1/ml/tasks/{name}/promote")
async def ml_promote(name: str, request: Request):
    """Promote a task's network to serve its signal — only when the validation gate says it is eligible."""
    from api.core import web
    from api.ml import engine
    u = web.user(request, ("pm", "risk"))
    return await web.run(engine.promote, name, u["username"])


@router.delete("/api/v1/ml/tasks/{name}/promote")
async def ml_demote(name: str, request: Request):
    """Return a task to its champion (the kill switch for a promoted network)."""
    from api.core import web
    from api.ml import engine
    web.user(request, ("pm", "risk"))
    return await web.run(engine.demote, name)


@router.get('/api/v1/ml/lifecycle')
async def ml_lifecycle(request: Request):
    from api.core import web
    from api.ml.lifecycle import status
    web.user(request,None)
    return await asyncio.to_thread(status)


class LifecycleTransition(BaseModel):
    identity: str = Field(min_length=3, max_length=400)
    action: str = Field(pattern='^(promote|retire|rollback)$')
    note: str = Field('', max_length=500)
    # The state the caller reviewed (incumbent identity, pointer version, stage). A transition against a
    # registry that changed meanwhile is rejected with 409 instead of acting on an unreviewed state.
    expected: Dict[str, Any] | None = None


@router.post('/api/v1/ml/lifecycle/transition')
async def ml_lifecycle_transition(body: LifecycleTransition, request: Request):
    """Move one artifact through its own owner's gate. A request the evidence cannot support is
    recorded as a hold rather than being forced through."""
    from api.core import web
    from api.ml.lifecycle import transition
    from api.ml.lifecycle import StaleTransition
    u = web.user(request, ("pm", "risk"))
    if body.expected is not None and len(str(body.expected)) > 1000:
        raise HTTPException(400, 'expected is too large')
    try:
        return await asyncio.to_thread(transition, body.identity, body.action, u["username"],
                                       u.get("roles") or [u.get("role")], body.note, body.expected)
    except StaleTransition as e:
        raise HTTPException(409, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get('/api/v1/ml/factor-discovery')
async def ml_factor_discovery(request: Request):
    from api.core import web
    from api.ml.factor_discovery import status
    web.user(request,None)
    out=await asyncio.to_thread(status)
    # Polled every 15 s: only the columns the factor lab shows. Full evaluations: /api/v1/ml/experiments/{run_id}.
    keep=('factor','task','recipe','discovery_gain','recent_48m_gain','p_value','adjusted_p','trials_searched','status','reason','hypothesis')
    out['results']=[{k:r.get(k) for k in keep if k in r} for r in out.get('results',[])]
    return out


@router.post('/api/v1/ml/factor-discovery')
async def ml_factor_discovery_run(request: Request):
    from api.core import web
    from api.ml.factor_discovery import request as run
    u=web.user(request,('pm','quant'))
    return await asyncio.to_thread(run,False,u['username'],'manual')


@router.get("/api/v1/ml/knowledge")
async def ml_knowledge(request: Request):
    """The knowledge scanner: the latest test of every candidate indicator and which a person approved."""
    from api.core import web
    from api.models_ml import knowledge_scanner as ks
    web.user(request, None)
    return {"scan": await asyncio.to_thread(ks.latest_scan), "approved": await asyncio.to_thread(ks.approved),
            "registry": {k: {"label": v[0], "transform": v[1], "why": v[2]} for k, v in ks.REGISTRY.items()}}


@router.post("/api/v1/ml/knowledge/{series}/approve")
async def ml_knowledge_approve(series: str, request: Request):
    """Add an indicator that passed the scanner's gate to the challenger's inputs (a person's decision)."""
    from api.core import web
    from api.models_ml import knowledge_scanner as ks
    u = web.user(request, ("pm", "risk"))
    return await web.run(ks.approve, series.upper(), u["username"])


@router.delete("/api/v1/ml/knowledge/{series}/approve")
async def ml_knowledge_revoke(series: str, request: Request):
    from api.core import web
    from api.models_ml import knowledge_scanner as ks
    web.user(request, ("pm", "risk"))
    return await web.run(ks.revoke, series.upper())


@router.get("/api/v1/ml/features")
async def ml_features(request: Request):
    """The ML feature store: every input the engine can use, its source and the months it covers."""
    from api.core import web
    from api.ml import features as F
    web.user(request, None)
    feats = await asyncio.to_thread(F.load)
    cov = F.coverage(feats)
    for k, v in cov.items():
        v["source"] = F.FEATURES.get(k, ("", "", ""))[2]
    return {"features": cov}


@router.get('/api/v1/ml/workflow-opinion')
async def workflow_opinion(request: Request, domain: str = Query(pattern="^(valuation|options|pe|execution)$"),
                           subject: str = Query(min_length=1, max_length=80)):
    from api.core import web
    from api.ml.workflow_opinions import report
    web.user(request, ("pm", "quant", "analyst", "risk", "trader"))
    return await web.run(report, domain, subject)


@router.get('/api/v1/ml/desk-opinions')
async def desk_opinions(request: Request):
    """Read the current research cohort without queuing a fit on navigation."""
    from api.core import web
    from api.ml import deep
    from api.ml.tasks import TASKS
    web.user(request, None)
    report = await asyncio.to_thread(deep.peek)
    forecasts = (report or {}).get("now", {})
    return {"as_of": (report or {}).get("as_of"), "opinions": [
        {"task": task.name, "question": task.title, "probability": forecasts.get(task.name)}
        for task in TASKS.values()]}


@router.get('/api/v1/ml/deep/status')
async def ml_deep_status(request: Request):
    from api.core import web
    from api.ml import deep
    web.user(request,None)
    return deep.status()


@router.post('/api/v1/ml/deep/retrain')
async def ml_deep_retrain(request: Request):
    from api.core import web
    from api.ml import deep
    web.user(request,('pm','quant'))
    return deep.request_retrain()


@router.post('/api/v1/ml/deep/learn')
async def ml_deep_learn(request: Request):
    from api.core import web
    from api.ml.continual import cycle
    web.user(request,('pm','quant'))
    return await asyncio.to_thread(cycle)


@router.get('/api/v1/ml/tasks/{name}/visualizer')
async def ml_visualizer(name: str, request: Request):
    from api.core import web
    from api.ml import visualizer
    web.user(request,None)
    return visualizer.request(name)


@router.get('/api/v1/ml/deep/live')
async def ml_live_state(request: Request):
    from api.core import web
    from api.ml import live
    web.user(request,None)
    return live.status()


@router.post('/api/v1/ml/deep/live/refresh')
async def ml_live_refresh(request: Request):
    from api.core import web
    from api.ml import live
    web.user(request,('pm','quant'))              # starts a model fit: same roles as retrain and learn
    return live.request_refresh()


@router.get('/api/v1/ml/online/status')
async def ml_online_status(request: Request):
    from api.core import web
    from api.ml.online import status
    web.user(request,None)
    return status()


@router.get('/api/v1/ml/research/graph')
async def ml_research_graph(request: Request):
    from api.core import web
    from api.ml.research_graph import build
    web.user(request,None)
    return await asyncio.to_thread(build)


@router.get('/api/v1/ml/autonomous/status')
async def ml_autonomous_status(request: Request):
    from api.core import web
    from api.ml.autonomous import status
    web.user(request,None)
    return await asyncio.to_thread(status)


@router.post('/api/v1/ml/autonomous/run')
async def ml_autonomous_run(request: Request):
    from api.core import web
    from api.ml.autonomous import request as queue
    web.user(request,('pm','quant'))
    return queue(manual=True)
