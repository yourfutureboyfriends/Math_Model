"""Evidence-driven retraining triggers for shadow factor candidates, on the durable job queue.

A daily `retrain_check` job measures each active candidate and decides, with recorded measurements:

* new labels — at least N labels matured after the candidate's training cutoff;
* sustained input drift — mean of the last W months of each input, in training standard deviations; a streak grows
  while above the high threshold, resets below the low threshold (hysteresis) and fires after K checks;
* sustained deterioration — rolling prospective Brier gain below a floor, or label-set coverage dropping below
  nominal by more than a tolerance, over at least a minimum number of matured outcomes, for K checks.

Data-quality problems (an input failing or missing its current contract, or stale inputs) are recorded as incidents
for investigation and suppress retraining: a model is never retrained on broken data. Each candidate has a cooldown,
the daily number of retrain jobs is capped, and an operator can pause and resume. Trigger and job identities are
deterministic, so a restart or a repeated check cannot queue the same retrain twice.

A retrain creates a new candidate generation in shadow. Production never changes here: a new generation still has to
pass screening-bound evidence, the prospective cohort and the promotion gate.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import numpy as np

from api.ml import research_ledger as L


@contextmanager
def connect():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    c = connect_db(L.ROOT / 'retraining.sqlite', timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('''CREATE TABLE IF NOT EXISTS state (candidate TEXT PRIMARY KEY, drift_streak INTEGER NOT NULL DEFAULT 0,
                 perf_streak INTEGER NOT NULL DEFAULT 0, last_retrain_at TEXT, last_check_at TEXT, last TEXT)''')
    c.execute('CREATE TABLE IF NOT EXISTS control (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    # Evidence windows (added in round 3; idempotent migration of the round-2 table).
    cols = {r[1] for r in c.execute('PRAGMA table_info(state)')}
    for col in ('input_window', 'input_digest', 'outcome_window', 'outcome_digest'):
        if col not in cols:
            c.execute(f'ALTER TABLE state ADD COLUMN {col} TEXT')
    c.execute('''CREATE TABLE IF NOT EXISTS observations (candidate TEXT, kind TEXT, window TEXT, digest TEXT, seen_at TEXT,
                 relation TEXT, PRIMARY KEY(candidate, kind, window, digest))''')
    try:
        yield c
    finally:
        c.close()


def config():
    from api.ml.forecast_contract import policy
    p = policy()
    return {**p['retraining'], 'policy_version': p['version']}


def paused():
    with connect() as c:
        r = c.execute("SELECT value FROM control WHERE key='paused'").fetchone()
    return json.loads(r['value']) if r else None


def set_paused(flag, by, reason=''):
    with connect() as c:
        if flag:
            c.execute("INSERT OR REPLACE INTO control VALUES('paused',?)", (json.dumps({'by': by, 'reason': reason[:200],
                      'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}),))
        else:
            c.execute("DELETE FROM control WHERE key='paused'")
    L.append('retrain_control', f"{'pause' if flag else 'resume'}:{by}:{datetime.now(timezone.utc).isoformat()}",
             {'paused': bool(flag), 'by': by, 'reason': reason[:200]})
    return status()


def _number(m):
    return int(m[:4]) * 12 + int(m[5:7])


def monitored_inputs(candidate, base, recipes):
    """Every input the frozen model reads, by name, with its training mean and scale from the frozen preprocessing.
    A model whose stored preprocessing does not match its declared inputs is an incident, not something to guess."""
    spec = candidate['specification']
    model = candidate['models'][-1]
    names = list(spec['features']) + [spec['factor']]
    if len(model['mean']) != len(names) or len(model['scale']) != len(names):
        return None, f"Frozen preprocessing has {len(model['mean'])} inputs but the candidate declares {len(names)}"
    series = {k: (base.get(k) or {}) for k in spec['features']}
    series[spec['factor']] = ((recipes or {}).get(spec['factor']) or {}).get('values') or {}
    return {n: {'values': series[n], 'mean': model['mean'][i], 'scale': model['scale'][i]} for i, n in enumerate(names)}, None


def measure(candidate, base, labels, outcomes, contracts, now, cfg, recipes=None):
    """Pure measurements for one candidate (no side effects). Evidence windows identify *which* observations the
    measurement used, so repeated checks of unchanged data can be recognised."""
    spec = candidate['specification']
    trained_through = candidate.get('trained_through') or candidate.get('enrolled_month')
    month = now.strftime('%Y-%m')
    inputs, mismatch = monitored_inputs(candidate, base, recipes)
    incidents = [mismatch] if mismatch else []
    # Data quality first, for task inputs and the factor's underlying sources: broken data is an incident, not drift.
    for key in sorted(set(spec['features']) | set(spec.get('sources') or [])):
        q = (contracts.get(key) or {}).get('quality')
        if q is None:
            incidents.append(f'{key}: no current data contract')
        elif not q.get('passed'):
            incidents.append(f"{key}: {'; '.join(q.get('failures', []))}")
    z, windows = {}, {}
    for name, d in (inputs or {}).items():
        vals = d['values']
        if not vals or _number(month) - _number(max(vals)) > 4:
            incidents.append(f'{name}: stale or missing inputs')
            continue
        recent = sorted(vals)[-cfg['drift_window_months']:]
        windows[name] = (recent[-1], [vals[m] for m in recent])
        if len(recent) >= cfg['minimum_samples'] and d['scale']:
            z[name] = abs((float(np.mean([vals[m] for m in recent])) - d['mean']) / d['scale'])
    input_window = min((w[0] for w in windows.values()), default=None)
    input_digest = L.digest({k: v[1] for k, v in sorted(windows.items())}) if windows else None
    matured = [m for m, y in labels.items() if y in (0, 1) and trained_through and m > trained_through
               and _number(m) + spec.get('known_after', 0) < _number(month)]
    recent_out = sorted(outcomes, key=lambda r: r['origin'])[-cfg['performance_window']:]
    perf = None
    if len(recent_out) >= cfg['minimum_samples']:
        gain = float(np.mean([r['baseline_loss'] - r['challenger_loss'] for r in recent_out]))
        cover = float(np.mean([bool(r.get('label_set_covered')) for r in recent_out]))
        nominal = 1 - ((candidate.get('uncertainty') or {}).get('alpha') or .1)
        perf = {'n': len(recent_out), 'brier_gain': gain, 'coverage': cover, 'nominal': nominal,
                'deteriorated': gain < cfg['performance_brier_gain_floor'] or nominal - cover > cfg['coverage_drop']}
    return {'incidents': incidents, 'new_labels': len(matured), 'drift_z': z, 'max_drift_z': max(z.values()) if z else None,
            'performance': perf, 'trained_through': trained_through,
            'input_window': input_window, 'input_digest': input_digest,
            'outcome_window': recent_out[-1]['origin'] if recent_out else None,
            'outcome_digest': L.digest([[r['origin'], r['target']] for r in recent_out]) if recent_out else None}


def _advance(c, cand, kind, window, digest, last_window, last_digest, now):
    """How a new evidence window relates to the last one: 'new' (advance a streak), 'same' (repeated polling),
    'revision' (same window, changed values — recorded, not a new period), 'out_of_order' (older window)."""
    if window is None:
        return 'none'
    if last_window is None or window > last_window:
        relation = 'new'
    elif window == last_window:
        relation = 'same' if digest == last_digest else 'revision'
    else:
        relation = 'out_of_order'
    if relation != 'same':
        c.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)', (cand, kind, window, digest, now.isoformat(timespec='seconds'), relation))
    return relation


def _attempt(candidate_id, generation):
    """Bounded retry identity: failed/cancelled/interrupted attempts free the next try, up to three."""
    from api.ml import jobs
    with jobs.connect() as c:
        rows = c.execute("SELECT state FROM jobs WHERE kind='factor_retrain' AND idempotency_key LIKE ?",
                         (f'retrain:{candidate_id}:{generation}:try%',)).fetchall()
    failed = sum(1 for r in rows if r['state'] in ('failed', 'cancelled', 'interrupted'))
    live = any(r['state'] in ('queued', 'running', 'completed') for r in rows)
    return failed, live


def check(base=None, labels_by_task=None, now=None, submit=True, recipes=None):
    """Evaluate every active shadow candidate; queue retrain jobs where distinct evidence warrants it."""
    from api.ml import jobs, lifecycle
    from api.ml.tasks import TASKS
    now = now or datetime.now(timezone.utc)
    cfg = config()
    if base is None:
        from api.ml.factor_discovery import generate, load_series
        base, series = load_series()
        recipes = generate(series)
    contract_run = (L.events('data_contract', 1) or [{}])[0]
    contracts = {k: v for k, v in (contract_run.get('series') or {}).items() if isinstance(v, dict)}
    gone = lifecycle.retired()
    candidates = [c for c in L.events('candidate', 100000) if c['identity'] not in gone]
    newest = {}
    for c in candidates:
        key = c['specification'].get('screening_id') or c['identity']
        if key not in newest or int(c['specification'].get('generation', 0)) > int(newest[key]['specification'].get('generation', 0)):
            newest[key] = c
    outcomes = {}
    for r in L.events('outcome', 100000):  # public outcomes only: restricted campaign outcomes are vaulted
        outcomes.setdefault(r['candidate_id'], []).append(r)
    pause = paused()
    today = now.strftime('%Y-%m-%d')
    queued_today = len([j for j in jobs.list_jobs(200, kind='factor_retrain') if (j['created_at'] or '').startswith(today)])
    results = []
    for cand in newest.values():
        task = TASKS.get(cand['specification']['task'])
        if task is None:
            continue
        labels = (labels_by_task or {}).get(task.name)
        if labels is None:
            from api.ml.research_inputs import targets
            labels = targets(task)
        m = measure(cand, base, labels, outcomes.get(cand['identity'], []), contracts, now, cfg, recipes)
        generation = int(cand['specification'].get('generation', 0)) + 1
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM state WHERE candidate=?', (cand['identity'],)).fetchone()
            row = dict(row) if row else {}
            drift_streak, perf_streak = row.get('drift_streak', 0), row.get('perf_streak', 0)
            last_retrain = row.get('last_retrain_at')
            relation_in = _advance(c, cand['identity'], 'inputs', m['input_window'], m['input_digest'],
                                   row.get('input_window'), row.get('input_digest'), now)
            relation_out = _advance(c, cand['identity'], 'outcomes', m['outcome_window'], m['outcome_digest'],
                                    row.get('outcome_window'), row.get('outcome_digest'), now)
            reasons = []
            if m['incidents']:
                # Suspend: streaks do not carry across a data incident, and no retrain is queued on bad data.
                drift_streak = perf_streak = 0
                decision = 'investigate'
            else:
                z = m['max_drift_z']
                if relation_in == 'new':
                    if z is not None and z >= cfg['drift_z_high']:
                        drift_streak += 1
                    elif z is None or z < cfg['drift_z_low']:
                        drift_streak = 0
                if relation_out == 'new':
                    perf = m['performance']
                    perf_streak = perf_streak + 1 if perf and perf['deteriorated'] else 0
                if m['new_labels'] >= cfg['new_matured_labels']:
                    reasons.append(f"{m['new_labels']} labels matured since training (threshold {cfg['new_matured_labels']})")
                if drift_streak >= cfg['sustained_checks']:
                    reasons.append(f"input drift |z| {m['max_drift_z']:.2f} sustained over {drift_streak} distinct monthly windows")
                if perf_streak >= cfg['sustained_checks']:
                    reasons.append(f'prospective deterioration sustained over {perf_streak} distinct outcome windows')
                cooling = last_retrain and datetime.fromisoformat(last_retrain) > now - timedelta(days=cfg['cooldown_days'])
                failed, live = _attempt(cand['identity'], generation)
                if not reasons:
                    decision = 'no_trigger'
                elif pause:
                    decision = 'paused'
                elif live:
                    decision = 'already_queued'
                elif cooling:
                    decision = 'cooldown'
                elif failed >= 3:
                    decision = 'retry_limit'
                elif queued_today >= cfg['max_retrains_per_day']:
                    decision = 'budget_exhausted'
                else:
                    decision = 'retrain'
            job = None
            if decision == 'retrain' and submit:
                failed, _ = _attempt(cand['identity'], generation)
                out = jobs.submit('factor_retrain', 'retraining-policy', {'candidate_id': cand['identity']},
                                  idempotency_key=f"retrain:{cand['identity']}:{generation}:try{failed + 1}", source='schedule')
                job = out['job']['id']
                if out['created']:
                    queued_today += 1
                    last_retrain = now.isoformat(timespec='seconds')
                drift_streak = perf_streak = 0
            snapshot = {**m, 'drift_streak': drift_streak, 'perf_streak': perf_streak, 'decision': decision, 'reasons': reasons,
                        'job': job, 'generation_next': generation, 'input_relation': relation_in, 'outcome_relation': relation_out}
            c.execute('INSERT OR REPLACE INTO state(candidate,drift_streak,perf_streak,last_retrain_at,last_check_at,last,'
                      'input_window,input_digest,outcome_window,outcome_digest) VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (cand['identity'], drift_streak, perf_streak, last_retrain, now.isoformat(timespec='seconds'),
                       json.dumps(snapshot, default=str),
                       m['input_window'] if relation_in in ('new', 'revision') else row.get('input_window', m['input_window']),
                       m['input_digest'] if relation_in in ('new', 'revision') else row.get('input_digest', m['input_digest']),
                       m['outcome_window'] if relation_out in ('new', 'revision') else row.get('outcome_window', m['outcome_window']),
                       m['outcome_digest'] if relation_out in ('new', 'revision') else row.get('outcome_digest', m['outcome_digest'])))
            c.execute('COMMIT')
        if decision in ('retrain', 'investigate'):
            L.append('retrain_trigger', f"{cand['identity']}:{decision}:{m['input_window']}:{m['input_digest'] or ''}"[:300],
                     {'candidate_id': cand['identity'], 'decision': decision, 'reasons': reasons or m['incidents'],
                      'measurements': m, 'job': job, 'policy_version': cfg['policy_version'], 'generation': generation})
        results.append({'candidate_id': cand['identity'], **snapshot})
    return {'checked': len(results), 'results': results, 'paused': pause, 'policy_version': cfg['policy_version']}


def status():
    with connect() as c:
        rows = [{**dict(r), 'last': json.loads(r['last']) if r['last'] else None} for r in c.execute('SELECT * FROM state')]
    return {'paused': paused(), 'config': config(), 'candidates': rows, 'triggers': L.events('retrain_trigger', 50),
            'controls': L.events('retrain_control', 20),
            'policy': 'Retraining creates a new shadow generation; it never changes production and never runs on inputs that fail their data contract.'}


def retrain(candidate_id, progress=None, now=None):
    """Fit a new generation of a candidate on currently available development labels (frozen in shadow)."""
    from api.ml import factor_shadow, research_inputs
    from api.ml.factor_discovery import generate, load_series
    from api.ml.factor_research_agent import compile_recipe
    from api.ml.tasks import TASKS
    now = now or datetime.now(timezone.utc)
    from api.ml import lifecycle
    cand = next((c for c in L.events('candidate', 100000) if c['identity'] == candidate_id), None)
    if cand is None:
        raise LookupError('Unknown candidate')
    spec = cand['specification']
    task = TASKS[spec['task']]
    generation = int(spec.get('generation', 0)) + 1
    # Recheck everything at execution time: the trigger may be stale by the time the job runs.
    existing = next((c for c in L.events('candidate', 100000) if c['specification'].get('screening_id') == spec.get('screening_id')
                     and int(c['specification'].get('generation', 0)) == generation), None)
    if existing:
        return {'created': False, 'candidate_id': existing['identity'], 'generation': generation, 'reason': 'Generation already exists'}
    if candidate_id in lifecycle.retired():
        return {'created': False, 'reason': 'Candidate was retired after the trigger'}
    if paused():
        return {'created': False, 'reason': 'Retraining was paused after the trigger'}
    with connect() as c:
        st = c.execute('SELECT last FROM state WHERE candidate=?', (candidate_id,)).fetchone()
    last = json.loads(st['last']) if st and st['last'] else {}
    if last.get('decision') != 'retrain' or int(last.get('generation_next', -1)) != generation:
        return {'created': False, 'reason': 'Trigger no longer valid: the latest check did not call for this generation'}
    run = (L.events('data_contract', 1) or [{}])[0]
    bad = [k for k in set(spec['features']) | set(spec.get('sources') or [])
           if not (((run.get('series') or {}).get(k) or {}).get('quality') or {}).get('passed')]
    if bad:
        return {'created': False, 'reason': 'Inputs fail their current data contract: ' + ', '.join(sorted(bad))}
    if progress:
        progress('loading inputs', .1, 'Reading archived inputs')
    base, series = load_series()
    recipes = generate(series)
    for batch in L.events('agent_recipes', 10000):
        for s in batch['recipes']:
            try:
                recipes['agent/' + L.digest(s)[:24]] = compile_recipe(s, series)
            except ValueError:
                continue
    values = (recipes.get(spec['factor']) or {}).get('values')
    if not values:
        raise LookupError('Factor recipe can no longer be computed from available inputs')
    if progress:
        progress('fitting', .5, 'Fitting the new frozen generation')
    base_spec = {k: v for k, v in spec.items() if k not in ('generation', 'retrain_of', 'retrain_reason', 'horizon')}
    trigger = next((t for t in L.events('retrain_trigger', 1000) if t.get('candidate_id') == candidate_id and t.get('decision') == 'retrain'), None)
    identity = factor_shadow.enroll(spec['screening_id'], base_spec, task, base, values, research_inputs.targets(task),
                                    now.strftime('%Y-%m'), L.snapshot(series), generation=generation, retrain_of=candidate_id,
                                    reason=(trigger or {}).get('reasons'))
    if identity is None:
        return {'created': False, 'reason': 'Enrollment conditions not met (insufficient rows or classes) or this generation already exists'}
    return {'created': True, 'candidate_id': identity, 'generation': generation, 'retrain_of': candidate_id,
            'production_changed': False}


def job_check(config_, progress, job):
    progress('checking', .2, 'Measuring labels, drift, performance and data quality')
    out = check()
    return {'checked': out['checked'], 'decisions': [{'candidate_id': r['candidate_id'], 'decision': r['decision']} for r in out['results']]}


def job_retrain(config_, progress, job):
    return retrain(config_['candidate_id'], progress)
