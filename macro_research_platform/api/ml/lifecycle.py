"""Unified model lifecycle: one identity contract over three serving owners, plus authorized transitions.

A combined read-only table is not a lifecycle. Each family keeps its own gate and approval path; this
module resolves a stable identity for every artifact, derives its effective stage from evidence rather
than from a stored label, and routes a transition request to the adapter that actually owns serving.
Where the evidence a gate requires does not exist, the request is recorded as an explicit hold.
"""
import json
import sqlite3
from datetime import datetime, timezone

from api.ml import research_ledger as L

# Transitions this module will route. Registration and shadow enrollment are not here: they are
# performed by the owner that created the artifact (engine training, the institutional pipeline,
# factor enrollment) because only it can attest the bundle.
ACTIONS = ('promote', 'retire', 'rollback')
# Months after which a calibration cohort no longer describes the current regime.
STALE_CALIBRATION_MONTHS = 60
# A promotion needs this many matured origins scored against the serving incumbent, not against the
# candidate's own ablation. Below it, the comparison is noise whatever its sign.
MINIMUM_PAIRED_ORIGINS = 24


def _month_number(month):
    return int(month[:4]) * 12 + int(month[5:])


def _shift(month, n):
    value = _month_number(month) - 1 + n
    return f'{value // 12:04d}-{value % 12 + 1:02d}'


def native_version(task, model):
    """Stable identity of the native artifact that actually serves this month: the training month, the
    walk-forward record it was gated on, the engine code and (for deep models) the configuration
    fingerprint. A config name or a generic 'v1' is not an artifact identity."""
    import hashlib
    from pathlib import Path
    from api.ml import engine
    from api.ml.deep_config import fingerprint
    d = engine.cached(task)
    if not d:
        return 'untrained'
    code = hashlib.sha256(Path(engine.__file__).read_bytes()).hexdigest()
    body = {'task': task, 'model': model, 'month': d.get('month'), 'backtest': d.get('backtest_key'), 'engine': code,
            'deep': fingerprint() if model in ('deep_sequence', 'average') else None}
    return f"{d.get('month')}-{L.digest(body)[:12]}"


def incumbent(task):
    """The model whose probability the platform actually serves for this task, right now."""
    from api.ml import autonomous, engine
    try:
        from api.ml import factor_serving
        pointer = factor_serving.pointers().get(task)
    except Exception:  # noqa: BLE001 — serving store unavailable: fall through to the native owners
        pointer = None
    if pointer:
        return {'model': 'factor:' + pointer['candidate_id'], 'identity': 'factor:' + pointer['candidate_id'],
                'approved_by': pointer['approved_by'], 'approved_at': pointer['approved_at'],
                'version': pointer['version'], 'source': 'factor serving pointer'}
    served = engine.promoted(task)
    if served:
        return {'model': served['model'], 'identity': f"native:{task}:{served['model']}", 'approved_by': served['approved_by'],
                'approved_at': served['approved_at'], 'source': 'native promotion', 'version': 0}
    signal = autonomous.served(task)
    if signal:
        return {'model': 'autonomous_tft', 'artifact': signal.get('model_id'), 'identity': 'institutional:' + str(signal.get('model_id')),
                'source': 'institutional gate promotion', 'version': 0}
    return {'model': 'champion', 'identity': f'native:{task}:champion', 'source': 'default reference model', 'version': 0}


