"""Native task fits run only in the durable `native_fit` job and publish atomically; the API only reads.

Every test uses an isolated research root and a scratch app database; `compute` is replaced by a stub that records
whether it was called, so a test fails loudly if any read path fits a model."""
import sqlite3
import threading
import time
from datetime import datetime, timezone

import pytest

from api.ml import research_ledger as L


def result(task, p=.2, month=None, cutoff='2026-09'):
    return {'available': True, 'task': task, 'title': task, 'month': month or datetime.now(timezone.utc).strftime('%Y-%m'),
            'as_of_inputs': cutoff, 'signal': {'probability': p, 'model': 'champion', 'skill_vs_base_rate': .1, 'useful': True},
            'models': {'champion': {'name': 'Logistic', 'probability': p, 'record': {'skill_vs_base_rate': .1}},
                       'network': {'name': 'Net', 'probability': p + .1, 'record': {'skill_vs_base_rate': .2}}},
            'network': {'probability': p + .1, 'range': [p, p + .2]}, 'champion': {'probability': p},
            'promotion': {'promoted': None, 'eligible': True, 'eligible_models': ['network'], 'status': 'x'},
            'data_checks': {'ok': True, 'flags': []}, 'positive_share': .15, 'backtest': {},
            'forecast_issue': {'month': month, 'issued_at': '2026-11-13T10:00:00+00:00', 'info_cutoff': cutoff}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    from api.core import app_db
    from api.ml import autonomous, engine, factor_serving, native_results as NR
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    monkeypatch.setenv('ML_RESEARCH_ROOT', str(tmp_path))
    monkeypatch.setattr(app_db, 'app_db_path', lambda: str(tmp_path / 'app.db'))
    monkeypatch.setattr(engine, '_ready', set())
    monkeypatch.setattr(autonomous, 'served', lambda task: None)
    factor_serving._cache.update(at=0.0, pointers={})
    calls = []
    monkeypatch.setattr(engine, 'compute', lambda task: calls.append(task.name) or result(task.name))
    from api.ml import deep
    monkeypatch.setattr(deep, 'peek', lambda start=False: None)
    NR._read_cache.clear()
    yield {'calls': calls, 'root': tmp_path}
    factor_serving._cache.update(at=0.0, pointers={})


def publish(name, gen, p=.2, month=None, job='j'):
    from api.ml import engine, native_results as NR
    return NR.publish(name, result(name, p, month), job_id=job, generation=gen, compat=NR.compatibility(engine.TASKS[name]))


def jobs_of(kind='native_fit'):
    from api.ml import jobs
    return jobs.list_jobs(50, kind=kind)


# ── reads never fit ───────────────────────────────────────────────────────────
def test_read_paths_never_fit_and_cold_start_queues_one_durable_job(world):
    from api.ml import engine
    out = engine.request('recession_12m')
    assert out['available'] is False and out['training'] is True and out['state'] == 'none'
    assert 'queued' in out['reason']
    for _ in range(5):
        engine.request('recession_12m'); engine.request('oil_up_3m')
    engine.summary(); engine.cached('recession_12m'); engine.history('recession_12m'); engine.registry()
    assert world['calls'] == []                                  # nothing fitted in this process
    [job] = jobs_of()
    assert job['state'] == 'queued' and job['source'] == 'request'
    rows = {t['task']: t for t in engine.summary()}
    assert rows['recession_12m']['ready'] is False and rows['recession_12m']['queued'] is True


def test_warm_start_serves_published_results_without_queueing(world):
    from api.ml import engine
    for name in engine.TASKS:
        publish(name, 1.0)
    d = engine.request('recession_12m')
    assert d['available'] and d['freshness']['state'] == 'fresh' and d['freshness']['info_cutoff'] == '2026-09'
    assert jobs_of() == [] and world['calls'] == []
    assert engine.run_all()['job'] is None                       # scheduled warm-up: nothing to refit


def test_stale_result_is_served_labelled_and_a_refit_is_queued(world):
    from api.ml import engine
    publish('recession_12m', 1.0, month='2026-01')
    d = engine.request('recession_12m')
    assert d['available'] and d['freshness']['state'] == 'stale' and d['month'] == '2026-01'
    assert d['fit']['state'] == 'queued'
    assert [t for t in engine.summary() if t['task'] == 'recession_12m'][0]['state'] == 'stale'


def test_incompatible_result_is_never_served(world, monkeypatch):
    from api.ml import engine, native_results as NR
    publish('recession_12m', 1.0)
    monkeypatch.setattr(NR, 'compatibility', lambda task: 'definitions-changed')
    assert engine.cached('recession_12m') is None
    d = engine.request('recession_12m')
    assert d['available'] is False and d['state'] == 'incompatible' and 'definitions changed' in d['reason']


# ── publication ───────────────────────────────────────────────────────────────
def test_publication_is_atomic_and_a_stale_worker_cannot_overwrite_a_newer_result(world):
    from api.ml import engine, native_results as NR
    assert publish('recession_12m', 2.0, p=.3, job='new')['outcome'] == 'published'
    late = publish('recession_12m', 1.0, p=.9, job='old')
    assert late['outcome'] == 'rejected' and 'newer fit' in late['reason']
    assert engine.cached('recession_12m')['signal']['probability'] == .3
    assert NR.pointer('recession_12m')['job_id'] == 'new'
    outcomes = [(r['job_id'], r['outcome']) for r in NR.publications()]
    assert outcomes == [('old', 'rejected'), ('new', 'published')]
    with NR.connect() as c, pytest.raises(sqlite3.DatabaseError):
        c.execute("UPDATE publications SET outcome='published'")
    # no temporary files are left behind; payloads are content addressed
    assert not list((world['root'] / 'native_results').glob('.*tmp'))


def test_failed_and_cancelled_fits_keep_the_last_valid_result(world, monkeypatch):
    from api.ml import engine, jobs
    publish('recession_12m', 1.0, p=.25)
    monkeypatch.setattr(engine, 'compute', lambda task: (_ for _ in ()).throw(RuntimeError('provider down')))
    with pytest.raises(RuntimeError):
        engine.job_native_fit({'tasks': 'recession_12m'}, lambda *a: None, {'id': 'f1', 'created_at': 5.0})
    assert engine.cached('recession_12m')['signal']['probability'] == .25

    def cancelled(*a):
        raise jobs.Cancelled('Cancellation requested')
    monkeypatch.setattr(engine, 'compute', lambda task: result(task.name, .8))
    with pytest.raises(jobs.Cancelled):
        engine.job_native_fit({'tasks': 'recession_12m'}, cancelled, {'id': 'c1', 'created_at': 6.0})
    assert engine.cached('recession_12m')['signal']['probability'] == .25


def test_failed_fit_is_visible_and_reads_do_not_resubmit_it(world):
    from api.ml import engine, jobs
    engine.request('recession_12m')
    [job] = jobs_of()
    with jobs.connect() as c:
        c.execute("UPDATE jobs SET state='failed', error='RuntimeError: provider down', finished_at=? WHERE id=?", (time.time(), job['id']))
    d = engine.request('recession_12m')
    assert d['available'] is False and d['fit']['state'] == 'failed' and 'provider down' in d['reason']
    assert len(jobs_of()) == 1                                   # no retry storm from page reads


def _end(job_id, state):
    from api.ml import jobs
    with jobs.connect() as c:
        c.execute('UPDATE jobs SET state=?, finished_at=? WHERE id=?', (state, time.time(), job_id))


def test_interrupted_automatic_fit_is_retried_for_unfinished_tasks_a_bounded_number_of_times(world):
    from api.ml import engine
    first = engine.ensure_fit('scheduler', 'schedule')['job']
    publish('recession_12m', 1.0, job=first['id'])                 # the interrupted run had published one task
    _end(first['id'], 'interrupted')
    retry = engine.ensure_fit('scheduler', 'schedule')
    assert retry['created'] and retry['job']['id'] != first['id']
    assert retry['job']['idempotency_key'] == first['idempotency_key'] + ':after:' + first['id']
    assert 'recession_12m' not in retry['job']['config']['tasks'] and 'yields_up_3m' in retry['job']['config']['tasks']
    assert engine.ensure_fit('scheduler', 'schedule')['job']['id'] == retry['job']['id']   # same slot while it runs
    ids = {first['id'], retry['job']['id']}
    last = retry['job']
    for _ in range(engine.AUTO_FIT_RETRIES):
        _end(last['id'], 'interrupted')
        last = engine.ensure_fit('scheduler', 'schedule')['job']
        ids.add(last['id'])
    assert len(ids) == 1 + engine.AUTO_FIT_RETRIES and last['state'] == 'interrupted'       # then it stops


def test_a_later_attempt_of_the_same_job_skips_tasks_it_already_published(world):
    from api.ml import engine
    job = {'id': 'jobA', 'created_at': 5.0}
    publish('recession_12m', 5.0, job='jobA')                       # attempt 1 published this before its worker was lost
    publish('spx_drawdown_6m', 4.0, job='older')                    # fresh, but from another job: refitted
    out = engine.job_native_fit({'tasks': 'recession_12m,spx_drawdown_6m'}, lambda *a: None, job)
    assert world['calls'] == ['spx_drawdown_6m']
    assert out['tasks'][0]['resumed'] is True and out['published'] == 2


def test_completed_fit_with_tasks_still_not_fresh_does_not_block_the_month(world):
    from api.ml import engine
    first = engine.ensure_fit('scheduler', 'schedule')['job']
    publish('recession_12m', 1.0, job=first['id'])
    _end(first['id'], 'completed')                                  # finished, but only one task is fresh
    again = engine.ensure_fit('scheduler', 'schedule')
    assert again['created'] and 'recession_12m' not in again['job']['config']['tasks']
    for n in engine.TASKS:
        publish(n, 2.0, job=again['job']['id'])
    _end(again['job']['id'], 'completed')                           # everything fresh: the slot is done
    assert engine.ensure_fit('scheduler', 'schedule')['created'] is False


def test_a_fit_fingerprints_every_task_before_fitting_any(world, monkeypatch):
    from api.ml import engine, native_results as NR
    seen = []
    monkeypatch.setattr(NR, 'compatibility', lambda task: seen.append(task.name) or 'c')
    monkeypatch.setattr(engine, 'fit_and_publish', lambda name, *a, **k: (seen.append('fit:' + name), {'task': name, 'outcome': 'published'})[1])
    engine.job_native_fit({'tasks': 'recession_12m,spx_drawdown_6m'}, lambda *a: None, {'id': 'j', 'created_at': 1.0})
    assert seen[:2] == ['recession_12m', 'spx_drawdown_6m'] and seen.index('fit:recession_12m') > 1


def test_failed_automatic_fit_is_not_retried_automatically(world):
    from api.ml import engine
    first = engine.ensure_fit('scheduler', 'schedule')['job']
    _end(first['id'], 'failed')
    again = engine.ensure_fit('scheduler', 'schedule')
    assert again['created'] is False and again['job']['id'] == first['id']


# ── concurrency ───────────────────────────────────────────────────────────────
def test_concurrent_refresh_requests_start_one_fit(world):
    from api.ml import engine
    out, barrier = [], threading.Barrier(8)

    def go():
        barrier.wait()
        out.append(engine.ensure_fit('pm', 'manual', True))
    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({r['job']['id'] for r in out}) == 1 and sum(bool(r['created']) for r in out) == 1
    assert len(jobs_of()) == 1


def test_operator_refresh_after_a_finished_fit_starts_a_new_one(world):
    from api.ml import engine, jobs
    first = engine.ensure_fit('pm', 'manual', True)['job']['id']
    with jobs.connect() as c:
        c.execute("UPDATE jobs SET state='completed', finished_at=? WHERE id=?", (time.time(), first))
    second = engine.ensure_fit('pm', 'manual', True)
    assert second['created'] and second['job']['id'] != first


# ── provenance, forecasts and promotion ───────────────────────────────────────
def test_cached_reads_never_log_forecasts(world):
    from api.ml import engine
    engine._init()
    publish('recession_12m', 1.0)
    with engine._conn() as c:
        before = c.execute('SELECT count(*) FROM ml_forecasts').fetchone()[0]
    for _ in range(20):
        engine.request('recession_12m'); engine.summary(); engine.cached('recession_12m')
    with engine._conn() as c:
        assert c.execute('SELECT count(*) FROM ml_forecasts').fetchone()[0] == before


def test_promotion_applies_without_refitting_and_requires_this_months_fit(world):
    from api.ml import engine
    publish('recession_12m', 1.0, month='2026-01')
    with pytest.raises(LookupError):
        engine.promote('recession_12m', 'pm')                   # stale result: no promotion against it
    publish('recession_12m', 2.0)
    engine.promote('recession_12m', 'pm', 'network')
    d = engine.cached('recession_12m')
    assert d['signal']['model'] == 'network' and d['signal']['probability'] == pytest.approx(.3)
    engine.demote('recession_12m')
    assert engine.cached('recession_12m')['signal']['model'] == 'champion'
    assert world['calls'] == []


def test_worker_handler_fits_each_task_once_and_publishes(world):
    from api.ml import engine, native_results as NR
    out = engine.job_native_fit({'tasks': 'recession_12m,oil_up_3m'}, lambda *a: None, {'id': 'w1', 'created_at': '2026-11-13T18:20:13+00:00'})
    assert world['calls'] == ['recession_12m', 'oil_up_3m'] and out['published'] == 2   # job views carry ISO times
    assert NR.pointer('oil_up_3m')['generation'] == datetime(2026, 11, 13, 18, 20, 13, tzinfo=timezone.utc).timestamp()
    with pytest.raises(ValueError):
        engine.job_native_fit({'tasks': 'nope'}, lambda *a: None, {'id': 'w2', 'created_at': 4.0})


def test_job_config_rejects_unknown_tasks(world):
    from api.ml import jobs
    with pytest.raises(ValueError):
        jobs.submit('native_fit', 'pm', {'tasks': 'recession_12m,rm -rf'})
    assert jobs.spec('native_fit')['group'] == 'native_fit' and jobs.spec('native_fit')['nice'] > 0


def test_reference_forecast_eligibility_follows_the_issue_deadline_and_records_are_never_altered(world):
    from api.ml import engine, forecast_contract as FC
    from api.routers import ml_platform
    engine._init()
    tv = FC.target_version()
    rows = [('recession_12m', 'base_rate', '2026-11', .14, '2026-11-13T17:26:46+00:00', 'reference:a', '2026-10'),   # 13 days in
            ('recession_12m', 'base_rate', '2026-12', .14, '2026-12-01T07:00:05+00:00', 'reference:b', '2026-11'),   # on time
            ('oil_up_3m', 'base_rate', '2026-12', .3, '2026-12-02T07:00:00+00:00', 'reference:c', '2026-12')]        # reads its own month
    with engine._conn() as c:
        for r in rows:
            c.execute('INSERT INTO ml_forecasts (task, model, month, probability, logged_at, target_version, artifact, info_cutoff) '
                      'VALUES (?,?,?,?,?,?,?,?)', (*r[:5], tv, *r[5:]))
    ref = {(f['task'], f['origin']): f for f in ml_platform._maturity()['reference']['forecasts']}
    late, ok, own = ref[('recession_12m', '2026-11')], ref[('recession_12m', '2026-12')], ref[('oil_up_3m', '2026-12')]
    assert late['eligible'] is False and late['ineligible_reasons'] == [FC.REASONS['issued_after_deadline']]
    assert late['issued_at'] == '2026-11-13T17:26:46+00:00' and late['deadline'].startswith('2026-11-08')
    assert ok['eligible'] is True
    assert own['eligible'] is True                                 # inputs through the origin month itself are allowed
    engine.log_forecast('recession_12m', 'base_rate', '2026-11', .99, artifact='x', info_cutoff='2026-10')   # a refit cannot rewrite it
    with engine._conn() as c:
        assert tuple(c.execute("SELECT probability, logged_at FROM ml_forecasts WHERE task='recession_12m' AND month='2026-11'").fetchone()) == (.14, '2026-11-13T17:26:46+00:00')


def test_backup_and_restore_carry_published_results(world, tmp_path_factory, monkeypatch):
    from api.core import app_db
    from api.ml import backup, engine, native_results as NR
    publish('recession_12m', 1.0, p=.21)
    monkeypatch.setattr(app_db, 'app_db_path', lambda: str(world['root'] / 'absent.db'))
    dest = tmp_path_factory.mktemp('bk')
    out = backup.create(dest)
    assert backup.verify(out['path'])['ok'] and any(k.startswith('research/native_results/') for k in out['manifest']['files'])
    target = tmp_path_factory.mktemp('restore') / 'new'
    backup.restore(out['path'], target)
    monkeypatch.setattr(L, 'ROOT', target / 'research')
    NR._read_cache.clear()
    assert engine.cached('recession_12m')['signal']['probability'] == .21


def test_compatibility_follows_model_definitions_not_unrelated_engine_edits(world, monkeypatch):
    from api.ml import engine, native_results as NR
    task = engine.TASKS['recession_12m']
    base = NR._compatibility(task)
    assert NR._compatibility(task) == base                               # stable
    monkeypatch.setattr(engine, 'MODEL_VERSION', 'native-v2')
    assert NR._compatibility(task) != base                               # an explicit model change invalidates
    monkeypatch.setattr(engine, 'MODEL_VERSION', 'native-v1')
    monkeypatch.setattr(engine, 'N_NETS', engine.N_NETS + 1)
    assert NR._compatibility(task) != base                               # so does a roster setting
