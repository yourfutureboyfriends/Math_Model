"""ML platform operations: durable jobs, data contracts, experiments, artifacts, forecasts and serving.

Reads need any signed-in user. Submitting a job needs the role its kind declares (api/ml/jobs.py);
cancelling needs the job's owner or a pm/risk role. Payloads are size-limited by their schemas.
"""
import asyncio
from typing import Any, Dict, List, Optional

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


# ── candidate decisions, revisions, campaigns, retraining, comparisons, policy ──
@router.get('/api/v1/ml/candidates')
async def ml_candidates(request: Request):
    """Every screened recipe and shadow candidate with its stage (exploratory … eligible / held)."""
    from api.ml import candidate_report
    _user(request)
    return await asyncio.to_thread(candidate_report.listing)


@router.get('/api/v1/ml/candidates/{candidate_id}')
async def ml_candidate_report(candidate_id: str, request: Request):
    from api.ml import candidate_report
    _user(request)
    if not candidate_id.isalnum() or len(candidate_id) > 80:
        raise HTTPException(400, 'Invalid candidate id')
    try:
        return await asyncio.to_thread(candidate_report.report, candidate_id)
    except LookupError:
        raise HTTPException(404, 'Unknown candidate')


@router.get('/api/v1/ml/data/periods')
async def ml_data_periods(request: Request, series: str = Query(..., min_length=1, max_length=200)):
    """Observation periods recorded for one series with their event counts."""
    from api.ml import data_contracts as D
    _user(request)

    def work():
        with D.receipts_db() as c:
            rows = c.execute("SELECT period, count(*) n, sum(kind IN ('revision','reversion')) r, min(received_at) first,"
                             " max(received_at) last FROM observations WHERE series=? GROUP BY period ORDER BY period", (series,)).fetchall()
        return {'series': series, 'periods': [dict(r) for r in rows]}
    return await asyncio.to_thread(work)


@router.get('/api/v1/ml/data/revisions')
async def ml_data_revisions(request: Request, series: str = Query(..., min_length=1, max_length=200),
                            period: str = Query(..., pattern=r'^\d{4}-\d{2}$'), cutoff: Optional[str] = Query(None, max_length=40)):
    """First-observed, as-known-at-cutoff and latest values plus the complete revision history for one period."""
    from api.ml import candidate_report, data_contracts as D
    _user(request)

    def work():
        history = D.history(series, period)
        if not history:
            return {'series': series, 'period': period, 'history': [], 'first': None, 'as_known_at': None, 'latest': None,
                    'note': 'No recorded observation for this period. Earlier vintages are not reconstructed.'}
        try:
            known = D.as_known_at(series, cutoff, period).get(period) if cutoff else None
        except ValueError as e:
            raise HTTPException(400, f'Invalid cutoff: {e}')
        from api.ml import research_ledger as L
        contract = next((r for r in L.events('dataset_version', 100000) if r.get('key') == series), None)
        versions = sorted({h['version'] for h in history if h.get('version')})
        return {'series': series, 'period': period, 'history': history, 'first': history[0], 'latest': history[-1],
                'as_known_at': known, 'cutoff': cutoff, 'availability': (contract or {}).get('availability'),
                'availability_note': (contract or {}).get('availability_note'), 'migration': D.migration_status(),
                'usage': {v: candidate_report.series_usage(v) for v in versions[:10]},
                'note': 'Recorded receipts start when this archive first saw a value. Values before that are the provider\'s revised history, not vintages.'}
    return await asyncio.to_thread(work)


class CampaignIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    tasks: List[str] = Field(min_length=1, max_length=6)
    max_candidates: int = Field(3, ge=1, le=10)
    max_final_evaluations: int = Field(1, ge=1, le=3)
    final_months: int = Field(24, ge=6, le=60)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    expected_version: Optional[int] = None


class MemberIn(BaseModel):
    candidate_id: str = Field(min_length=8, max_length=80, pattern='^[A-Za-z0-9]+$')


class SealIn(BaseModel):
    expected_version: Optional[int] = None


class EvaluateIn(BaseModel):
    op_key: str = Field(min_length=4, max_length=80, pattern='^[A-Za-z0-9_:-]+$')


async def _campaign_call(fn, *args, **kw):
    from api.ml import campaigns
    try:
        return await asyncio.to_thread(fn, *args, **kw)
    except campaigns.Stale as e:
        raise HTTPException(409, f'Stale: {e}')
    except campaigns.Hold as e:
        raise HTTPException(409, f'Held: {e}')
    except LookupError:
        raise HTTPException(404, 'Unknown campaign or operation')
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get('/api/v1/ml/campaigns')
async def ml_campaigns(request: Request):
    from api.ml import campaigns
    _user(request)
    return {'campaigns': await asyncio.to_thread(campaigns.list_campaigns),
            'access_policy': campaigns.__doc__.split('Access policy')[1].split('Boundary:')[0].strip(' -\n'),
            'boundary': 'Application controls only. Outcome labels are public economic data; a privileged operator can read them elsewhere or read the database files directly.'}


