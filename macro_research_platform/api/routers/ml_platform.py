"""ML platform operations: durable jobs, data contracts, experiments, artifacts, forecasts and serving.

Reads need any signed-in user. Submitting a job needs the role its kind declares (api/ml/jobs.py);
cancelling needs the job's owner or a pm/risk role. Payloads are size-limited by their schemas.
"""
import asyncio
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter()


def _user(request, roles=None):
    from api.core import web
    return web.user(request, roles)


class JobIn(BaseModel):
    kind: str = Field(min_length=3, max_length=40, pattern='^[a-z_]+$')
    config: Dict[str, Any] = Field(default_factory=dict)


@router.get('/api/v1/ml/jobs')
async def ml_jobs(request: Request, limit: int = Query(50, ge=1, le=200), state: Optional[str] = None,
                  kind: Optional[str] = None):
    """Durable job history (newest first) with state, stage, progress, attempts, budgets and failure reasons."""
    from api.ml import jobs
    _user(request)
    if state and state not in jobs.STATES:
        raise HTTPException(400, 'Unknown state')
    return {'jobs': await asyncio.to_thread(jobs.list_jobs, limit, state, kind),
            'health': await asyncio.to_thread(jobs.health)}


@router.get('/api/v1/ml/jobs/{job_id}')
async def ml_job(job_id: str, request: Request):
    from api.ml import jobs
    _user(request)
    try:
        return await asyncio.to_thread(jobs.get, job_id)
    except LookupError:
        raise HTTPException(404, 'Unknown job')


@router.get('/api/v1/ml/jobs/{job_id}/log')
async def ml_job_log(job_id: str, request: Request, lines: int = Query(80, ge=1, le=400)):
    """Tail of the worker's own log (stdout/stderr). Secrets are never printed by the handlers."""
    from api.ml import jobs, research_ledger as L
    _user(request)
    if not job_id.isalnum():
        raise HTTPException(400, 'Invalid job id')
    await asyncio.to_thread(jobs.get, job_id, False)
    path = L.ROOT / 'job_logs' / f'{job_id}.log'
    if not path.exists():
        return {'lines': [], 'note': 'No output recorded'}
    text = path.read_bytes()[-64000:].decode('utf-8', 'replace').splitlines()[-lines:]
    return {'lines': text}


@router.post('/api/v1/ml/jobs')
async def ml_job_submit(body: JobIn, request: Request):
    """Queue a job. An identical queued/running job is returned instead of starting a duplicate."""
    from api.ml import jobs
    try:
        spec = jobs.spec(body.kind)
    except ValueError as e:
        raise HTTPException(400, str(e))
    u = _user(request, spec['roles'])
    try:
        out = await asyncio.to_thread(jobs.submit, body.kind, u['username'], body.config, None, 'manual')
    except ValueError as e:
        raise HTTPException(400, str(e))
    from api.core import web
    web.audit(u['username'], 'ml_job_submit', f"{body.kind} {'queued' if out['created'] else 'deduplicated'}", target=out['job']['id'])
    return out


@router.post('/api/v1/ml/jobs/{job_id}/cancel')
async def ml_job_cancel(job_id: str, request: Request):
    from api.ml import jobs
    u = _user(request)
    try:
        job = await asyncio.to_thread(jobs.get, job_id, False)
    except LookupError:
        raise HTTPException(404, 'Unknown job')
    roles = set(u.get('roles') or []) | {u.get('role')}
    if job['owner'] != u['username'] and not roles & {'pm', 'risk', 'admin'}:
        raise HTTPException(403, 'Only the job owner or a pm/risk user can cancel this job')
    out = await asyncio.to_thread(jobs.cancel, job_id, u['username'])
    from api.core import web
    web.audit(u['username'], 'ml_job_cancel', out['decision'], target=job_id)
    return out


@router.get('/api/v1/ml/ops/health')
async def ml_ops_health(request: Request):
    """Worker and queue health, storage, provider availability, dataset freshness, artifact integrity,
    serving inference failures and the latest calibration/coverage states."""
    _user(request)
    return await asyncio.to_thread(_health)


