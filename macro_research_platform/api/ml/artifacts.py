"""Experiment artifacts: storage reporting, integrity verification, reference-safe retention and replay.

Snapshots under ``<research root>/snapshots`` are content addressed (file name = SHA-256 of the body).
A snapshot is *referenced* when any ledger event names its digest (inputs, targets, evaluation batches,
frozen forecast inputs, source versions). Retention only ever deletes unreferenced snapshots older than a
threshold, and a dry run lists exactly what would go. Replay re-runs the independent evaluator on the
recorded batch snapshot (never on current data) and compares the result with the recorded evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone

from api.ml import research_ledger as L

HEX = re.compile(r'\b[0-9a-f]{64}\b')


def _snapshots():
    folder = L.ROOT / 'snapshots'
    return sorted(p for p in folder.glob('*.json')) if folder.exists() else []


def referenced():
    """Every digest that any ledger event mentions, plus the serving and job records."""
    refs = set()
    with L.connect() as c:
        for (payload,) in c.execute('SELECT payload FROM events'):
            refs.update(HEX.findall(payload))
    try:
        from api.ml import factor_serving
        for row in factor_serving.history(1000):
            refs.update(HEX.findall(json.dumps(row)))
    except Exception:  # noqa: BLE001 — serving store absent
        pass
    return refs


def storage():
    files = _snapshots()
    refs = referenced()
    sizes = {p.stem: p.stat().st_size for p in files}
    other = 0
    for p in L.ROOT.rglob('*') if L.ROOT.exists() else []:
        if p.is_file() and p.parent.name != 'snapshots':
            other += p.stat().st_size
    from api.ml.jobs import STORAGE_QUOTA_BYTES
    used = sum(sizes.values()) + other
    return {'snapshots': len(files), 'snapshot_bytes': sum(sizes.values()),
            'referenced_snapshots': sum(1 for k in sizes if k in refs),
            'unreferenced_snapshots': sum(1 for k in sizes if k not in refs),
            'unreferenced_bytes': sum(v for k, v in sizes.items() if k not in refs),
            'other_bytes': other, 'used_bytes': used, 'quota_bytes': STORAGE_QUOTA_BYTES,
            'quota_share': round(used / STORAGE_QUOTA_BYTES, 4)}


def verify(limit=None):
    """Recompute every snapshot hash. A mismatch or a referenced-but-missing snapshot is reported, not repaired."""
    files = _snapshots()[:limit] if limit else _snapshots()
    corrupt = []
    for p in files:
        if hashlib.sha256(p.read_bytes()).hexdigest() != p.stem:
            corrupt.append(p.stem)
    present = {p.stem for p in _snapshots()}
    # Only snapshot-shaped references can be missing; other digests (model digests, ids) are not files.
    snapshot_refs = set()
    for kind in ('proposal', 'evaluation_requested', 'forecast', 'source_version', 'candidate'):
        for r in L.events(kind, 100000):
            for key in ('input_snapshot', 'target_snapshot', 'snapshot'):
                if isinstance(r.get(key), str) and HEX.fullmatch(r[key]):
                    snapshot_refs.add(r[key])
    missing = sorted(snapshot_refs - present)
    result = {'checked': len(files), 'corrupt': corrupt, 'missing_referenced': missing[:50],
              'missing_count': len(missing), 'ok': not corrupt and not missing,
              'checked_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    L.append('integrity_check', L.digest(result), result)
    return result


def load_verified(key):
    path = L.ROOT / 'snapshots' / (key + '.json')
    if not path.exists():
        raise LookupError(f'Snapshot {key[:12]} is missing')
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != key:
        raise ValueError(f'Snapshot {key[:12]} failed integrity verification')
    return json.loads(body)


def retention_plan(older_than_days=30):
    cutoff = time.time() - older_than_days * 86400
    refs = referenced()
    delete = [p for p in _snapshots() if p.stem not in refs and p.stat().st_mtime < cutoff]
    return {'older_than_days': older_than_days, 'would_delete': [p.stem for p in delete][:200],
            'count': len(delete), 'bytes': sum(p.stat().st_size for p in delete),
            'kept_referenced': sum(1 for p in _snapshots() if p.stem in refs),
            'policy': 'Only unreferenced snapshots older than the threshold. Anything a run, model, forecast, source or serving record names is kept.'}


def retention(apply=False, older_than_days=30, by='system'):
    plan = retention_plan(older_than_days)
    if not apply:
        return {**plan, 'applied': False}
    refs = referenced()  # re-read immediately before deleting
    deleted = []
    for key in plan['would_delete']:
        if key in refs:
            continue
        try:
            (L.ROOT / 'snapshots' / (key + '.json')).unlink()
            deleted.append(key)
        except FileNotFoundError:
            pass
    record = {'deleted': deleted, 'count': len(deleted), 'older_than_days': older_than_days, 'by': by,
              'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    L.append('retention', L.digest(record), record)
    return {**plan, 'applied': True, 'deleted': len(deleted)}


COMPARED = ('status', 'discovery_gain', 'recent_48m_gain', 'p_value', 'adjusted_p', 'evaluation_months')


def replay(run_id, progress=None):
    """Re-run the recorded evaluation batches of one run from their immutable snapshots."""
    from api.ml.factor_evaluation import PROTOCOL, isolated_evaluate
    from api.ml.factor_discovery import code_digests
    started = next((r for r in L.events('run_started', 100000) if r['identity'] == run_id), None)
    if started is None:
        raise LookupError('Unknown run id')
    requests = [r for r in L.events('evaluation_requested', 100000) if r['identity'].startswith(run_id + ':')]
    if not requests:
        raise LookupError('This run recorded no evaluation batches')
    recorded = {}
    for r in L.events('evaluation', 100000):
        if r['identity'].startswith(run_id + ':'):
            recorded[(r.get('task'), r.get('factor'))] = r
    code_now = code_digests()
    changed = sorted(k for k, v in (started.get('code') or {}).items() if code_now.get(k) != v)
    tasks = []
    for i, req in enumerate(sorted(requests, key=lambda r: r['identity'])):
        task = req['identity'].split(':', 1)[1]
        if progress:
            progress('replaying', i / len(requests), f'Re-evaluating {task} from snapshot {req["snapshot"][:12]}')
        payload = load_verified(req['snapshot'])
        out = isolated_evaluate(payload, timeout=600)
        diffs = []
        for res in out['results']:
            old = recorded.get((task, res['factor']))
            if old is None:
                diffs.append({'factor': res['factor'], 'problem': 'no recorded evaluation'}); continue
            for key in COMPARED:
                a, b = old.get(key), res.get(key)
                same = (a == b) or (isinstance(a, float) and isinstance(b, float) and abs(a - b) <= 1e-9 * max(1, abs(a)))
                if not same:
                    diffs.append({'factor': res['factor'], 'field': key, 'recorded': a, 'replayed': b})
        tasks.append({'task': task, 'snapshot': req['snapshot'], 'recorded_protocol': req.get('protocol'),
                      'replay_protocol': out['protocol'], 'factors': len(out['results']), 'differences': diffs[:50],
                      'matches': not diffs})
    result = {'run_id': run_id, 'tasks': tasks, 'matches': all(t['matches'] for t in tasks),
              'code_changed_since_run': changed, 'protocol_now': PROTOCOL,
              'note': ('Replay used recorded snapshots only, never current data. ' +
                       ('Evaluator code changed since the run, so differences can come from the code rather than the data.'
                        if changed else 'Evaluator code is unchanged since the run.')),
              'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    L.append('replay', run_id + ':' + L.digest(result)[:16], result)
    return result


def lineage(run_id):
    """References between a run, its datasets, batches, candidates and forecasts."""
    started = next((r for r in L.events('run_started', 100000) if r['identity'] == run_id), None)
    if started is None:
        raise LookupError('Unknown run id')
    finished = next((r for r in L.events('run_finished', 100000) if r['identity'] == run_id), None)
    contract = next((r for r in L.events('data_contract', 100000) if r['identity'] == run_id), None)
    batches = [r for r in L.events('evaluation_requested', 100000) if r['identity'].startswith(run_id + ':')]
    evaluations = [r for r in L.events('evaluation', 100000) if r['identity'].startswith(run_id + ':')]
    ids = {r.get('candidate_id') for r in evaluations}
    shadow = [c for c in L.events('candidate', 100000) if c['specification'].get('screening_id') in ids]
    return {'run_id': run_id, 'started': started, 'finished': bool(finished),
            'data_contract': contract and {k: contract[k] for k in ('digest', 'classes', 'quality_failures')},
            'batches': [{'task': b['identity'].split(':', 1)[1], 'snapshot': b['snapshot'], 'protocol': b.get('protocol'),
                         'input_snapshot': b.get('input_snapshot'), 'target_snapshot': b.get('target_snapshot')} for b in batches],
            'evaluations': len(evaluations),
            'statuses': {s: sum(1 for e in evaluations if e.get('status') == s) for s in {e.get('status') for e in evaluations}},
            'shadow_candidates': [{'id': c['identity'], 'task': c['specification']['task'], 'factor': c['specification']['factor']} for c in shadow],
            'replays': [r for r in L.events('replay', 1000) if r['identity'].startswith(run_id + ':')][:5]}


def runs(limit=20):
    started = L.events('run_started', limit)
    finished = {r['identity']: r for r in L.events('run_finished', 1000)}
    failed = {r['identity'].split(':')[0]: r for r in L.events('run_failed', 1000)}
    try:
        from api.ml import jobs
        active = {j['id'] for j in jobs.list_jobs(50) if j['state'] in ('queued', 'running')}
    except Exception:  # noqa: BLE001
        active = set()
    out = []
    for r in started:
        f = finished.get(r['identity'])
        statuses = {}
        for x in (f or {}).get('results', []):
            statuses[x.get('status')] = statuses.get(x.get('status'), 0) + 1
        out.append({'run_id': r['identity'], 'started_at': r['recorded_at'], 'protocol': r.get('protocol'),
                    'state': 'completed' if f else 'failed' if r['identity'] in failed else 'running' if r['identity'] in active else 'interrupted',
                    'failure': (failed.get(r['identity']) or {}).get('reason'),
                    'tested_factors': (f or {}).get('tested_factors'), 'results': len((f or {}).get('results', [])),
                    'statuses': statuses, 'revision': r.get('revision'), 'environment': r.get('environment')})
    return out


# ── durable job entry points ────────────────────────────────────────────────────
def job_replay(config, progress, job):
    return replay(config['run_id'], progress)


def job_verify(config, progress, job):
    progress('verifying', 0.1, 'Recomputing snapshot hashes')
    return verify()


def job_retention(config, progress, job):
    progress('retention', 0.1, 'Planning reference-safe retention')
    return retention(bool(config.get('apply')), int(config.get('older_than_days', 30)), job['owner'])