@router.get('/api/v1/ml/campaigns/{cid}')
async def ml_campaign(cid: str, request: Request):
    from api.ml import campaigns
    _user(request)
    return await _campaign_call(campaigns.view, cid)


@router.post('/api/v1/ml/campaigns')
async def ml_campaign_open(body: CampaignIn, request: Request):
    from api.ml import campaigns
    u = _user(request, ('pm', 'risk'))
    return await _campaign_call(campaigns.open_campaign, body.name, body.tasks, u['username'],
                                max_candidates=body.max_candidates, max_final_evaluations=body.max_final_evaluations,
                                final_months=body.final_months)


@router.post('/api/v1/ml/campaigns/{cid}/candidates')
async def ml_campaign_register(cid: str, body: MemberIn, request: Request):
    from api.ml import campaigns
    u = _user(request, ('pm', 'risk'))
    return await _campaign_call(campaigns.register_candidate, cid, body.candidate_id, u['username'])


@router.post('/api/v1/ml/campaigns/{cid}/seal')
async def ml_campaign_seal(cid: str, request: Request, body: Optional[SealIn] = None):
    from api.ml import campaigns
    u = _user(request, ('pm', 'risk'))
    return await _campaign_call(campaigns.seal, cid, u['username'], (body or SealIn()).expected_version)


@router.post('/api/v1/ml/campaigns/{cid}/evaluate')
async def ml_campaign_evaluate(cid: str, body: EvaluateIn, request: Request):
    """Reserve one final evaluation (idempotent by op_key) and queue the durable job that performs it."""
    from api.ml import campaigns
    u = _user(request, ('pm', 'risk'))
    return await _campaign_call(campaigns.reserve_evaluation, cid, body.op_key, u['username'])


@router.post('/api/v1/ml/campaigns/{cid}/operations/{op_key}/resume')
async def ml_campaign_resume(cid: str, op_key: str, request: Request):
    from api.ml import campaigns
    u = _user(request, ('pm', 'risk'))
    return await _campaign_call(campaigns.resume_evaluation, op_key, u['username'])


@router.post('/api/v1/ml/campaigns/{cid}/{action}')
async def ml_campaign_end(cid: str, action: str, body: ReasonIn, request: Request):
    from api.ml import campaigns
    u = _user(request, ('pm', 'risk'))
    if action not in ('close', 'invalidate'):
        raise HTTPException(404, 'Unknown action')
    fn = campaigns.close if action == 'close' else campaigns.invalidate
    return await _campaign_call(fn, cid, u['username'], body.reason, body.expected_version)


@router.get('/api/v1/ml/maturity')
async def ml_maturity(request: Request):
    """Forecast maturity calendar: origin, target interval, issue time, information cutoff, estimated and actual
    outcome availability, campaign restriction and outstanding work. Restricted outcomes are never shown."""
    _user(request)
    return await asyncio.to_thread(_maturity)


def _maturity():
    from datetime import datetime, timezone
    from api.ml import campaigns, research_ledger as L
    from api.ml.forecast_contract import HORIZON, _shift
    month = datetime.now(timezone.utc).strftime('%Y-%m')
    windows = campaigns.restricted_windows()
    vaulted = campaigns.vaulted_identities()
    outcomes = {r['identity']: r for r in L.events('outcome', 100000)}
    rows = []
    for f in L.events('forecast', 5000):
        h = HORIZON.get(f.get('task'))
        matures = _shift(f['origin'], f.get('known_after', 0))
        o = outcomes.get(f['identity'])
        restricted = campaigns.restricted(f.get('task'), f['origin'], windows)
        if o:
            state, action = 'scored', None
        elif f['identity'] in vaulted:
            state, action = 'collected (restricted)', 'Disclosed only by the campaign final evaluation'
        elif matures >= month:
            state, action = 'awaiting maturity', f'Outcome expected after {matures}'
        else:
            state, action = 'label missing', 'Matured but no observed label yet: check the target source and publication delay'
        rows.append({'id': f['identity'], 'candidate_id': f['candidate_id'], 'task': f.get('task'), 'origin': f['origin'],
                     'target_interval': [f['origin'], _shift(f['origin'], (h or 1) - 1)], 'issued_at': f['issued_at'],
                     'info_cutoff': f.get('as_of'), 'estimated_maturity': matures, 'state': state, 'restricted': restricted,
                     'scored_at': o['observed_at'] if o else None, 'next_action': action,
                     'outcome': None if (restricted or not o) else o['target']})
    tasks = {}
    from api.ml.tasks import TASKS
    for name, t in TASKS.items():
        tasks[name] = {'horizon_months': HORIZON.get(name), 'known_after_months': t.known_after,
                       'publication_note': f'A label for target month M is final {t.known_after} months later.',
                       'restricted_windows': [w for w in windows if w['task'] == name]}
    return {'forecasts': rows, 'tasks': tasks, 'month': month, 'vaulted_counts': campaigns.vault_counts(),
            'empty_reason': None if rows else ('No shadow forecast exists: no recipe has survived the multiplicity-corrected screen, '
                                               'so nothing has been enrolled. A forecast appears here only after a candidate is enrolled '
                                               'and its first eligible origin is issued; its outcome then matures after the task\'s known-after delay.'),
            'legend': 'Estimated maturity is calendar arithmetic (target month + known-after delay); "scored" means an observed label was recorded.'}