def incumbent_log(task, model):
    """The serving model's own logged probability per origin, newest log winning.

    Deep/average rows accumulate under every fingerprint they were ever trained with, and rows from
    an obsolete fingerprint describe a model that no longer serves. Matching on the exact live keys
    keeps those out of the cohort instead of letting the newest timestamp pick a stale artifact.

    A row only counts if it was logged no later than the month it forecasts: the month label alone is
    not proof that the forecast was issued on time, and a backfilled row would be a backdated forecast.
    A factor incumbent's log is its own frozen ledger forecasts, which are issued before their origin.
    """
    if model.startswith('factor:'):
        cid = model.split(':', 1)[1]
        return {r['origin']: r['challenger'] for r in L.events('forecast', 100000)
                if r.get('candidate_id') == cid and r.get('issued_at', '9') < r['origin'] + '-01T00:00:00+00:00'}
    from api.ml import engine
    from api.ml.deep_config import fingerprint
    keys = [model] + ([model + '__' + fingerprint()] if model in ('deep_sequence', 'average') else [])
    engine._init()
    with engine._conn() as c:
        rows = c.execute('SELECT month, probability FROM ml_forecasts WHERE task=? AND model IN (%s)'
                         ' AND substr(logged_at,1,7)<=month ORDER BY logged_at' % ','.join('?' * len(keys)), (task, *keys)).fetchall()
    return {r['month']: r['probability'] for r in rows}


def _cohort(scored, issued, serving, logged):
    """Pure pairing math, so `status()` can preload the ledger once instead of per candidate."""
    matched = sorted(set(scored) & set(logged) & set(issued))
    if not matched:
        return {'available': False, 'reason': 'No matured origin forecast by both the candidate and the serving incumbent',
                'incumbent': serving, 'candidate_origins': len(scored), 'incumbent_origins': len(logged)}
    pairs = [(scored[m]['target'], issued[m]['challenger'], logged[m]) for m in matched]
    challenger = sum((p - y) ** 2 for y, p, _ in pairs) / len(pairs)
    reference = sum((i - y) ** 2 for y, _, i in pairs) / len(pairs)
    return {'available': True, 'incumbent': serving, 'origins': len(matched),
            'from': matched[0], 'to': matched[-1],
            'candidate_brier': round(challenger, 6), 'incumbent_brier': round(reference, 6),
            'brier_gain_vs_incumbent': round(reference - challenger, 6),
            'sufficient': len(matched) >= MINIMUM_PAIRED_ORIGINS,
            'note': 'Matched origins only. An incumbent that logged no forecast for an origin is excluded, not imputed.'}


def incumbent_cohort(candidate_id):
    """Paired comparison of one factor candidate against the serving incumbent on matched origins.

    Returns `available: False` naming the missing piece rather than approximating it: a cohort
    measured against the candidate's own ablation is not evidence about replacing what serves.
    """
    record = next((c for c in L.events('candidate', 100000) if c['identity'] == candidate_id), None)
    if record is None:
        return {'available': False, 'reason': 'Unknown candidate identity'}
    task = record['specification']['task']
    serving = incumbent(task)
    scored = {r['origin']: r for r in L.events('outcome', 100000) if r['candidate_id'] == candidate_id}
    issued = {r['origin']: r for r in L.events('forecast', 100000) if r['candidate_id'] == candidate_id}
    return _cohort(scored, issued, serving, incumbent_log(task, serving['model']))


def calibration_state(uncertainty, now=None):
    """Explicit insufficient / stale / current states, derived at read time.

    The ledger is append-only, so a stored status would freeze the judgement at enrollment. Staleness
    is a function of the current date and must be recomputed whenever it is reported.
    """
    now = now or datetime.now(timezone.utc)
    state = dict(uncertainty or {})
    quantile, through = state.get('quantile'), state.get('calibrated_through')
    if quantile is None or not state.get('count'):
        state['calibration'] = 'insufficient'
        state['calibration_detail'] = 'No held-out calibration quantile; label sets are unconstrained.'
        return state
    age = _month_number(now.strftime('%Y-%m')) - _month_number(through) if through else None
    if age is None:
        state['calibration'] = 'unknown'
        state['calibration_detail'] = 'Calibration cohort has no recorded end month.'
    elif age > STALE_CALIBRATION_MONTHS:
        state['calibration'] = 'stale'
        state['calibration_detail'] = f'Calibrated through {through}, {age} months old; older than the {STALE_CALIBRATION_MONTHS}-month limit.'
    else:
        state['calibration'] = 'current'
        state['calibration_detail'] = f'Calibrated through {through}, {age} months old.'
    return state


