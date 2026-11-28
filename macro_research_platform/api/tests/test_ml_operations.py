"""Operations round: schedule reliability (slots, bounded catch-up, missed slots, retries, restart dedupe), in-app
incidents, unified status, reliability measurements, the backup and receipt jobs, task readiness, rejection diagnosis
and prospective reference forecasts. Every test runs against an isolated research root; nothing touches live state."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from api.ml import research_ledger as L

DAILY = {'ml_backup': {'kind': 'ml_backup', 'cadence': 'daily', 'hour': 3, 'minute': 45, 'catch_up_hours': 20,
                       'retries': 2, 'backoff_minutes': 60, 'label': 'Daily ML backup'}}


@pytest.fixture
def root(tmp_path, monkeypatch):
    from api.ml import factor_serving, operations
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    monkeypatch.setenv('ML_RESEARCH_ROOT', str(tmp_path))
    monkeypatch.setattr(operations, 'SCHEDULES', dict(DAILY))
    factor_serving._cache.update(at=0.0, pointers={})
    yield tmp_path
    factor_serving._cache.update(at=0.0, pointers={})


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def jobs_for(prefix):
    from api.ml import jobs
    with jobs.connect() as c:
        return [dict(r) for r in c.execute('SELECT id, idempotency_key, state, source FROM jobs WHERE idempotency_key LIKE ? ORDER BY created_at',
                                           (prefix + '%',))]


def slots():
    from api.ml import operations
    with operations.connect() as c:
        return [dict(r) for r in c.execute('SELECT * FROM slots ORDER BY recorded_at, attempt')]


def fail(job_id, finished):
    from api.ml import jobs
    with jobs.connect() as c:
        c.execute("UPDATE jobs SET state='failed', finished_at=?, error='boom' WHERE id=?", (finished.timestamp(), job_id))


# ── schedules ─────────────────────────────────────────────────────────────────
def test_slot_identity_is_utc_and_matches_legacy_keys():
    from api.ml import operations
    s = operations.SCHEDULES
    assert operations.last_due(s['factor_shadow'], utc(2026, 11, 13, 8, 0))[1] == '2026-11-12'
    assert operations.last_due(s['factor_shadow'], utc(2026, 11, 13, 8, 30))[1] == '2026-11-13'
    assert operations.last_due(s['factor_discovery'], utc(2026, 11, 2, 0, 0))[1] == '2026-10'
    assert operations.last_due(s['factor_discovery'], utc(2026, 1, 2))[1] == '2025-12'
    assert operations.last_due(s['artifact_verify'], utc(2026, 11, 13, 12))[1] == '2026-W45'  # Sunday 8 Nov
    assert operations.next_due(s['factor_discovery'], utc(2026, 12, 5)) == utc(2027, 1, 3, 7, 30)
    assert operations.slot_key('factor_shadow', '2026-11-13') == 'factor_shadow:2026-11-13'
    assert operations.slot_key('ml_backup', '2026-11-13', 3) == 'ml_backup:2026-11-13:retry2'


def test_due_slot_is_submitted_once_even_across_restarts(root):
    from api.ml import operations
    t = utc(2026, 11, 13, 3, 46)
    assert operations.tick(t)[0]['decision'] == 'submitted'
    # A restarted API re-runs reconciliation from persisted state: no second job for the same slot.
    assert operations.tick(t + timedelta(minutes=1))[0]['decision'] == 'already_handled'
    assert operations.tick(t + timedelta(hours=3))[0]['decision'] == 'already_handled'
    runs = jobs_for('ml_backup:')
    assert [(r['idempotency_key'], r['source']) for r in runs] == [('ml_backup:2026-11-13', 'schedule')]
    assert [s['state'] for s in slots()] == ['submitted']


def test_late_slot_inside_window_is_caught_up_and_labelled(root):
    from api.ml import operations
    out = operations.tick(utc(2026, 11, 13, 9, 45))
    assert out[0]['decision'] == 'catch_up' and 'after it was due' in out[0]['reason']
    assert len(jobs_for('ml_backup:')) == 1


def test_slot_outside_window_is_recorded_missed_and_never_run_late(root):
    from api.ml import operations
    t = utc(2026, 11, 14, 0, 30)  # 20.75 h after the 13 Nov 03:45 slot, before the next one
    for k in range(3):
        assert operations.tick(t + timedelta(minutes=k))[0]['decision'] == 'missed'
    assert jobs_for('ml_backup:') == []
    assert [(s['slot'], s['state']) for s in slots()] == [('2026-11-13', 'missed')]  # recorded once
    assert operations.schedule_status(t)[0]['missed'] == 1
    # The next slot is a fresh decision, not a backlog of the missed one.
    assert operations.tick(utc(2026, 11, 14, 3, 50))[0]['decision'] == 'submitted'
    assert [r['idempotency_key'] for r in jobs_for('ml_backup:')] == ['ml_backup:2026-11-14']


def test_failed_slot_retries_with_backoff_up_to_the_limit(root):
    from api.ml import operations
    t = utc(2026, 11, 13, 3, 46)
    first = operations.tick(t)[0]['job']
    fail(first, t + timedelta(minutes=5))
    assert operations.tick(t + timedelta(minutes=30))[0]['decision'] == 'backoff'
    retry = operations.tick(t + timedelta(minutes=70))[0]
    assert retry['decision'] == 'retry' and retry['job'] != first
    fail(retry['job'], t + timedelta(minutes=75))
    assert operations.tick(t + timedelta(minutes=120))[0]['decision'] == 'backoff'  # 2 × 60 min after the second failure
    second = operations.tick(t + timedelta(minutes=200))[0]
    assert second['decision'] == 'retry'
    fail(second['job'], t + timedelta(minutes=205))
    assert operations.tick(t + timedelta(hours=8))[0]['decision'] == 'retry_limit'
    assert operations.tick(t + timedelta(hours=9))[0]['decision'] == 'retry_limit'
    keys = [r['idempotency_key'] for r in jobs_for('ml_backup:')]
    assert keys == ['ml_backup:2026-11-13', 'ml_backup:2026-11-13:retry1', 'ml_backup:2026-11-13:retry2']
    assert [s['state'] for s in slots()].count('retry_limit') == 1


# ── incidents ─────────────────────────────────────────────────────────────────
def test_incidents_dedupe_auto_resolve_reopen_and_keep_an_append_only_history(root, monkeypatch):
    from api.ml import operations
    active = [('worker_failing:x', 'jobs', 'critical', 'x failing', {'failures_24h': 3}, ['x'], 'Open the log.', 'jobs')]
    monkeypatch.setattr(operations, '_conditions', lambda now: list(active))
    t = utc(2026, 11, 13, 10)
    operations.evaluate_incidents(t)
    operations.evaluate_incidents(t + timedelta(hours=1))
    [i] = operations.incidents()
    assert (i['state'], i['occurrences'], i['first_seen'], i['last_seen']) == ('open', 1, t.isoformat(), (t + timedelta(hours=1)).isoformat())
    assert i['evidence'] == {'failures_24h': 3} and i['affected'] == ['x'] and i['severity'] == 'critical'
    assert operations.act_incident('worker_failing:x', 'acknowledge', 'pm')['state'] == 'acknowledged'
    active.clear()
    operations.evaluate_incidents(t + timedelta(hours=2))
    [i] = operations.incidents()
    assert i['state'] == 'resolved' and i['resolved_by'] == 'system'
    with pytest.raises(ValueError):
        operations.act_incident('worker_failing:x', 'resolve', 'pm')
    active.append(('worker_failing:x', 'jobs', 'critical', 'x failing', {}, ['x'], 'Open the log.', 'jobs'))
    operations.evaluate_incidents(t + timedelta(hours=3))
    [i] = operations.incidents()
    assert (i['state'], i['occurrences']) == ('open', 2)
    assert operations.act_incident('worker_failing:x', 'resolve', 'risk', 'fixed the worker')['resolution'] == 'fixed the worker'
    with pytest.raises(LookupError):
        operations.act_incident('nope', 'acknowledge', 'pm')
    with pytest.raises(ValueError):
        operations.act_incident('worker_failing:x', 'delete', 'pm')
    with operations.connect() as c:
        events = [r['event'] for r in c.execute('SELECT event FROM incident_events ORDER BY id')]
        assert events == ['opened', 'acknowledge', 'auto_resolved', 'reopened', 'resolve']
        with pytest.raises(sqlite3.DatabaseError):
            c.execute("UPDATE incident_events SET event='x'")


def test_real_conditions_on_an_empty_root_are_waiting_not_alarming(root):
    from api.ml import operations
    keys = {k[0] for k in operations._conditions(utc(2026, 11, 13, 10))}
    assert {'data_contract_missing', 'verification_overdue', 'backup_overdue'} <= keys
    assert not any(k.startswith(('worker_failing', 'serving_fallback', 'artifact_corruption', 'provider')) for k in keys)


def test_missed_schedules_and_repeated_failures_raise_incidents(root):
    from api.ml import jobs, operations
    operations.tick(utc(2026, 11, 14, 0, 30))  # missed
    now = utc(2026, 11, 14, 1)  # fixed, so the 7-day missed-run window never ages past the slot above
    for k in range(3):
        j = jobs.submit('ml_backup', 'pm', {}, idempotency_key=f'manual-{k}')['job']['id']
        fail(j, now - timedelta(minutes=k))
    keys = {k[0]: k for k in operations._conditions(now)}
    assert 'worker_failing:ml_backup' in keys and keys['worker_failing:ml_backup'][2] == 'critical'
    assert 'schedule_missed:ml_backup' in keys


# ── status and reliability ────────────────────────────────────────────────────
def test_status_uses_explicit_categories_and_optional_components_never_take_it_down(root, monkeypatch):
    from api.ml import operations
    st = operations.status(utc(2026, 11, 13, 10))
    by = {c['key']: c for c in st['components']}
    assert all(c['status'] in operations.STATUSES for c in st['components'])
    assert by['provider']['essential'] is False and by['backup']['essential'] is False
    assert by['data']['status'] == 'waiting_for_data' and by['backup']['status'] == 'waiting_for_data'
    assert st['overall'] == ('unavailable' if by['worker']['status'] == 'unavailable' else st['overall'])
    L.append('agent_unavailable', 'x', {'reason': 'no key'})
    by = {c['key']: c for c in operations.status(utc(2026, 11, 13, 10))['components']}
    assert by['provider']['status'] == 'degraded'
    from api.ml import retraining
    monkeypatch.setattr(retraining, 'paused', lambda: True)
    by = {c['key']: c for c in operations.status(utc(2026, 11, 13, 10))['components']}
    assert by['retraining']['status'] == 'paused'


def test_reliability_reports_an_observation_period_and_insufficient_evidence(root):
    from api.ml import operations
    assert operations.reliability()['observation'] is None
    t = datetime.now(timezone.utc).replace(hour=3, minute=46, second=0, microsecond=0)
    if t > datetime.now(timezone.utc):
        t -= timedelta(days=1)
    operations.tick(t)
    r = operations.reliability()
    assert r['observation']['days'] < 1 and r['sufficient'] is False
    assert r['metrics']['scheduled_success_rate'] == {'value': None, 'n': 0, 'target': .95, 'meets_target': None}
    assert 'insufficient' in r['note']


# ── backup and receipt jobs ───────────────────────────────────────────────────
def test_backup_job_verifies_prunes_and_records_evidence(root, tmp_path_factory, monkeypatch):
    from api.core import app_db
    from api.ml import backup, operations
    dest = tmp_path_factory.mktemp('backups')
    monkeypatch.setattr(backup, 'DEFAULT_DEST', dest)
    monkeypatch.setattr(app_db, 'app_db_path', lambda: str(root / 'absent.db'))
    with sqlite3.connect(root / 'evaluation.sqlite') as c:
        c.execute('CREATE TABLE t (x)'); c.execute('INSERT INTO t VALUES (1)')
    for d in (1, 2, 3):
        backup.create(dest, now=utc(2026, 11, d))
    out = backup.job_backup({'keep': 2}, lambda *a: None, {'id': 'j1'})
    assert out['verified'] and len(out['pruned']) == 2
    assert sorted(p.name for p in dest.iterdir()) == ['20261103T000000Z', out['path'].rsplit('/', 1)[1]]
    [ev] = L.events('backup', 5)
    assert ev['verified'] is True
    assert 'backup_overdue' not in {k[0] for k in operations._conditions(datetime.now(timezone.utc))}
    made = dest / out['path'].rsplit('/', 1)[1]
    assert 'credentials' in (made / 'manifest.json').read_text()  # stated as excluded
    assert not [p for p in made.rglob('*') if p.name in ('.env', 'auth.db', 'macro_terminal.db')]


def test_receipt_job_records_vintages_and_a_retry_reuses_its_contract(root, monkeypatch):
    from api.ml import factor_discovery, operations
    series = {'x': {'2026-08': 1.0, '2026-09': 1.1, '2026-10': 1.2}}
    monkeypatch.setattr(factor_discovery, 'load_series', lambda: (None, series))
    a = operations.job_receipts({}, lambda *a: None, {'id': 'r1'})
    assert a['series'] == 1 and a['new_receipts'] == 3
    b = operations.job_receipts({}, lambda *a: None, {'id': 'r1'})
    assert b['digest'] == a['digest'] and b['new_receipts'] == 0
    [ev] = L.events('data_contract', 5)
    assert ev['identity'] == 'receipts:r1'


# ── readiness, diagnosis, reference forecasts ─────────────────────────────────
def test_task_readiness_blocks_production_without_recorded_vintages(root, monkeypatch):
    from api.ml import data_contracts
    out = data_contracts.task_readiness()
    assert out['tasks']
    for t in out['tasks']:
        assert set(t['supports']) == {'development', 'shadow', 'production'}
        levels = ['development', 'shadow', 'production']
        for i, level in enumerate(levels):  # an unsupported level is explained at that level or a lower one
            if not t['supports'][level]:
                blockers = [b for lv in levels[:i + 1] for b in t['blocking'][lv]]
                assert blockers and all(b['reason'] and b['action'] for b in blockers)
        assert t['supports']['development'] is False  # nothing has been judged in an empty archive


def test_diagnosis_names_category_evidence_action_and_whether_time_resolves_it():
    from api.ml import candidate_report
    req = lambda key, status, reason='r': {'key': key, 'label': key.title(), 'status': status, 'reason': reason, 'evidence': {}}
    reqs = [req('screening', 'failed', 'adjusted p 0.29'), req('calibration', 'failed', 'slope 0.4'), req('bundle', 'passed'),
            req('incumbent_cohort', 'insufficient', 'no on-time incumbent rows'), req('coverage', 'insufficient')]
    comparison = {'exclusions': {'incumbent': {'missing_target_version': 90}}}
    hist = {'status': 'rejected', 'discovery_gain': .01, 'recent_48m_gain': .01, 'p_value': .01, 'adjusted_p': .29}
    by = {d['requirement']: d for d in candidate_report.diagnose(reqs, hist, comparison, 0, .05)}
    assert 'bundle' not in by
    assert by['screening']['category'] == 'multiple-testing rejection' and by['screening']['time_resolvable'] is False
    assert 'not more searching' in by['screening']['next_action']
    assert (by['calibration']['category'], by['calibration']['time_resolvable']) == ('calibration failure', False)
    assert (by['incumbent_cohort']['category'], by['incumbent_cohort']['time_resolvable']) == ('missing incumbent forecasts', True)
    assert all(d['evidence'] and d['next_action'] and d['policy'] for d in by.values())
    by = {d['requirement']: d for d in candidate_report.diagnose(reqs, {'status': 'insufficient evidence'}, {}, 4, .05)}
    assert (by['screening']['category'], by['screening']['time_resolvable']) == ('insufficient observations', True)
    assert by['coverage']['category'] == 'restricted campaign evidence' and '4 matured outcomes' in by['coverage']['next_action']
    worse = {'status': 'rejected', 'discovery_gain': -.01, 'recent_48m_gain': .01}
    assert candidate_report.diagnose([req('screening', 'failed')], worse)[0]['category'] == 'poor predictive evidence'


def test_reference_base_rate_forecast_is_logged_with_pairing_metadata_and_never_eligible(tmp_path, monkeypatch):
    from api.core import app_db
    from api.ml import engine
    monkeypatch.setattr(app_db, 'app_db_path', lambda: str(tmp_path / 'app.db'))
    monkeypatch.setattr(engine, '_ready', set())
    engine.log_forecast('recession_12m', 'base_rate', '2026-11', .14, artifact='reference:recession_12m:base_rate:2026-11:n400', info_cutoff='2026-10')
    engine.log_forecast('recession_12m', 'base_rate', '2026-11', .99, artifact='x', info_cutoff='2026-10')  # same month: first is frozen
    with engine._conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM ml_forecasts WHERE model='base_rate'")]
    assert len(rows) == 1 and rows[0]['probability'] == .14 and rows[0]['target_version'] and rows[0]['info_cutoff'] == '2026-10'
    assert 'base_rate' not in engine.CANDIDATES


def test_only_the_application_supervisor_reconciles_schedules(root, monkeypatch):
    from api.ml import jobs, operations
    calls = []
    monkeypatch.setattr(operations, 'tick', lambda *a, **k: calls.append('tick') or [])
    monkeypatch.setattr(operations, 'evaluate_incidents', lambda *a, **k: calls.append('incidents') or [])
    jobs.Supervisor(max_running=0).tick()
    assert calls == []
    jobs.Supervisor(max_running=0, schedules=True).tick()
    assert calls == ['tick', 'incidents']


RECEIPTS = {'data_receipts': {'kind': 'data_receipts', 'cadence': 'daily', 'hour': 6, 'minute': 45, 'catch_up_hours': 18,
                              'retries': 2, 'backoff_minutes': 60, 'label': 'Daily receipt collection'}}


def _online_state(monkeypatch, sources, enabled=True):
    from api.ml import online
    monkeypatch.setattr(online, 'read', lambda: {'sources': sources})
    monkeypatch.setattr(online, 'status', lambda: {'enabled': enabled})


def test_receipts_wait_for_due_inputs_then_run(root, monkeypatch):
    from api.ml import online, operations
    monkeypatch.setattr(operations, 'SCHEDULES', dict(RECEIPTS))
    t = utc(2026, 11, 14, 6, 56)                                  # a start-up catch-up, inputs last refreshed yesterday
    stale = {n: {'last_attempt': (t - timedelta(hours=20)).timestamp()} for n in online.CONTRACTS}
    _online_state(monkeypatch, stale)
    out = operations.tick(t)[0]
    assert out['decision'] == 'waiting_for_inputs' and 'macro_features' in out['reason']
    assert jobs_for('data_receipts:') == [] and slots() == []          # nothing submitted or recorded yet
    fresh = {n: {'last_attempt': (t + timedelta(minutes=5)).timestamp()} for n in online.CONTRACTS}
    _online_state(monkeypatch, fresh)
    assert operations.tick(t + timedelta(minutes=6))[0]['decision'] == 'catch_up'
    assert len(jobs_for('data_receipts:')) == 1


def test_a_failing_provider_in_backoff_does_not_hold_receipts(root, monkeypatch):
    from api.ml import online, operations
    monkeypatch.setattr(operations, 'SCHEDULES', dict(RECEIPTS))
    t = utc(2026, 11, 14, 6, 46)
    src = {n: {'last_attempt': (t - timedelta(minutes=30)).timestamp(), 'backoff_seconds': 3600 * 4} for n in online.CONTRACTS}
    _online_state(monkeypatch, src)
    assert operations.tick(t)[0]['decision'] == 'submitted'


def test_receipts_never_wait_into_the_end_of_their_catch_up_window(root, monkeypatch):
    from api.ml import online, operations
    monkeypatch.setattr(operations, 'SCHEDULES', dict(RECEIPTS))
    t = utc(2026, 11, 15, 0, 15)                                  # 17.5 h after due, window 18 h
    _online_state(monkeypatch, {})                                # everything due
    assert operations.tick(t)[0]['decision'] == 'catch_up'


def test_receipts_do_not_wait_when_online_refresh_is_disabled(root, monkeypatch):
    from api.ml import operations
    monkeypatch.setattr(operations, 'SCHEDULES', dict(RECEIPTS))
    _online_state(monkeypatch, {}, enabled=False)
    assert operations.tick(utc(2026, 11, 14, 6, 46))[0]['decision'] == 'submitted'


def test_receipts_wait_for_a_refresh_in_flight_but_not_a_crashed_one(root, monkeypatch):
    from api.ml import online, operations
    monkeypatch.setattr(operations, 'SCHEDULES', dict(RECEIPTS))
    t = utc(2026, 11, 14, 6, 50)
    fresh = {n: {'last_attempt': (t - timedelta(minutes=10)).timestamp()} for n in online.CONTRACTS}
    _online_state(monkeypatch, {**fresh, 'context_features': {'last_attempt': (t - timedelta(minutes=2)).timestamp(), 'status': 'refreshing'}})
    assert operations.tick(t)[0]['decision'] == 'waiting_for_inputs'
    _online_state(monkeypatch, {**fresh, 'context_features': {'last_attempt': (t - timedelta(minutes=30)).timestamp(), 'status': 'refreshing'}})
    assert operations.tick(t)[0]['decision'] == 'submitted'


def test_a_receipt_wait_is_recorded_with_its_start_inputs_and_deadline_then_resolved(root, monkeypatch):
    from api.ml import online, operations
    monkeypatch.setattr(operations, 'SCHEDULES', dict(RECEIPTS))
    t = utc(2026, 11, 14, 6, 50)
    _online_state(monkeypatch, {})
    operations.tick(t)
    operations.tick(t + timedelta(minutes=2))
    w = next(s for s in operations.schedule_status(t + timedelta(minutes=3)) if s['id'] == 'data_receipts')['waiting']
    assert w['since'] == '2026-11-14T06:50:00+00:00'                         # first start kept across ticks
    assert w['latest_permitted'] == '2026-11-14T23:45:00+00:00'              # 06:45 due + 18 h window − 1 h guard
    assert 'macro_features' in w['pending'] and w['resolved_at'] is None
    _online_state(monkeypatch, {n: {'last_attempt': (t + timedelta(minutes=5)).timestamp()} for n in online.CONTRACTS})
    operations.tick(t + timedelta(minutes=6))
    w = next(s for s in operations.schedule_status(t + timedelta(minutes=7)) if s['id'] == 'data_receipts')['waiting']
    assert w['resolved_at'] and w['resolution'] == 'inputs refreshed'


@pytest.mark.parametrize('state,result,outcome', [
    ('completed', {'new_receipts': 3, 'revisions': 0, 'quality_failures': 0}, 'new_data'),
    ('completed', {'new_receipts': 0, 'revisions': 0, 'quality_failures': 0}, 'unchanged'),
    ('completed', {'new_receipts': 0, 'revisions': 0, 'quality_failures': 2}, 'unchanged'),     # quality flags ≠ partial
    ('completed', {'new_receipts': 5, 'quality_failures': 0, 'older_inputs': [{'source': 'macro_features'}]}, 'partial'),
    ('failed', None, 'failed')])
def test_collection_outcomes_are_classified_from_the_recorded_result(state, result, outcome):
    import json
    from api.ml import operations
    o = operations.collection_outcome({'id': 'j1', 'state': state, 'created_at': 1794600000.0, 'finished_at': 1794600010.0,
                                       'result': json.dumps(result) if result is not None else None, 'error': 'boom' if state == 'failed' else None})
    assert o['outcome'] == outcome and o['label']
