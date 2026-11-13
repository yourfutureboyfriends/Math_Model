"""Serving adapter for discovered factors, with a compare-and-swap champion pointer and verified rollback.

A discovered factor serves a task only after `promote` re-checks every gate at the moment of the swap:
the frozen bundle verifies (model digest, preprocessing, target schema, recipe code), the candidate has
an adequate paired prospective cohort against the *actual* serving incumbent whose forecasts were logged
on time, calibration is current, coverage is not deteriorating, its inputs pass their data contracts, and
the caller's view of the incumbent and pointer version is still current. Nothing here bypasses the role
check in the API.

Serving goes through the real application path: `engine` results pass through `overlay`, which replaces the
served signal with the factor bundle's probability when the pointer names a verified bundle, and otherwise
leaves the native signal in place and records why (missing input, stale input, integrity failure, inference
error). Every inference and fallback is logged once per task and month.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from api.ml import research_ledger as L


class StaleTransition(ValueError):
    """The caller acted on a view of the registry that is no longer current."""


@contextmanager
def connect():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(L.ROOT / 'serving.sqlite', timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('''CREATE TABLE IF NOT EXISTS pointer (task TEXT PRIMARY KEY, candidate_id TEXT, version INTEGER NOT NULL,
                 model_digest TEXT, approved_by TEXT, approved_at TEXT, reason TEXT, previous_candidate TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, task TEXT, action TEXT, candidate_id TEXT,
                 previous TEXT, version INTEGER, by TEXT, at TEXT, reason TEXT, evidence TEXT)''')
    c.execute("CREATE TRIGGER IF NOT EXISTS serving_history_append_only BEFORE UPDATE ON history BEGIN SELECT RAISE(ABORT,'Serving history is append-only'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS serving_history_no_delete BEFORE DELETE ON history BEGIN SELECT RAISE(ABORT,'Serving history is append-only'); END")
    # One row per task, month, serving identity and outcome ('' = served), so a fallback after a success
    # in the same month is still visible.
    c.execute('''CREATE TABLE IF NOT EXISTS inferences (task TEXT, month TEXT, served_by TEXT, probability REAL,
                 fallback TEXT NOT NULL DEFAULT '', latency_ms REAL, at TEXT, PRIMARY KEY(task, month, served_by, fallback))''')
    try:
        yield c
    finally:
        c.close()


_cache = {'at': 0.0, 'pointers': {}}
_cache_lock = threading.Lock()


def pointers(fresh=False):
    with _cache_lock:
        if fresh or time.monotonic() - _cache['at'] > 5:
            try:
                with connect() as c:
                    _cache['pointers'] = {r['task']: dict(r) for r in c.execute('SELECT * FROM pointer WHERE candidate_id IS NOT NULL')}
            except sqlite3.Error:
                _cache['pointers'] = {}
            _cache['at'] = time.monotonic()
        return dict(_cache['pointers'])


def pointer(task):
    with connect() as c:
        r = c.execute('SELECT * FROM pointer WHERE task=?', (task,)).fetchone()
    return dict(r) if r else {'task': task, 'candidate_id': None, 'version': 0}


def history(limit=100):
    with connect() as c:
        return [{**dict(r), 'evidence': json.loads(r['evidence']) if r['evidence'] else None}
                for r in c.execute('SELECT * FROM history ORDER BY id DESC LIMIT ?', (limit,))]


def inference_log(limit=50):
    with connect() as c:
        return [dict(r) for r in c.execute('SELECT * FROM inferences ORDER BY at DESC LIMIT ?', (limit,))]


def _code_hash(name):
    import hashlib
    from pathlib import Path
    return hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()


def bundle(candidate_id, tasks=None):
    """Load and verify a frozen candidate bundle. Raises with the reason it cannot serve."""
    from api.ml.tasks import TASKS
    tasks = tasks or TASKS
    record = next((c for c in L.events('candidate', 100000) if c['identity'] == candidate_id), None)
    if record is None:
        raise LookupError('Unknown candidate identity')
    if L.digest(record['models']) != record['model_digest']:
        raise ValueError('Frozen model integrity failure: model digest does not match the stored weights and preprocessing')
    spec = record['specification']
    task = tasks.get(spec['task'])
    if task is None:
        raise ValueError('Target task no longer exists')
    if list(task.features) != list(spec['features']) or task.known_after != spec['known_after']:
        raise ValueError('Task inputs or label maturity changed since the bundle was frozen')
    if spec.get('target_schema') and spec['target_schema'] != _code_hash('tasks.py'):
        raise ValueError('Target definitions changed since the bundle was frozen')
    if spec.get('recipe_version') and spec['recipe_version'] != _code_hash('factor_discovery.py'):
        raise ValueError('Factor recipe code changed since the bundle was frozen')
    return {'candidate_id': candidate_id, 'record': record, 'spec': spec, 'task': task,
            'horizon': int(record.get('horizon') or spec.get('horizon') or 1)}


def infer(b, base, recipes, now=None):
    """Predict through the frozen bundle with the identical preprocessing the shadow forecasts used."""
    from api.ml.factor_shadow import as_of, probability, shift, number, vector
    now = now or datetime.now(timezone.utc)
    month = now.strftime('%Y-%m')
    spec = b['spec']
    candidate = (recipes.get(spec['factor']) or {}).get('values')
    if not candidate:
        raise LookupError('Factor input is unavailable')
    reference = as_of(spec['features'], base, candidate, month)
    if reference is None:
        raise LookupError('No month has a complete input vector')
    origin = shift(reference, b['horizon'])
    if number(origin) <= number(month):
        raise LookupError(f'Inputs are stale: the frozen {b["horizon"]}-month horizon now targets {origin}, which has begun')
    x = vector(spec['features'], base, candidate, reference)
    if x is None:
        raise LookupError('Non-finite input values')
    p, z = probability(b['record']['models'][1], x)
    if z > 8:
        raise LookupError('Input outside the training range (absolute z > 8)')
    return {'probability': round(p, 4), 'origin': origin, 'as_of': reference, 'horizon': b['horizon'], 'max_abs_z': round(z, 3)}


_inputs = {'month': None, 'base': None, 'recipes': None}
_inputs_lock = threading.Lock()


def _serving_inputs(month):
    with _inputs_lock:
        if _inputs['month'] != month:
            from api.ml.factor_discovery import generate, load_series
            from api.ml.factor_research_agent import compile_recipe
            base, series = load_series()
            recipes = generate(series)
            for batch in L.events('agent_recipes', 10000):
                for s in batch['recipes']:
                    try:
                        recipes['agent/' + L.digest(s)[:24]] = compile_recipe(s, series)
                    except ValueError:
                        continue
            _inputs.update(month=month, base=base, recipes=recipes)
        return _inputs['base'], _inputs['recipes']


def _log(task, month, served_by, probability, fallback, latency):
    try:
        with connect() as c:
            c.execute('INSERT OR IGNORE INTO inferences VALUES(?,?,?,?,?,?,?)',
                      (task, month, served_by, probability, fallback or '', latency,
                       datetime.now(timezone.utc).isoformat(timespec='seconds')))
    except sqlite3.Error:
        pass


def serve(task, now=None, inputs=None):
    """The factor champion's probability for `task`, or a fallback with the reason. Never raises."""
    now = now or datetime.now(timezone.utc)
    month = now.strftime('%Y-%m')
    p = pointers().get(task)
    if not p:
        return None
    started = time.monotonic()
    try:
        b = bundle(p['candidate_id'])
        if b['record']['model_digest'] != p['model_digest']:
            raise ValueError('Serving pointer names a different artifact digest than the bundle')
        base, recipes = inputs or _serving_inputs(month)
        out = infer(b, base, recipes, now)
        latency = (time.monotonic() - started) * 1000
        _log(task, month, 'factor:' + p['candidate_id'], out['probability'], None, latency)
        return {'served': True, 'identity': 'factor:' + p['candidate_id'], 'model_digest': p['model_digest'],
                'pointer_version': p['version'], 'latency_ms': round(latency, 1), **out}
    except Exception as exc:  # noqa: BLE001 — serving must fall back, never fail the page
        reason = f'{type(exc).__name__}: {exc}'[:300]
        _log(task, month, 'factor:' + p['candidate_id'], None, reason, (time.monotonic() - started) * 1000)
        return {'served': False, 'identity': 'factor:' + p['candidate_id'], 'fallback': reason,
                'pointer_version': p['version']}