def coverage(candidate_id, scores=None):
    """Delayed empirical coverage and calibration drift from matured prospective origins."""
    latest = None
    for score in L.events('shadow_score', 100000) if scores is None else scores:
        if score['candidate_id'] == candidate_id and (latest is None or score['origins'] > latest['origins']):
            latest = score
    if latest is None:
        return {'available': False, 'reason': 'No matured prospective origin yet', 'origins': 0}
    realized, nominal = latest.get('realized_coverage'), latest.get('nominal_coverage')
    out = {'available': True, 'origins': latest['origins'], 'realized_coverage': realized,
           'nominal_coverage': nominal, 'brier_gain': latest.get('brier_gain'),
           'note': latest.get('coverage_note', '')}
    if realized is not None and nominal is not None and latest['origins'] >= 12:
        gap = realized - nominal
        out['coverage_gap'] = round(gap, 4)
        out['coverage_state'] = 'within tolerance' if abs(gap) <= 0.15 else (
            'under-covering' if gap < 0 else 'over-covering')
    else:
        out['coverage_state'] = 'too few matured origins to judge'
    return out


def retired():
    return {r['identity'] for r in L.events('retirement', 100000)}


def _group_by_candidate(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row['candidate_id'], []).append(row)
    return grouped


def transitions():
    return L.events('transition', 1000)


def holds():
    return L.events('hold', 1000)