@router.get('/api/v1/ml/efficiency')
async def ml_efficiency(request: Request):
    """Research efficiency from recorded jobs, runs and comparisons. Development evidence only; no ranking across
    incompatible experiments."""
    _user(request)
    return await asyncio.to_thread(_efficiency)


def _efficiency():
    from collections import Counter
    from datetime import datetime
    from api.ml import artifacts, jobs, research_ledger as L
    js = jobs.list_jobs(500)
    by_kind = {}
    for j in js:
        k = by_kind.setdefault(j['kind'], {'label': j['label'], 'states': Counter(), 'seconds': 0.0})
        k['states'][j['state']] += 1
        if j['started_at'] and j['finished_at']:
            k['seconds'] += (datetime.fromisoformat(j['finished_at']) - datetime.fromisoformat(j['started_at'])).total_seconds()
    for k in by_kind.values():
        total = sum(k['states'].values())
        k['states'] = dict(k['states'])
        k['rates'] = {s: round(k['states'].get(s, 0) / total, 3) for s in ('completed', 'failed', 'cancelled', 'interrupted')}
        k['seconds'] = round(k['seconds'], 1)
    evaluations = L.events('evaluation', 100000)
    statuses = Counter(e.get('status') for e in evaluations)
    reasons = Counter(e.get('reason') for e in evaluations if e.get('reason'))
    comparisons = []
    for c in L.events('comparison', 50):
        r = c['result']
        if not r.get('available'):
            continue
        models = r['models']
        base = models.get('base_rate', {}).get('brier')
        simplest = models.get('logistic', {}).get('brier')
        comparisons.append({'task': c['task'], 'factor': c.get('factor'), 'months': r['months'], 'at': c['at'],
                            'models': {k: {'brier': v['brier'], 'skill_vs_base_rate': (1 - v['brier'] / base) if base else None,
                                           'vs_logistic': (simplest - v['brier']) if simplest is not None else None,
                                           'cpu_seconds': round(v['cost']['fit_seconds'] + v['cost']['predict_seconds'], 2)}
                                       for k, v in models.items()}})
    candidates = L.events('candidate', 100000)
    return {'trials': {'unique': len(evaluations), 'duplicates_avoided': len(L.events('trial_skipped', 100000)),
                       'statuses': dict(statuses), 'failure_reasons': dict(reasons), 'passed_screening': statuses.get('needs prospective validation', 0)},
            'jobs': by_kind, 'storage': artifacts.storage(),
            'comparisons': comparisons,
            'evidence_gaps': [g for g in (
                None if statuses.get('needs prospective validation') else 'No recipe has passed the multiplicity-corrected screen, so no shadow candidate exists.',
                None if candidates else 'No prospective forecast can be issued or scored until a candidate is enrolled.',
                'Native forecasts logged before 2026-11-13 lack target version and artifact identity and cannot be paired.') if g],
            'separation': {'development': 'Screening, comparisons and their costs use revised history examined by repeated searches.',
                           'prospective': f"{len(L.events('outcome', 100000))} public matured shadow outcomes; restricted outcomes are not counted here."},
            'note': 'Comparisons are shown per task and factor only; different tasks and datasets are never ranked together.'}


@router.get('/api/v1/ml/retraining')
async def ml_retraining(request: Request):
    from api.ml import retraining
    _user(request)
    return await asyncio.to_thread(retraining.status)


@router.post('/api/v1/ml/retraining/{action}')
async def ml_retraining_control(action: str, request: Request, body: Optional[ReasonIn] = None):
    from api.ml import retraining
    u = _user(request, ('pm', 'risk'))
    if action not in ('pause', 'resume'):
        raise HTTPException(404, 'Unknown action')
    return await asyncio.to_thread(retraining.set_paused, action == 'pause', u['username'], (body.reason if body else ''))


@router.get('/api/v1/ml/comparisons')
async def ml_comparisons(request: Request):
    from api.ml import comparison
    _user(request)
    return {'comparisons': await asyncio.to_thread(comparison.listing), 'excluded_models': comparison.EXCLUDED,
            'protocol': comparison.PROTOCOL}


@router.get('/api/v1/ml/promotion-policy')
async def ml_promotion_policy(request: Request):
    from api.ml.forecast_contract import policy, REASONS
    _user(request)
    return {**policy(), 'exclusion_reasons': REASONS}