def _health():
    from api.ml import artifacts, factor_serving, jobs, research_ledger as L
    out = {'jobs': jobs.health()}
    try:
        out['storage'] = artifacts.storage()
    except Exception as e:  # noqa: BLE001
        out['storage'] = {'error': type(e).__name__}
    integrity = L.events('integrity_check', 1)
    out['artifact_integrity'] = integrity[0] if integrity else {'ok': None, 'note': 'No integrity check has run yet'}
    failures = L.events('agent_unavailable', 3) + L.events('agent_recipe_failure', 3)
    successes = [r['recorded_at'] for r in L.events('agent_proposals', 1) + L.events('agent_recipes', 1)]
    successes += [r['recorded_at'] for r in L.events('task_suggestions', 5) if (r.get('provider') or {}).get('used')]
    failures += [{'recorded_at': r['recorded_at'], 'reason': r['provider'].get('failure')} for r in L.events('task_suggestions', 5)
                 if (r.get('provider') or {}).get('failure')]
    out['provider'] = {'recent_failures': [{'at': f['recorded_at'], 'reason': f.get('reason')} for f in failures][:5],
                       'last_success': max(successes) if successes else None,
                       'fallback': 'Deterministic factor generation runs whenever the provider fails.'}
    contract = L.events('data_contract', 1)
    out['datasets'] = ({'as_of': contract[0]['recorded_at'], 'classes': contract[0]['classes'],
                        'quality_failures': contract[0]['quality_failures']} if contract
                       else {'note': 'No data contract recorded yet; the next discovery run records one.'})
    try:
        inf = factor_serving.inference_log(50)
        out['serving'] = {'pointers': len(factor_serving.pointers(fresh=True)), 'recent_inferences': len(inf),
                          'recent_fallbacks': [i for i in inf if i.get('fallback')][:5],
                          'median_latency_ms': sorted(i['latency_ms'] for i in inf)[len(inf) // 2] if inf else None}
    except Exception as e:  # noqa: BLE001
        out['serving'] = {'error': type(e).__name__}
    out['training_failures'] = [{'at': r['recorded_at'], 'task': r.get('task'), 'reason': r.get('reason'), 'detail': r.get('detail')}
                                for r in L.events('task_failed', 10)]
    return out


@router.get('/api/v1/ml/data/catalogue')
async def ml_data_catalogue(request: Request):
    """Data contracts: provider, units, frequency, lag, availability class, version, quality and receipts."""
    from api.ml import data_contracts
    _user(request)
    return await asyncio.to_thread(data_contracts.catalogue)


@router.get('/api/v1/ml/data/targets')
async def ml_data_targets(request: Request):
    from api.ml import data_contracts
    from api.ml.tasks import TASKS
    _user(request)
    return {'targets': [data_contracts.target_contract(t) for t in TASKS.values()]}


@router.get('/api/v1/ml/experiments')
async def ml_experiments(request: Request, limit: int = Query(20, ge=1, le=100)):
    from api.ml import artifacts
    _user(request)
    return {'runs': await asyncio.to_thread(artifacts.runs, limit)}


@router.get('/api/v1/ml/experiments/{run_id}')
async def ml_experiment(run_id: str, request: Request):
    """One run: lineage (datasets, batches, candidates, replays) and every recorded evaluation."""
    from api.ml import artifacts, research_ledger as L
    _user(request)
    try:
        lineage = await asyncio.to_thread(artifacts.lineage, run_id)
    except LookupError:
        raise HTTPException(404, 'Unknown run')
    rows = [r for r in L.events('evaluation', 100000) if r['identity'].startswith(run_id + ':')]
    keep = ('factor', 'task', 'recipe', 'sources', 'status', 'reason', 'discovery_gain', 'recent_48m_gain', 'p_value',
            'adjusted_p', 'trials_searched', 'evaluation_months', 'from', 'to', 'gain_ci90', 'metrics', 'calibration',
            'subgroups', 'model_comparison', 'regularization', 'candidate_id', 'hypothesis', 'positives', 'protocol')
    skipped = [r for r in L.events('trial_skipped', 100000) if r['identity'].startswith(run_id + ':')]
    return {**lineage, 'results': [{k: r.get(k) for k in keep} for r in rows], 'skipped': skipped[:200]}


@router.get('/api/v1/ml/artifacts/storage')
async def ml_artifact_storage(request: Request, older_than_days: int = Query(30, ge=1, le=3650)):
    from api.ml import artifacts
    _user(request)
    storage = await asyncio.to_thread(artifacts.storage)
    plan = await asyncio.to_thread(artifacts.retention_plan, older_than_days)
    return {'storage': storage, 'retention_plan': {k: v for k, v in plan.items() if k != 'would_delete'}}


@router.get('/api/v1/ml/forecasts')
async def ml_forecasts(request: Request):
    """Shadow forecasts with issue time, origin, maturity and outcome; abstentions and label revisions."""
    _user(request)
    return await asyncio.to_thread(_forecasts)


def _forecasts():
    from api.ml import research_ledger as L
    from api.ml.factor_shadow import shift
    outcomes = {r['identity']: r for r in L.events('outcome', 100000)}
    rows = []
    for f in L.events('forecast', 2000):
        o = outcomes.get(f['identity'])
        rows.append({'id': f['identity'], 'candidate_id': f['candidate_id'], 'task': f.get('task'), 'origin': f['origin'],
                     'issued_at': f['issued_at'], 'as_of': f.get('as_of'), 'horizon': f.get('horizon'),
                     'matures': shift(f['origin'], f.get('known_after', 0)), 'challenger': f.get('challenger'),
                     'baseline': f.get('baseline'), 'label_set': f.get('label_set'),
                     'model_digest': f.get('model_digest'), 'outcome': None if o is None else o['target'],
                     'scored_at': None if o is None else o['observed_at'],
                     'prospective': f['issued_at'] < f['origin'] + '-01T00:00:00+00:00'})
    return {'forecasts': rows, 'abstentions': L.events('abstention', 200), 'label_revisions': L.events('label_revision', 200),
            'scores': L.events('shadow_score', 200),
            'policy': 'Forecasts are issued before their origin month and never replaced; only matured outcomes are scored. Backdated rows never count.'}


@router.get('/api/v1/ml/research/hypotheses')
async def ml_hypotheses(request: Request):
    """Recorded AI/deterministic hypotheses, recipes, research-only task suggestions and coverage gaps."""
    from api.ml import research_ledger as L
    _user(request)
    return {'hypotheses': L.events('agent_proposals', 20), 'recipes': L.events('agent_recipes', 20),
            'task_suggestions': L.events('task_suggestions', 10),
            'provider_failures': L.events('agent_unavailable', 20) + L.events('agent_recipe_failure', 20),
            'skipped_duplicates': L.events('trial_skipped', 50),
            'policy': 'Model output is untrusted data: validated against schemas and the catalogue, it cannot change evaluation rules, run code or promote a model.'}


@router.get('/api/v1/ml/serving')
async def ml_serving(request: Request):
    from api.ml import factor_serving
    _user(request)
    return await asyncio.to_thread(factor_serving.status)