def overlay(data):
    """Applied to every engine result on its way out. Without a factor pointer this is a no-op."""
    if not data or not data.get('available'):
        return data
    task = data.get('task')
    if task not in pointers():
        return data
    result = serve(task)
    if result is None:
        return data
    if not result['served']:
        return {**data, 'serving': {'factor_champion': result['identity'], 'fallback': result['fallback'],
                                    'served_by': (data.get('signal') or {}).get('model'),
                                    'note': 'The factor champion could not serve; the previous serving model answered instead.'}}
    native = data.get('signal') or {}
    return {**data, 'native_signal': native,
            'signal': {**native, 'probability': result['probability'], 'model': result['identity'],
                       'skill_vs_base_rate': None, 'useful': False, 'origin': result['origin'], 'as_of': result['as_of'],
                       'horizon': result['horizon']},
            'serving': {'served_by': result['identity'], 'model_digest': result['model_digest'],
                        'pointer_version': result['pointer_version'], 'latency_ms': result['latency_ms'],
                        'note': 'Discovered-factor champion. Historical skill is not restated; see its prospective cohort in the registry.'}}


def gate(candidate_id):
    """Every reason this candidate cannot be promoted right now (empty list = may promote)."""
    from api.ml import lifecycle
    blockers = []
    if candidate_id in lifecycle.retired():
        return ['Candidate is retired']
    try:
        b = bundle(candidate_id)
    except (LookupError, ValueError) as exc:
        return ['Bundle does not verify: ' + str(exc)]
    cohort = lifecycle.incumbent_cohort(candidate_id)
    if not cohort.get('available'):
        blockers.append('No paired cohort with the serving incumbent: ' + cohort.get('reason', 'unavailable'))
    elif not cohort.get('sufficient'):
        blockers.append(f"Only {cohort['origins']} paired matured origins; {lifecycle.MINIMUM_PAIRED_ORIGINS} required")
    elif cohort.get('brier_gain_vs_incumbent', 0) <= 0:
        blockers.append('Not better than the serving incumbent on the matched cohort')
    state = lifecycle.calibration_state(b['record'].get('uncertainty'))
    if state.get('calibration') != 'current':
        blockers.append('Calibration ' + state.get('calibration', 'unknown'))
    cov = lifecycle.coverage(candidate_id)
    if cov.get('coverage_state') == 'under-covering':
        blockers.append('Realized label-set coverage below nominal')
    if cov.get('coverage_state') == 'too few matured origins to judge':
        blockers.append('Too few matured origins to judge coverage')
    recent = [r for r in L.events('abstention', 2000) if r.get('candidate_id') == candidate_id][:3]
    if len(recent) >= 3:
        blockers.append('Operational health: three or more recent abstentions')
    # Inputs must pass their data contracts.
    sources = set(b['spec'].get('sources') or []) | set(b['spec']['features'])
    run = (L.events('data_contract', 1) or [{}])[0]
    judged = {k: v for k, v in (run.get('series') or {}).items() if isinstance(v, dict)}
    failing = sorted(k for k in sources if k in judged and not judged[k]['quality']['passed'])
    if failing:
        blockers.append('Input data contracts failing: ' + ', '.join(failing))
    return blockers


