"""Operational status, schedule reliability, in-app incidents and reliability measurements for the ML platform.

Schedules
---------
Every scheduled ML job is defined here once and submitted through the durable job queue with a persisted *slot*
identity (UTC), the same path manual jobs use. `tick()` (run by the job supervisor about once a minute) looks only at
the most recent due slot of each schedule:
* not yet submitted and still inside its catch-up window → submitted, recorded as on time or as a catch-up;
* not submitted and outside the window → recorded as `missed` and **not** run late: a historical research slot must not
  be re-executed on today's data and presented as that slot's run;
* submitted and failed → retried with backoff up to the schedule's retry limit, each retry its own idempotency key.
Only the latest slot is considered, so a long outage produces one catch-up at most, never a backlog.

Incidents
---------
`evaluate_incidents()` derives meaningful conditions from recorded evidence (provider failures, stale or failing data
contracts, repeatedly failing workers, artifact corruption or overdue verification, serving fallback, storage near
quota, overdue or failed backups, missed schedules). One stable key per condition; repeated detection refreshes
`last_seen` and a count instead of creating a new incident; a cleared condition is resolved automatically and recorded
as such. Users can acknowledge or resolve. Nothing is sent outside the application.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from api.ml import research_ledger as L

# id → kind, cadence, slot format, due time, catch-up window, retry policy, config
SCHEDULES = {
    'factor_discovery': {'kind': 'factor_discovery', 'cadence': 'monthly', 'day': 3, 'hour': 7, 'minute': 30,
                         'catch_up_hours': 72, 'retries': 1, 'backoff_minutes': 60, 'label': 'Monthly factor discovery'},
    'factor_shadow': {'kind': 'factor_shadow', 'cadence': 'daily', 'hour': 8, 'minute': 30,
                      'catch_up_hours': 12, 'retries': 2, 'backoff_minutes': 30, 'label': 'Daily shadow update'},
    'retrain_check': {'kind': 'retrain_check', 'cadence': 'daily', 'hour': 9, 'minute': 0,
                      'catch_up_hours': 12, 'retries': 2, 'backoff_minutes': 30, 'label': 'Daily retraining check'},
    'data_receipts': {'kind': 'data_receipts', 'cadence': 'daily', 'hour': 6, 'minute': 45,
                      'catch_up_hours': 18, 'retries': 2, 'backoff_minutes': 60, 'label': 'Daily receipt collection'},
    'ml_backup': {'kind': 'ml_backup', 'cadence': 'daily', 'hour': 3, 'minute': 45,
                  'catch_up_hours': 20, 'retries': 2, 'backoff_minutes': 60, 'label': 'Daily ML backup'},
    'artifact_verify': {'kind': 'artifact_verify', 'cadence': 'weekly', 'weekday': 6, 'hour': 4, 'minute': 15,
                        'catch_up_hours': 72, 'retries': 1, 'backoff_minutes': 60, 'label': 'Weekly artifact verification'},
}
STATUSES = ('healthy', 'degraded', 'unavailable', 'waiting_for_data', 'paused')


def ops_config():
    from pathlib import Path
    return json.loads((Path(__file__).resolve().parents[2] / 'config' / 'ml_operations.json').read_text())


@contextmanager
def connect():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    c = connect_db(L.ROOT / 'operations.sqlite', timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('''CREATE TABLE IF NOT EXISTS slots (schedule TEXT, slot TEXT, due_at TEXT, state TEXT, job_id TEXT, attempt INTEGER,
                 reason TEXT, recorded_at TEXT, PRIMARY KEY(schedule, slot, attempt))''')
    c.execute('''CREATE TABLE IF NOT EXISTS incidents (key TEXT PRIMARY KEY, kind TEXT, severity TEXT, title TEXT, first_seen TEXT,
                 last_seen TEXT, occurrences INTEGER, evidence TEXT, affected TEXT, action TEXT, link TEXT, state TEXT,
                 acknowledged_by TEXT, acknowledged_at TEXT, resolved_by TEXT, resolved_at TEXT, resolution TEXT)''')
    c.execute('CREATE TABLE IF NOT EXISTS incident_events (id INTEGER PRIMARY KEY, key TEXT, at TEXT, event TEXT, by TEXT, detail TEXT)')
    c.execute("CREATE TRIGGER IF NOT EXISTS incident_events_append_only BEFORE UPDATE ON incident_events BEGIN SELECT RAISE(ABORT,'append-only'); END")
    c.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)')
    c.execute('''CREATE TABLE IF NOT EXISTS slot_waits (schedule TEXT, slot TEXT, since TEXT, pending TEXT, latest TEXT,
                 updated_at TEXT, resolved_at TEXT, resolution TEXT, PRIMARY KEY(schedule, slot))''')
    try:
        yield c
    finally:
        c.close()


_storage_cache = {'at': 0.0, 'root': None, 'value': None}


def _storage():
    """Storage use changes slowly and walking the research tree costs ~1 s under load: reuse it for 5 minutes."""
    import time
    from api.ml import artifacts
    if _storage_cache['value'] is None or _storage_cache['root'] != str(L.ROOT) or time.monotonic() - _storage_cache['at'] > 300:
        _storage_cache.update(at=time.monotonic(), root=str(L.ROOT), value=artifacts.storage())
    return _storage_cache['value']


def _now(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _iso(t):
    return t.isoformat(timespec='seconds') if t else None


# ── schedules ─────────────────────────────────────────────────────────────────
def last_due(sched, now):
    """The most recent due time at or before `now` (UTC) and its slot identity."""
    if sched['cadence'] == 'daily':
        due = now.replace(hour=sched['hour'], minute=sched['minute'], second=0, microsecond=0)
        if due > now:
            due -= timedelta(days=1)
        return due, due.strftime('%Y-%m-%d')
    if sched['cadence'] == 'weekly':
        due = now.replace(hour=sched['hour'], minute=sched['minute'], second=0, microsecond=0)
        due -= timedelta(days=(due.weekday() - sched['weekday']) % 7)
        if due > now:
            due -= timedelta(days=7)
        return due, due.strftime('%G-W%V')
    due = now.replace(day=sched['day'], hour=sched['hour'], minute=sched['minute'], second=0, microsecond=0)
    if due > now:
        y, m = (due.year, due.month - 1) if due.month > 1 else (due.year - 1, 12)
        due = due.replace(year=y, month=m)
    return due, due.strftime('%Y-%m')


def next_due(sched, now):
    due, _ = last_due(sched, now)
    if sched['cadence'] == 'daily':
        return due + timedelta(days=1)
    if sched['cadence'] == 'weekly':
        return due + timedelta(days=7)
    y, m = (due.year, due.month + 1) if due.month < 12 else (due.year + 1, 1)
    return due.replace(year=y, month=m)


def slot_key(sched_id, slot, attempt=1):
    """Same keys the APScheduler triggers in api/main.py use for first attempts, so the two paths dedupe."""
    legacy = {'factor_discovery': f'factor_discovery:{slot}', 'factor_shadow': f'factor_shadow:{slot}', 'retrain_check': f'retrain_check:{slot}'}
    base = legacy.get(sched_id, f'{sched_id}:{slot}')
    return base if attempt == 1 else f'{base}:retry{attempt - 1}'


# Caches `job_receipts` reads (via factor_discovery.load_series) that the provider supervisor (api.ml.online) refreshes.
RECEIPT_INPUT_CACHES = {'ri_ml_fred', 'ri_ml_market', 'ri_ml_context', 'ri_ml_text', 'ri_ml_extended'}
RECEIPT_WAIT_GUARD_HOURS = 1        # never hold the receipt slot inside the last hour of its catch-up window


def receipt_inputs_pending(now=None):
    """Supervisor sources feeding receipts that are due for refresh or refreshing right now ([] = inputs current).

    A source in failure backoff is not due, so a failing provider never holds receipts; it is receipted as last-good.
    """
    from api.ml import online
    if not online.status()['enabled']:
        return []
    t = _now(now).timestamp()
    sources = online.read().get('sources', {})
    pending = []
    for name, c in online.CONTRACTS.items():
        if c.get('cache') not in RECEIPT_INPUT_CACHES:
            continue
        rec = sources.get(name, {})
        if t - rec.get('last_attempt', 0) >= max(c['seconds'], rec.get('backoff_seconds', 0)):
            pending.append(name)
        elif rec.get('status') == 'refreshing' and t - rec.get('last_attempt', 0) < c.get('timeout', 300) + 60:
            pending.append(name + ' (refreshing)')     # persisted, so visible from the job worker's process;
            # bounded by the source's timeout so a crashed refresh cannot hold receipts
    if online._lock.locked():
        pending.append('refresh in progress')
    return pending


def tick(now=None, submit=True):
    """Bounded, idempotent schedule reconciliation (see module docstring). Returns the decisions taken."""
    from api.ml import jobs
    now = _now(now)
    out = []
    for sid, sched in SCHEDULES.items():
        due, slot = last_due(sched, now)
        with jobs.connect() as jc:
            rows = jc.execute('SELECT id, state, idempotency_key, finished_at FROM jobs WHERE idempotency_key LIKE ? ORDER BY created_at',
                              (slot_key(sid, slot).split(':retry')[0] + '%',)).fetchall()
        rows = [r for r in rows if r['idempotency_key'] == slot_key(sid, slot) or r['idempotency_key'].startswith(slot_key(sid, slot) + ':retry')]
        decision, reason, job_id, attempt = None, None, None, len(rows) + 1
        if not rows:
            if now - due > timedelta(hours=sched['catch_up_hours']):
                decision, reason = 'missed', (f"Due {_iso(due)}; outside the {sched['catch_up_hours']} h catch-up window. "
                                              'Not run late: a past slot is never re-executed on current data.')
            else:
                decision = 'submitted' if now - due < timedelta(minutes=10) else 'catch_up'
                reason = None if decision == 'submitted' else f'Submitted {round((now - due).total_seconds() / 3600, 1)} h after it was due'
        else:
            last = rows[-1]
            if last['state'] == 'failed' and len(rows) <= sched['retries']:
                finished = datetime.fromtimestamp(last['finished_at'], timezone.utc) if last['finished_at'] else now  # jobs store epoch seconds
                if now - finished >= timedelta(minutes=sched['backoff_minutes'] * len(rows)):
                    decision, reason = 'retry', f"Attempt {len(rows) + 1} after failure of job {last['id'][:8]}"
                else:
                    decision, reason = 'backoff', f"Retry after {sched['backoff_minutes'] * len(rows)} min backoff"
            elif last['state'] == 'failed':
                decision, reason = 'retry_limit', f"{len(rows)} attempts failed; no further automatic retry"
        if (decision in ('submitted', 'catch_up', 'retry') and sid == 'data_receipts'
                and now - due < timedelta(hours=sched['catch_up_hours'] - RECEIPT_WAIT_GUARD_HOURS)):
            # Receipts record what the inputs say now; run them after the supervisor has refreshed those inputs
            # (seen 2026-11-14: a start-up catch-up ran a minute before the refresh and recorded nothing new).
            pending = receipt_inputs_pending(now)
            latest = due + timedelta(hours=sched['catch_up_hours'] - RECEIPT_WAIT_GUARD_HOURS)
            if pending:
                with connect() as c:                # the wait is recorded (first start kept) so the Schedules view can show it
                    c.execute('INSERT INTO slot_waits(schedule,slot,since,pending,latest,updated_at) VALUES(?,?,?,?,?,?) '
                              'ON CONFLICT(schedule,slot) DO UPDATE SET pending=excluded.pending, updated_at=excluded.updated_at',
                              (sid, slot, _iso(now), json.dumps(pending), _iso(latest), _iso(now)))
                out.append({'schedule': sid, 'slot': slot, 'decision': 'waiting_for_inputs',
                            'reason': 'Waiting for input refresh: ' + ', '.join(pending), 'job': None})
                continue
            if submit:
                with connect() as c:
                    c.execute("UPDATE slot_waits SET resolved_at=?, resolution='inputs refreshed' WHERE schedule=? AND slot=? AND resolved_at IS NULL",
                              (_iso(now), sid, slot))
        elif decision in ('submitted', 'catch_up', 'retry') and sid == 'data_receipts' and submit:
            with connect() as c:
                c.execute("UPDATE slot_waits SET resolved_at=?, resolution='latest permitted time reached; submitted with the inputs available' "
                          "WHERE schedule=? AND slot=? AND resolved_at IS NULL", (_iso(now), sid, slot))
        if decision in ('submitted', 'catch_up', 'retry') and submit:
            if sched['kind'] == 'factor_discovery':
                from api.ml.factor_discovery import request
                if attempt == 1:
                    res = request(False, 'scheduler', 'schedule')
                    job_id = res['job']['id']
                else:
                    job_id = jobs.submit(sched['kind'], 'scheduler', {}, idempotency_key=slot_key(sid, slot, attempt), source='schedule')['job']['id']
            else:
                job_id = jobs.submit(sched['kind'], 'scheduler', {}, idempotency_key=slot_key(sid, slot, attempt), source='schedule')['job']['id']
        if decision and decision != 'backoff':
            with connect() as c:
                c.execute('INSERT OR IGNORE INTO slots VALUES(?,?,?,?,?,?,?,?)',
                          (sid, slot, _iso(due), decision, job_id, attempt if decision not in ('missed', 'retry_limit') else 0, reason, _iso(now)))
        out.append({'schedule': sid, 'slot': slot, 'decision': decision or 'already_handled', 'reason': reason, 'job': job_id})
    return out


OUTCOME_LABELS = {'new_data': 'Collected — new data', 'unchanged': 'Collected — no new data', 'partial': 'Partial collection',
                  'failed': 'Failed collection', 'running': 'In progress'}


def collection_outcome(run):
    """Classify one receipt run from its recorded result (no inference beyond what the job stored)."""
    from api.ml import jobs
    state = run.get('state')
    base = {'job': run.get('id'), 'at': jobs.iso(run.get('finished_at') or run.get('created_at'))}
    if state in ('queued', 'running', 'claimed'):
        return {**base, 'outcome': 'running', 'label': OUTCOME_LABELS['running']}
    if state != 'completed':
        return {**base, 'outcome': 'failed', 'label': OUTCOME_LABELS['failed'], 'detail': run.get('error')}
    try:
        res = json.loads(run.get('result') or '{}')
    except (TypeError, ValueError):
        res = {}
    stale = res.get('older_inputs') or []
    # Partial = some inputs came from an older copy because their refresh failed. Series that were read but fail
    # their data-quality contracts (genuine gaps) are reported separately, not as a partial collection.
    if stale:
        kind = 'partial'
    elif (res.get('new_receipts') or 0) + (res.get('revisions') or 0) > 0:
        kind = 'new_data'
    else:
        kind = 'unchanged'
    return {**base, 'outcome': kind, 'label': OUTCOME_LABELS[kind], 'new_receipts': res.get('new_receipts'),
            'revisions': res.get('revisions'), 'quality_failures': res.get('quality_failures'), 'older_inputs': stale}


def schedule_status(now=None):
    from api.ml import jobs
    now = _now(now)
    out = []
    with connect() as c:
        hist = {}
        for r in c.execute('SELECT * FROM slots ORDER BY recorded_at DESC LIMIT 400'):
            hist.setdefault(r['schedule'], []).append(dict(r))
    for sid, sched in SCHEDULES.items():
        with jobs.connect() as jc:
            runs = [dict(r) for r in jc.execute("SELECT id,state,created_at,started_at,finished_at,error,source,idempotency_key,result FROM jobs "
                                                "WHERE kind=? AND source='schedule' ORDER BY created_at DESC LIMIT 30", (sched['kind'],))]
        success = next((r for r in runs if r['state'] == 'completed'), None)
        due, slot = last_due(sched, now)
        missed = [h for h in hist.get(sid, []) if h['state'] == 'missed']
        extra = {}
        if sid == 'data_receipts':
            with connect() as c:
                w = c.execute('SELECT * FROM slot_waits WHERE schedule=? ORDER BY since DESC LIMIT 1', (sid,)).fetchone()
            extra['waiting'] = ({'slot': w['slot'], 'since': w['since'], 'pending': json.loads(w['pending'] or '[]'),
                                 'latest_permitted': w['latest'], 'resolved_at': w['resolved_at'], 'resolution': w['resolution']}
                                if w else None)
            extra['outcomes'] = [collection_outcome(r) for r in runs[:8]] + [
                {'slot': h['slot'], 'outcome': 'missed', 'label': 'Missed collection', 'detail': h['reason']} for h in missed[:3]]
        out.append({**extra, 'id': sid, 'label': sched['label'], 'kind': sched['kind'], 'cadence': sched['cadence'],
                    'timezone': 'UTC', 'last_due': _iso(due), 'next_due': _iso(next_due(sched, now)), 'current_slot': slot,
                    'last_success': jobs.iso(success['finished_at']) if success else None,
                    'last_success_job': success['id'] if success else None,
                    'recent_runs': [{'id': r['id'], 'state': r['state'], 'created_at': jobs.iso(r['created_at']), 'error': r['error'],
                                     'key': r['idempotency_key']} for r in runs[:8]],
                    'history': hist.get(sid, [])[:10], 'missed': len(missed),
                    'catch_up_hours': sched['catch_up_hours'], 'retries': sched['retries']})
    return out


# ── incidents ─────────────────────────────────────────────────────────────────
def _conditions(now):
    """(key, kind, severity, title, evidence, affected, action, link) for every currently active condition."""
    from api.ml import factor_serving, jobs
    ops = ops_config()
    found = []
    failures = L.events('agent_unavailable', 20) + L.events('agent_recipe_failure', 20)
    recent = [f for f in failures if now - datetime.fromisoformat(f['recorded_at']) < timedelta(days=7)]
    if recent:
        found.append(('provider_unavailable', 'provider', 'warning', 'AI provider unavailable',
                      {'failures_7d': len(recent), 'last': recent[0]['recorded_at'], 'reason': recent[0].get('reason')}, ['factor_discovery'],
                      'Discovery falls back to deterministic recipes. Check the provider configuration if this persists.', 'experiments'))
    contract = (L.events('data_contract', 1) or [None])[0]
    if contract is None:
        found.append(('data_contract_missing', 'data', 'warning', 'No data contract recorded', {}, ['all tasks'],
                      'Run the daily receipt collection or a discovery run.', 'data'))
    else:
        age = now - datetime.fromisoformat(contract['recorded_at'])
        if age > timedelta(days=ops.get('data_stale_days', 3)):
            found.append(('data_stale', 'data', 'warning', 'Required data not refreshed',
                          {'last_contract': contract['recorded_at'], 'age_days': round(age.total_seconds() / 86400, 1)}, ['all tasks'],
                          'Check the receipt-collection schedule and provider availability.', 'data'))
        for f in contract.get('quality_failures') or []:
            found.append((f"contract:{f['key']}", 'data', 'warning', f"Data contract failing: {f['key']}",
                          {'failures': f['failures'], 'contract': contract['identity']}, _tasks_using(f['key']),
                          'Inspect the series in Data contracts; tasks using it cannot reach production until it passes.', 'data'))
    with jobs.connect() as c:
        rows = c.execute("SELECT kind, count(*) n, max(finished_at) last, max(error) err FROM jobs WHERE state IN ('failed','interrupted') "
                         'AND finished_at > ? GROUP BY kind', (now.timestamp() - 86400,)).fetchall()
    for r in rows:
        if r['n'] >= ops.get('worker_failures_24h', 3):
            found.append((f"worker_failing:{r['kind']}", 'jobs', 'critical', f"{r['kind']} failing repeatedly",
                          {'failures_24h': r['n'], 'last_error': r['err']}, [r['kind']], 'Open the job log; fix the cause before retrying.', 'jobs'))
    checks = L.events('integrity_check', 1)
    if checks and not checks[0].get('ok'):
        found.append(('artifact_corruption', 'artifacts', 'critical', 'Artifact integrity failure',
                      {k: checks[0].get(k) for k in ('corrupt', 'missing_count', 'checked_at')}, ['serving', 'replay'],
                      'Restore the affected snapshots from the latest verified backup; do not delete referenced evidence.', 'jobs'))
    if not checks or now - datetime.fromisoformat(checks[0]['checked_at']) > timedelta(days=ops.get('verification_max_age_days', 8)):
        found.append(('verification_overdue', 'artifacts', 'warning', 'Artifact verification overdue',
                      {'last': checks[0]['checked_at'] if checks else None}, ['all evidence'], 'Run "Verify artifacts".', 'jobs'))
    inf = factor_serving.inference_log(50)
    if len(inf) >= 10:
        rate = sum(1 for i in inf if i.get('fallback')) / len(inf)
        if rate > ops.get('max_fallback_rate', .2):
            found.append(('serving_fallback', 'serving', 'critical', 'Excessive serving fallback',
                          {'fallback_rate': round(rate, 3), 'sample': len(inf)}, sorted({i['task'] for i in inf}),
                          'Inspect fallback reasons in the registry; roll back the factor champion if inputs are unavailable.', 'registry'))
    st = _storage()
    if st['quota_share'] > ops.get('storage_warning_share', .8):
        found.append(('storage_quota', 'storage', 'warning', 'Research storage nearing quota', {k: st[k] for k in ('used_bytes', 'quota_bytes')},
                      ['all jobs'], 'Run a retention dry run, then apply it; referenced evidence is never removed.', 'jobs'))
    backups = L.events('backup', 1)
    if not backups or now - datetime.fromisoformat(backups[0]['recorded_at']) > timedelta(hours=ops.get('backup_max_age_hours', 36)):
        found.append(('backup_overdue', 'backup', 'warning', 'Backup overdue', {'last': backups[0]['recorded_at'] if backups else None},
                      ['recovery'], 'Run the ML backup job; verify it completes.', 'jobs'))
    with connect() as c:
        missed = c.execute("SELECT schedule, count(*) n, max(due_at) last FROM slots WHERE state='missed' AND recorded_at > ? GROUP BY schedule",
                           (_iso(now - timedelta(days=7)),)).fetchall()
    for m in missed:
        found.append((f"schedule_missed:{m['schedule']}", 'schedule', 'warning', f"Scheduled run missed: {SCHEDULES.get(m['schedule'], {}).get('label', m['schedule'])}",
                      {'missed_7d': m['n'], 'last_due': m['last']}, [m['schedule']],
                      'Check that the API and its job supervisor were running at the due time.', 'jobs'))
    return found


def _tasks_using(key):
    from api.ml.tasks import TASKS
    return [t for t, task in TASKS.items() if key in task.features] or ['research inputs']


def evaluate_incidents(now=None):
    now = _now(now)
    active = {k[0]: k for k in _conditions(now)}
    stamp = _iso(now)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        existing = {r['key']: dict(r) for r in c.execute('SELECT * FROM incidents')}
        for key, (k, kind, sev, title, evidence, affected, action, link) in active.items():
            old = existing.get(key)
            if old is None or old['state'] == 'resolved':
                c.execute('INSERT OR REPLACE INTO incidents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL,NULL,NULL)',
                          (key, kind, sev, title, stamp, stamp, (old or {}).get('occurrences', 0) + 1, json.dumps(evidence, default=str),
                           json.dumps(affected), action, link, 'open'))
                c.execute('INSERT INTO incident_events(key,at,event,by,detail) VALUES(?,?,?,?,?)', (key, stamp, 'opened' if old is None else 'reopened', 'system', title))
            else:
                c.execute('UPDATE incidents SET last_seen=?, evidence=?, severity=? WHERE key=?', (stamp, json.dumps(evidence, default=str), sev, key))
        for key, old in existing.items():
            if key not in active and old['state'] != 'resolved':
                c.execute("UPDATE incidents SET state='resolved', resolved_by='system', resolved_at=?, resolution='Condition no longer detected' WHERE key=?", (stamp, key))
                c.execute('INSERT INTO incident_events(key,at,event,by,detail) VALUES(?,?,?,?,?)', (key, stamp, 'auto_resolved', 'system', 'Condition cleared'))
        c.execute('COMMIT')
    return incidents()


def incidents(include_resolved=True, limit=100):
    with connect() as c:
        rows = [dict(r) for r in c.execute('SELECT * FROM incidents ORDER BY (state=\'resolved\'), last_seen DESC LIMIT ?', (limit,))]
    for r in rows:
        r['evidence'], r['affected'] = json.loads(r['evidence'] or '{}'), json.loads(r['affected'] or '[]')
    return [r for r in rows if include_resolved or r['state'] != 'resolved']


def act_incident(key, action, by, note=''):
    if action not in ('acknowledge', 'resolve'):
        raise ValueError('Unknown incident action')
    stamp = _iso(_now())
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM incidents WHERE key=?', (key,)).fetchone()
        if row is None:
            c.execute('ROLLBACK'); raise LookupError('Unknown incident')
        if row['state'] == 'resolved':
            c.execute('ROLLBACK'); raise ValueError('Incident already resolved')
        if action == 'acknowledge':
            c.execute("UPDATE incidents SET state='acknowledged', acknowledged_by=?, acknowledged_at=? WHERE key=?", (by, stamp, key))
        else:
            c.execute("UPDATE incidents SET state='resolved', resolved_by=?, resolved_at=?, resolution=? WHERE key=?", (by, stamp, note[:300] or 'Resolved by operator', key))
        c.execute('INSERT INTO incident_events(key,at,event,by,detail) VALUES(?,?,?,?,?)', (key, stamp, action, by, note[:300]))
        c.execute('COMMIT')
    return next(i for i in incidents() if i['key'] == key)


# ── unified status and reliability ────────────────────────────────────────────
def status(now=None):
    from api.ml import factor_serving, jobs, retraining
    now = _now(now)
    h = jobs.health()
    ops = ops_config()  # the same thresholds the incident rules use
    comps = []

    def add(key, label, state, detail, link, essential=True, evidence=None):
        comps.append({'key': key, 'label': label, 'status': state, 'detail': detail, 'link': link, 'essential': essential, 'evidence': evidence or {}})
    add('api', 'API', 'healthy', 'Responding', 'jobs')
    w = h['worker']
    add('worker', 'Job worker', 'healthy' if w['alive'] else 'unavailable',
        f"Heartbeat {w['last_heartbeat'] or 'never'}" + ('' if w['alive'] else ' — queued jobs will not run'), 'jobs', evidence={'pid': w['pid']})
    q, age = h['queue'], h['oldest_queued_age_s']
    add('queue', 'Queue', 'degraded' if (age or 0) > 3600 else 'healthy', f"{q['running']} running, {q['queued']} queued"
        + (f", oldest waiting {round(age / 60)} min" if age else ''), 'jobs', evidence={'queue': q})
    for s in schedule_status(now):
        due = datetime.fromisoformat(s['last_due'])
        ok = s['last_success'] and datetime.fromisoformat(s['last_success']) >= due - timedelta(minutes=1)
        recent_state = s['recent_runs'][0]['state'] if s['recent_runs'] else None
        state = 'healthy' if ok else 'degraded' if (s['missed'] or recent_state in ('failed', 'interrupted')) else \
            'waiting_for_data' if recent_state in ('queued', 'running') else 'degraded' if now - due > timedelta(hours=SCHEDULES[s['id']]['catch_up_hours']) else 'waiting_for_data'
        add('schedule:' + s['id'], s['label'], state, f"Last success {s['last_success'] or 'never'} · next {s['next_due']} UTC"
            + (f" · {s['missed']} missed" if s['missed'] else ''), 'jobs', essential=False,
            evidence={'job': s['last_success_job'], 'slot': s['current_slot']})
    failures = L.events('agent_unavailable', 5)
    ok_runs = L.events('agent_proposals', 1) + L.events('agent_recipes', 1)
    add('provider', 'AI provider (optional)', 'degraded' if failures and (not ok_runs or failures[0]['recorded_at'] > ok_runs[0]['recorded_at']) else 'healthy',
        'Discovery falls back to deterministic recipes when it is unavailable', 'experiments', essential=False)
    contract = (L.events('data_contract', 1) or [None])[0]
    if contract is None:
        add('data', 'Dataset freshness', 'waiting_for_data', 'No data contract yet', 'data')
    else:
        age = (now - datetime.fromisoformat(contract['recorded_at'])).total_seconds() / 86400
        add('data', 'Dataset freshness', 'healthy' if age <= ops.get('data_stale_days', 3) and not contract['quality_failures'] else 'degraded',
            f"Last contract {contract['recorded_at'][:16]} ({age:.1f} d) · {len(contract['quality_failures'])} failing series", 'data',
            evidence={'contract': contract['identity']})
    chk = L.events('integrity_check', 1)
    add('artifacts', 'Artifact verification', 'waiting_for_data' if not chk else 'unavailable' if not chk[0]['ok'] else
        'healthy' if now - datetime.fromisoformat(chk[0]['checked_at']) < timedelta(days=ops.get('verification_max_age_days', 8)) else 'degraded',
        f"Last check {chk[0]['checked_at'] if chk else 'never'}", 'jobs')
    inf = factor_serving.inference_log(100)
    if not factor_serving.pointers(fresh=True):
        add('serving', 'Factor serving', 'healthy', 'No factor champion; native models serve every task', 'registry', essential=False)
    else:
        rate = sum(1 for i in inf if i.get('fallback')) / len(inf) if inf else 0
        lat = sorted(i['latency_ms'] for i in inf if i.get('latency_ms') is not None)
        add('serving', 'Factor serving', 'degraded' if rate > ops.get('max_fallback_rate', .2) else 'healthy', f"Fallback rate {rate:.0%} over {len(inf)} inferences"
            + (f", median latency {lat[len(lat) // 2]:.1f} ms" if lat else ''), 'registry', essential=False)
    st = _storage()
    add('storage', 'Research storage', 'degraded' if st['quota_share'] > ops.get('storage_warning_share', .8) else 'healthy', f"{st['used_bytes'] / 1e6:.1f} MB of {st['quota_bytes'] / 1e9:.2f} GB", 'jobs')
    bk = L.events('backup', 1)
    add('backup', 'Backups', 'waiting_for_data' if not bk else 'healthy' if now - datetime.fromisoformat(bk[0]['recorded_at']) < timedelta(hours=ops.get('backup_max_age_hours', 36)) else 'degraded',
        f"Last verified backup {bk[0]['recorded_at'][:16] if bk else 'never'}", 'jobs', essential=False)
    add('retraining', 'Retraining', 'paused' if retraining.paused() else 'healthy',
        'Paused by an operator' if retraining.paused() else 'Active', 'experiments', essential=False)
    essential_down = [c for c in comps if c['essential'] and c['status'] == 'unavailable']
    overall = 'unavailable' if essential_down else 'degraded' if any(c['status'] == 'degraded' for c in comps) else 'healthy'
    return {'overall': overall, 'components': comps, 'checked_at': _iso(now),
            'note': 'Optional providers never make the platform unavailable; essential components are the API, worker, queue, data and artifacts.'}


def reliability(now=None):
    """Measured operating reliability since the first recorded job, against configurable targets."""
    from api.ml import jobs
    now = _now(now)
    targets = ops_config().get('targets', {})
    with jobs.connect() as c:
        rows = [dict(r) for r in c.execute('SELECT kind,state,source,created_at,started_at,finished_at,attempts FROM jobs')]
        recovered = c.execute("SELECT count(DISTINCT job_id) FROM job_events WHERE message LIKE 'Worker lost%'").fetchone()[0]
    if not rows:
        return {'observation': None, 'sufficient': False, 'metrics': {}, 'targets': targets}
    start = min(r['created_at'] for r in rows)
    days = (now.timestamp() - start) / 86400
    sched = [r for r in rows if r['source'] == 'schedule' and r['state'] in ('completed', 'failed', 'interrupted', 'cancelled')]
    delays = sorted(r['started_at'] - r['created_at'] for r in rows if r['started_at'])
    durations = sorted(r['finished_at'] - r['started_at'] for r in rows if r['started_at'] and r['finished_at'] and r['state'] == 'completed')
    agent_ok = len(L.events('agent_proposals', 1000)) + len(L.events('agent_recipes', 1000))
    agent_bad = len(L.events('agent_unavailable', 1000)) + len(L.events('agent_recipe_failure', 1000))
    from api.ml import factor_serving
    inf = factor_serving.inference_log(1000)
    p = lambda xs, q: round(xs[min(len(xs) - 1, int(q * len(xs)))], 1) if xs else None
    metrics = {
        'scheduled_success_rate': {'value': round(sum(r['state'] == 'completed' for r in sched) / len(sched), 3) if sched else None, 'n': len(sched)},
        'queue_delay_seconds_p50': {'value': p(delays, .5), 'n': len(delays)}, 'queue_delay_seconds_p95': {'value': p(delays, .95), 'n': len(delays)},
        'job_duration_seconds_p50': {'value': p(durations, .5), 'n': len(durations)},
        'recovered_jobs': {'value': recovered, 'n': len(rows)},
        'provider_availability': {'value': round(agent_ok / (agent_ok + agent_bad), 3) if agent_ok + agent_bad else None, 'n': agent_ok + agent_bad},
        'inference_fallback_rate': {'value': round(sum(1 for i in inf if i.get('fallback')) / len(inf), 3) if inf else None, 'n': len(inf)},
        'backup_verified': {'value': len(L.events('backup', 1000)), 'n': None},
    }
    min_days, min_n = targets.get('minimum_observation_days', 30), targets.get('minimum_scheduled_runs', 20)
    for k, m in metrics.items():
        t = targets.get(k)
        m['target'] = t
        m['meets_target'] = None if t is None or m['value'] is None else (m['value'] >= t if k in ('scheduled_success_rate', 'provider_availability') else m['value'] <= t)
    return {'observation': {'from': jobs.iso(start), 'to': _iso(now), 'days': round(days, 2)}, 'metrics': metrics, 'targets': targets,
            'sufficient': days >= min_days and len(sched) >= min_n,
            'note': f'Reliability is judged only after at least {min_days} days and {min_n} scheduled runs; shorter windows are reported as insufficient evidence.'}


def job_receipts(config, progress, job):
    """Archive every research input as received (first receipts and revisions), independent of research runs."""
    from api.ml import data_contracts
    from api.ml.factor_discovery import load_series
    progress('loading', .2, 'Reading archived inputs')
    _, series = load_series()
    progress('recording', .5, f'Recording receipts for {len(series)} series')
    out = data_contracts.record(series, 'receipts:' + job['id'])
    older = []
    try:                                    # inputs collected from a last-good copy because their refresh failed
        from api.ml import online
        for name, rec in online.read().get('sources', {}).items():
            if online.CONTRACTS.get(name, {}).get('cache') in RECEIPT_INPUT_CACHES and rec.get('status') == 'last_good_retained':
                older.append({'source': name, 'last_success': rec.get('last_success'), 'reason': rec.get('error')})
    except Exception:                       # noqa: BLE001 — the receipts themselves are already recorded
        older = []
    reasons = ([f"{len(out['quality_failures'])} series failed their quality contract"] if out['quality_failures'] else []) + \
        [f"{o['source']} served from its last good copy ({o.get('reason') or 'refresh failed'})" for o in older]
    return {'series': len(series), 'digest': out['digest'], 'quality_failures': len(out['quality_failures']),
            'older_inputs': older,
            # a receipt built on any degraded input says so (it is still recorded: the archive keeps what was seen)
            'status': 'degraded' if reasons else 'ok', 'degraded_reasons': reasons,
            'new_receipts': sum(c['receipts']['new'] for c in out['contracts'].values()),
            'revisions': sum(c['receipts']['revisions'] for c in out['contracts'].values())}