def status():
    from api.ml import engine, autonomous
    from api.ml.deep_config import fingerprint
    native = engine.registry()
    # Only a model with a live promotion row can be retired or rolled back. The default champion
    # serves because nothing was promoted over it, so offering those actions would promise an
    # authority nobody has.
    promoted = {p['task']: p['model'] for p in native.get('promotions', []) if p.get('active')}
    records = []
    versions, incumbents = {}, {}
    try:
        from api.ml import factor_serving
        serving_pointers = factor_serving.pointers(fresh=True)
    except Exception:  # noqa: BLE001
        serving_pointers = {}
    factor_tasks = set(serving_pointers)
    for r in native['stages']:
        if r['model'] == 'autonomous_tft':
            continue
        is_promoted = promoted.get(r['task']) == r['model']
        version = versions.setdefault((r['task'], r['model']), native_version(r['task'], r['model']))
        records.append({'id': f"native:{r['task']}:{r['model']}:{version}", 'artifact_version': version,
                        'expected': {'incumbent': incumbents.setdefault(r['task'], incumbent(r['task']))['identity']},
                        'family': 'native', 'task': r['task'], 'name': r['model_name'], 'stage': r['stage'],
                        'evidence': r.get('gate'), 'policy': 'Existing native evidence gate and authorized approval',
                        'observed_origins': r['live_months'],
                        'actions': [] if r['task'] in factor_tasks else (['retire', 'rollback'] if is_promoted else ([] if r['stage'] == 'production' else ['promote'])),
                        'note': ('A discovered-factor champion serves this task; roll it back before changing the native roster.' if r['task'] in factor_tasks else
                                 None if is_promoted or r['stage'] != 'production'
                                 else 'Serves as the default reference model; there is no promotion to retire or roll back.')})
    path = autonomous.runtime_directory() / 'registry.sqlite'
    if path.exists():
        with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True) as c:
            for identity, manifest, stage in c.execute('SELECT id,manifest,stage FROM artifacts'):
                m = json.loads(manifest)
                records.append({'id': 'institutional:' + identity, 'family': 'institutional', 'task': 'multi-task',
                                'name': 'Autonomous TFT/GAT', 'stage': stage, 'artifact_digest': identity,
                                'policy': 'Institutional paired prospective gate and transactional champion swap',
                                'recipe': m.get('manifest', {}).get('recipe_digest'),
                                'actions': ['retire'] if stage == 'challenger' else []})
    gone = retired()
    forecasts = L.events('forecast', 100000)
    outcomes = L.events('outcome', 100000)
    scores = L.events('shadow_score', 100000)
    candidates = L.events('candidate', 100000)
    # Preloaded once and grouped here: the registry is polled by the UI, and rescanning the whole
    # ledger per candidate would make its cost quadratic in the number of enrolled factors.
    scored_by = _group_by_candidate(outcomes)
    issued_by = _group_by_candidate(forecasts)
    serving_by = {}
    for candidate in candidates:
        identity = candidate['identity']
        spec = candidate['specification']
        scored = scored_by.get(identity, [])
        issued = issued_by.get(identity, [])
        uncertainty = calibration_state(candidate.get('uncertainty'))
        blockers = []
        task = spec['task']
        if task not in serving_by:
            serving = incumbent(task)
            serving_by[task] = (serving, incumbent_log(task, serving['model']))
        serving, logged = serving_by[task]
        cohort = _cohort({r['origin']: r for r in scored}, {r['origin']: r for r in issued},
                         serving, logged)
        if not cohort.get('available'):
            blockers.append('No attested paired serving-incumbent cohort: ' + cohort.get('reason', 'unavailable'))
        elif not cohort.get('sufficient'):
            blockers.append(f"Only {cohort['origins']} paired matured origins; {MINIMUM_PAIRED_ORIGINS} required")
        elif cohort.get('brier_gain_vs_incumbent', 0) <= 0:
            blockers.append('Not better than the serving incumbent on the matched cohort')
        realized = coverage(identity, scores)
        if realized.get('coverage_state') == 'under-covering':
            blockers.append('Realized label-set coverage below nominal on matured origins')
        if uncertainty.get('calibration') in ('insufficient', 'stale', 'unknown'):
            blockers.append('Calibration ' + uncertainty['calibration'])
        if realized.get('coverage_state') == 'too few matured origins to judge':
            blockers.append('Too few matured origins to judge coverage')
        pointer = serving_pointers.get(task)
        serving_now = bool(pointer and pointer['candidate_id'] == identity)
        stage = 'retired' if identity in gone else 'production' if serving_now else 'eligible' if not blockers else candidate.get('stage', 'shadow')
        records.append({'id': 'factor:' + identity, 'family': 'factor', 'task': spec['task'],
                        'name': spec['factor'], 'stage': stage,
                        'expected': {'incumbent': serving.get('identity'),
                                     'version': (pointer or {}).get('version', 0), 'stage': stage},
                        'artifact_digest': candidate['model_digest'], 'horizon': candidate.get('horizon'),
                        'issued_forecasts': len(issued), 'observed_origins': len(scored),
                        'uncertainty': uncertainty, 'coverage': realized, 'incumbent_cohort': cohort,
                        'hypothesis': spec.get('hypothesis'),
                        'policy': 'Independent prospective review; requires comparison with the actual serving incumbent before promotion',
                        'promotion_eligible': not blockers and identity not in gone and not serving_now,
                        'promotion_blockers': blockers or ['None recorded'],
                        'serving': serving_now,
                        'actions': [] if identity in gone else ['rollback'] if serving_now else ['retire'] + (['promote'] if not blockers else [])})
    return {'records': records, 'transitions': transitions(), 'holds': holds(),
            'serving': {t: {'candidate_id': p['candidate_id'], 'version': p['version'], 'approved_by': p['approved_by'],
                            'approved_at': p['approved_at']} for t, p in serving_pointers.items()},
            'identity_contract': 'family:immutable artifact identity; native identities include task, model, training month and a digest of the gated record, engine code and deep configuration; factor identities include the frozen input-to-target horizon',
            'policy': 'One registry view; each serving owner retains its existing approval, statistical gate and rollback rules. A transition this module cannot attest is recorded as a hold, never forced.'}


class StaleTransition(ValueError):
    """The caller's view of the artifact or its serving incumbent is out of date."""