def promote(candidate_id, user, expected_incumbent, expected_version, note=''):
    """Compare-and-swap the champion pointer. The caller must name the incumbent and pointer version it saw."""
    from api.ml import lifecycle
    if not user:
        raise PermissionError('Promotion requires an identified user')
    b = bundle(candidate_id)
    task = b['task'].name
    blockers = gate(candidate_id)
    current = lifecycle.incumbent(task)
    current_id = current.get('identity')
    if blockers:
        return {'decision': 'hold', 'reason': '; '.join(blockers), 'incumbent': current_id}
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM pointer WHERE task=?', (task,)).fetchone()
        version = row['version'] if row else 0
        if version != expected_version or (expected_incumbent and expected_incumbent != current_id):
            c.execute('ROLLBACK')
            raise StaleTransition(f'The serving model for {task} changed since this view was loaded '
                                  f'(now {current_id}, version {version}); reload and review again')
        previous = row['candidate_id'] if row else None
        c.execute('INSERT OR REPLACE INTO pointer VALUES(?,?,?,?,?,?,?,?)',
                  (task, candidate_id, version + 1, b['record']['model_digest'], user, stamp, note[:500], previous))
        c.execute('INSERT INTO history(task,action,candidate_id,previous,version,by,at,reason,evidence) VALUES(?,?,?,?,?,?,?,?,?)',
                  (task, 'promote', candidate_id, previous or current_id, version + 1, user, stamp, note[:500],
                   json.dumps({'incumbent': current, 'cohort': lifecycle.incumbent_cohort(candidate_id)}, default=str)))
        c.execute('COMMIT')
    pointers(fresh=True)
    return {'decision': 'applied', 'adapter': 'api.ml.factor_serving.promote', 'task': task, 'version': version + 1,
            'replaced': previous or current_id}


def rollback(task, user, expected_version, note=''):
    """Return a task to its previous verified factor artifact, or to the native incumbent when there is none
    (or when the previous artifact no longer verifies)."""
    if not user:
        raise PermissionError('Rollback requires an identified user')
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM pointer WHERE task=?', (task,)).fetchone()
        if row is None or row['candidate_id'] is None:
            c.execute('ROLLBACK')
            return {'decision': 'hold', 'reason': 'No factor champion serves this task; nothing to roll back'}
        if row['version'] != expected_version:
            c.execute('ROLLBACK')
            raise StaleTransition(f'Serving pointer for {task} is at version {row["version"]}, not {expected_version}; reload')
        target, why = row['previous_candidate'], None
        if target:
            try:
                b = bundle(target)
                digest = b['record']['model_digest']
            except (LookupError, ValueError) as exc:
                target, why = None, f'previous artifact failed verification ({exc}); reverted to the native incumbent'
        if target:
            c.execute('UPDATE pointer SET candidate_id=?,version=?,model_digest=?,approved_by=?,approved_at=?,reason=?,previous_candidate=NULL WHERE task=?',
                      (target, row['version'] + 1, digest, user, stamp, 'rollback: ' + note[:480], task))
        else:
            c.execute('UPDATE pointer SET candidate_id=NULL,version=?,model_digest=NULL,approved_by=?,approved_at=?,reason=?,previous_candidate=NULL WHERE task=?',
                      (row['version'] + 1, user, stamp, 'rollback to native incumbent: ' + note[:460], task))
        c.execute('INSERT INTO history(task,action,candidate_id,previous,version,by,at,reason,evidence) VALUES(?,?,?,?,?,?,?,?,?)',
                  (task, 'rollback', target, row['candidate_id'], row['version'] + 1, user, stamp, why or note[:500], None))
        c.execute('COMMIT')
    pointers(fresh=True)
    return {'decision': 'applied', 'adapter': 'api.ml.factor_serving.rollback', 'task': task,
            'now_serving': ('factor:' + target) if target else 'native incumbent', 'note': why}


def status():
    from api.ml.tasks import TASKS
    current = {t: pointer(t) for t in TASKS}
    return {'pointers': current, 'history': history(50), 'inferences': inference_log(50),
            'policy': 'A discovered factor serves only through a compare-and-swap promotion that re-checks every gate; rollback restores a verified previous artifact or the native incumbent.'}