def transition(identity, action, user, roles=None, note='', expected=None):
    """Route one authorized transition to the adapter that owns serving for that family.

    Access control is enforced by the caller (`web.user` with the same roles as the native promote
    route); this function records who asked, and refuses anything it cannot attest. It never writes
    to an owner's store directly except through that owner's own API.

    `expected` binds the request to the state the caller saw ({'incumbent': identity, 'version': n,
    'stage': s}). When the serving model or artifact changed meanwhile the request is rejected with
    `StaleTransition` instead of acting on something the operator did not review.
    """
    if action not in ACTIONS:
        raise ValueError(f'Unsupported transition {action!r}; expected one of {", ".join(ACTIONS)}')
    if not user:
        raise PermissionError('A transition requires an identified user')
    family, _, rest = identity.partition(':')
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    record = {'identity': identity, 'action': action, 'by': user, 'at': stamp,
              'roles': sorted(roles or []), 'note': (note or '')[:500], 'expected': expected}

    if family == 'native':
        parts = identity.split(':', 3)
        if len(parts) != 4:
            raise ValueError('Native identity must be native:task:model:version')
        _, task, model, version = parts
        current = incumbent(task)
        if expected is not None:
            if expected.get('incumbent') and expected['incumbent'] != current['identity']:
                raise StaleTransition(f"Serving model for {task} is now {current['identity']}; reload before acting")
            if version not in ('v1',) and version != native_version(task, model):
                raise StaleTransition(f'{model} for {task} was retrained since this view was loaded; reload before acting')
        if current['identity'].startswith('factor:'):
            result = {'decision': 'hold', 'reason': 'A discovered-factor champion serves this task; roll it back first',
                      'incumbent': current['identity']}
        elif action == 'promote':
            result = _native_promote(task, model, user, note)
        else:
            result = _native_retire(task, user)
        record.update({'family': 'native', 'task': task, 'model': model, 'version': version, 'result': result})
    elif family == 'institutional':
        result = _institutional_transition(rest, action, record)
        record.update({'family': 'institutional', 'artifact': rest, 'result': result})
    elif family == 'factor':
        result = _factor_transition(rest, action, record, expected)
        record.update({'family': 'factor', 'candidate': rest, 'result': result})
    else:
        raise ValueError(f'Unknown artifact family {family!r}')

    if record['result'].get('decision') == 'hold':
        L.append('hold', identity + ':' + action + ':' + stamp, record)
    else:
        L.append('transition', identity + ':' + action + ':' + stamp, record)
    return record


def _native_promote(task, model, user, note):
    """Native promotion goes through the engine's own eligibility gate; it is not re-implemented here."""
    from api.ml import engine
    try:
        engine.promote(task, user, model, note)
        return {'decision': 'applied', 'adapter': 'api.ml.engine.promote'}
    except (ValueError, LookupError) as exc:
        return {'decision': 'hold', 'reason': str(exc), 'adapter': 'api.ml.engine.promote'}


def _native_retire(task, user):
    from api.ml import engine
    try:
        engine.demote(task)
        return {'decision': 'applied', 'adapter': 'api.ml.engine.demote'}
    except LookupError as exc:
        return {'decision': 'hold', 'reason': str(exc), 'adapter': 'api.ml.engine.demote'}


def _institutional_transition(artifact, action, record):
    from api.ml import autonomous
    from api.ml.institutional.registry import ModelRegistry
    path = autonomous.runtime_directory() / 'registry.sqlite'
    if not path.exists():
        return {'decision': 'hold', 'reason': 'No institutional registry present'}
    registry = ModelRegistry(path)
    with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True) as c:
        row = c.execute('SELECT stage FROM artifacts WHERE id=?', (artifact,)).fetchone()
    if row is None:
        return {'decision': 'hold', 'reason': 'Artifact not registered'}
    if action == 'retire':
        if row[0] == 'champion':
            return {'decision': 'hold',
                    'reason': 'A serving champion cannot be retired; the institutional gate must swap it first'}
        registry.retire(artifact)
        return {'decision': 'applied', 'adapter': 'institutional ModelRegistry.retire', 'prior_stage': row[0]}
    # Promotion and rollback are a compare-and-swap on the champion pointer, gated on paired
    # prospective evidence the institutional pipeline itself produces. Driving that from here would
    # bypass the gate, so the request is held and named.
    return {'decision': 'hold',
            'reason': 'Institutional promotion/rollback is owned by its paired prospective gate and transactional champion swap',
            'owner': 'api.ml.institutional.registry.ModelRegistry.decide'}


def _factor_transition(candidate, action, record, expected=None):
    from api.ml import factor_serving
    known = next((c for c in L.events('candidate', 100000) if c['identity'] == candidate), None)
    if known is None:
        return {'decision': 'hold', 'reason': 'Unknown candidate identity'}
    task = known['specification'].get('task')
    pointer = factor_serving.pointers(fresh=True).get(task)
    serving_now = bool(pointer and pointer['candidate_id'] == candidate)
    if expected is not None and expected.get('version') is not None and int(expected['version']) != (pointer or {}).get('version', 0):
        if not (pointer is None and int(expected['version']) == factor_serving.pointer(task).get('version', 0)):
            raise StaleTransition(f'The serving pointer for {task} changed since this view was loaded; reload before acting')
    if action == 'rollback':
        if not serving_now:
            return {'decision': 'hold',
                    'reason': 'This factor candidate has never served (or is not serving now), so there is nothing to roll back',
                    'policy': 'Rollback undoes a promotion of the serving factor champion'}
        try:
            return factor_serving.rollback(task, record['by'], pointer['version'] if expected is None else int(expected.get('version', pointer['version'])), record['note'])
        except factor_serving.StaleTransition as exc:
            raise StaleTransition(str(exc)) from None
    if action == 'retire':
        if candidate in retired():
            return {'decision': 'hold', 'reason': 'Already retired'}
        if serving_now:
            return {'decision': 'hold', 'reason': 'A serving factor champion cannot be retired; roll it back first'}
        L.append('retirement', candidate, {'by': record['by'], 'at': record['at'], 'note': record['note'],
                                           'effect': 'Stops issuing new forecasts; outstanding forecasts keep being scored as they mature'})
        return {'decision': 'applied', 'adapter': 'research ledger retirement event'}
    if serving_now:
        return {'decision': 'hold', 'reason': 'Already the serving champion'}
    cohort = incumbent_cohort(candidate)
    blockers = []
    if not cohort.get('available'):
        blockers.append(cohort.get('reason', 'No attested paired serving-incumbent cohort'))
    elif not cohort.get('sufficient'):
        blockers.append(f"Only {cohort['origins']} paired matured origins; {MINIMUM_PAIRED_ORIGINS} required")
    elif cohort.get('brier_gain_vs_incumbent', 0) <= 0:
        blockers.append('Not better than the serving incumbent on the matched cohort')
    state = calibration_state(known.get('uncertainty'))
    if state.get('calibration') in ('insufficient', 'stale', 'unknown'):
        blockers.append('Calibration ' + state['calibration'])
    if blockers:
        return {'decision': 'hold', 'reason': '; '.join(blockers), 'incumbent_cohort': cohort,
                'policy': 'Evidence absent; the gate holds rather than being bypassed'}
    # Statistical evidence exists: the serving adapter re-checks every gate (bundle integrity, coverage,
    # data contracts, operational health) and swaps the pointer only if the caller's view is current.
    try:
        return factor_serving.promote(candidate, record['by'], (expected or {}).get('incumbent'),
                                      int((expected or {}).get('version', (pointer or {}).get('version', 0) if pointer else factor_serving.pointer(task).get('version', 0))),
                                      record['note'])
    except factor_serving.StaleTransition as exc:
        raise StaleTransition(str(exc)) from None
    except (LookupError, ValueError) as exc:
        return {'decision': 'hold', 'reason': 'Serving adapter refused: ' + str(exc)}
