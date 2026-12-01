"""Durable ML jobs: real worker subprocesses against an isolated research root (never the live ledger)."""
import os
import threading
import time

import pytest

from api.ml import jobs, research_ledger as L


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    monkeypatch.setenv('ML_RESEARCH_ROOT', str(tmp_path))
    monkeypatch.setenv('ML_JOB_TEST_KINDS', '1')
    yield tmp_path


def wait(job_id, states, timeout=30, sup=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if sup:
            sup.tick()
        job = jobs.get(job_id)
        if job['state'] in states:
            return job
        time.sleep(0.2)
    raise AssertionError(f'job stayed {jobs.get(job_id)["state"]}')


def gone(pid, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
            try:
                if os.waitpid(pid, os.WNOHANG) != (0, 0):
                    return True
            except ChildProcessError:
                pass
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def test_job_runs_to_completion_with_history(root):
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_quick', 'alice', {'n': 1})['job']
    done = wait(job['id'], jobs.TERMINAL, sup=sup)
    assert done['state'] == 'completed' and done['result'] == {'ok': True}
    assert [e['state'] for e in done['events'] if e['state']][:2] == ['queued', 'running']
    assert done['events'][-1]['state'] == 'completed'
    assert (root / f"{job['id']}.ran").read_text() == 'x'


def test_failure_reason_is_recorded(root):
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_broken', 'alice')['job']
    done = wait(job['id'], jobs.TERMINAL, sup=sup)
    assert done['state'] == 'failed' and 'synthetic failure' in done['error']


def test_duplicate_requests_return_the_same_job(root):
    first = jobs.submit('test_quick', 'alice', {'n': 2})
    second = jobs.submit('test_quick', 'bob', {'n': 2})
    assert first['created'] and not second['created'] and second['job']['id'] == first['job']['id']
    slot = jobs.submit('test_quick', 'scheduler', {'n': 3}, idempotency_key='test_quick:2026-11')
    again = jobs.submit('test_quick', 'scheduler', {'n': 3}, idempotency_key='test_quick:2026-11')
    assert slot['created'] and not again['created']


def test_invalid_kind_and_config_are_rejected(root):
    with pytest.raises(ValueError):
        jobs.submit('rm_rf', 'alice')
    with pytest.raises(ValueError):
        jobs.submit('test_quick', 'alice', {'handler': 'os:system'})
    with pytest.raises(ValueError):
        jobs.submit('experiment_replay', 'alice', {'run_id': '../../etc'})


def test_concurrent_claims_never_run_a_job_twice(root):
    ids = [jobs.submit('test_quick', 'alice', {'n': i})['job']['id'] for i in range(6)]
    claimed, lock = [], threading.Lock()

    def worker(name):
        for _ in range(10):
            job = jobs.claim(name, limit=100)
            if job:
                with lock:
                    claimed.append(job['id'])
    threads = [threading.Thread(target=worker, args=(f'w{i}',)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    # Same exclusive group: only one claim at a time, never a duplicate.
    assert len(claimed) == len(set(claimed)) == 1 and claimed[0] in ids


def test_cancel_kills_the_worker_and_its_child_processes(root):
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_sleep', 'alice', {'seconds': 30})['job']
    wait(job['id'], ('running',), sup=sup)
    marker = root / f"{job['id']}.grandchild"
    deadline = time.monotonic() + 20
    while not marker.exists() and time.monotonic() < deadline:
        sup.tick(); time.sleep(0.1)
    grandchild = int(marker.read_text())
    out = jobs.cancel(job['id'], 'alice')
    assert out['decision'] == 'requested'
    done = wait(job['id'], jobs.TERMINAL, sup=sup)
    assert done['state'] == 'cancelled'
    assert gone(grandchild), 'the evaluator-like grandchild survived cancellation'


def test_cancel_queued_job_is_immediate(root):
    job = jobs.submit('test_quick', 'alice', {'n': 9})['job']
    assert jobs.cancel(job['id'], 'bob')['decision'] == 'applied'
    assert jobs.get(job['id'])['state'] == 'cancelled'
    assert jobs.cancel(job['id'], 'bob')['decision'] == 'rejected'


def test_timeout_stops_worker_and_grandchild(root, monkeypatch):
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_sleep', 'alice', {'seconds': 30})['job']
    with jobs.connect() as c:  # tighten the budget for this one job
        c.execute("UPDATE jobs SET budget=json_set(budget,'$.timeout_s',2) WHERE id=?", (job['id'],))
    wait(job['id'], ('running',), sup=sup)
    marker = root / f"{job['id']}.grandchild"
    done = wait(job['id'], jobs.TERMINAL, timeout=40, sup=sup)
    assert done['state'] == 'failed' and 'Timeout' in done['error']
    assert gone(int(marker.read_text()))


def test_restart_recovery_requeues_then_interrupts(root):
    """A worker that vanished (API killed) leaves an expired lease: its process group is killed and the
    job is requeued until its attempts are spent, then marked interrupted. History is kept throughout."""
    job = jobs.submit('test_sleep', 'alice', {'seconds': 30})['job']
    first = jobs.claim('dead-worker')
    assert first['id'] == job['id']
    with jobs.connect() as c:
        c.execute('UPDATE jobs SET lease_until=0 WHERE id=?', (job['id'],))
    assert jobs.recover() == [{'id': job['id'], 'state': 'queued'}]
    jobs.claim('dead-worker-2')
    with jobs.connect() as c:
        c.execute('UPDATE jobs SET lease_until=0 WHERE id=?', (job['id'],))
    assert jobs.recover() == [{'id': job['id'], 'state': 'interrupted'}]
    final = jobs.get(job['id'])
    assert final['attempts'] == 2 and final['state'] == 'interrupted'
    assert sum(1 for e in final['events'] if e['state'] == 'running') == 2


def test_a_worker_that_lost_its_lease_cannot_settle_the_job(root):
    job = jobs.submit('test_sleep', 'alice', {'seconds': 11})['job']
    jobs.claim('old')
    with jobs.connect() as c:
        c.execute('UPDATE jobs SET lease_until=0 WHERE id=?', (job['id'],))
    jobs.recover()
    jobs.claim('new')
    assert jobs.heartbeat(job['id'], 'old') is None
    assert not jobs.finish(job['id'], 'old', 'completed', result={'stale': True})
    assert jobs.get(job['id'])['state'] == 'running'


def test_storage_budget_blocks_a_job_before_it_starts(root, monkeypatch):
    monkeypatch.setattr(jobs, 'storage_bytes', lambda: 10 ** 15)
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_quick', 'alice', {'n': 12})['job']
    done = wait(job['id'], jobs.TERMINAL, sup=sup)
    assert done['state'] == 'failed' and 'Storage budget' in done['error']


def test_graceful_stop_releases_running_jobs_for_recovery(root):
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_sleep', 'alice', {'seconds': 30})['job']
    wait(job['id'], ('running',), sup=sup)
    sup.stop()
    assert jobs.get(job['id'])['state'] == 'queued'


def test_a_job_process_cannot_keep_itself_alive_without_its_supervisor(root):
    """Regression from a live restart: an orphaned worker that kept reporting progress also renewed its own
    lease and ran on unsupervised. Progress must not extend the lease; only the supervisor does."""
    job = jobs.submit('test_sleep', 'alice', {'seconds': 30})['job']
    claimed = jobs.claim('gone-supervisor')
    with jobs.connect() as c:
        c.execute('UPDATE jobs SET lease_until=? WHERE id=?', (time.time() - 1, job['id']))
    progress = jobs.Progress(job['id'], 'gone-supervisor')
    progress('still working', .5, 'tick')
    assert jobs.recover() == [{'id': job['id'], 'state': 'queued'}]
    assert claimed['id'] == job['id']


def test_memory_budget_stops_the_job_and_records_why(root):
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_hog', 'alice', {'mb': 400})['job']
    done = wait(job['id'], jobs.TERMINAL, timeout=40, sup=sup)
    assert done['state'] == 'failed' and 'Memory budget exceeded' in done['error']
    assert not sup.children


def test_a_sleep_does_not_kill_the_supervisors_own_live_worker(root):
    """1 Dec 2026: the machine slept with a fit running; on waking every lease had lapsed by the wall clock and the
    supervisor's recovery killed its own suspended (healthy) worker before renewing it."""
    sup = jobs.Supervisor(poll=0.1)
    job = jobs.submit('test_sleep', 'alice', {'seconds': 30})['job']
    wait(job['id'], ('running',), sup=sup)
    with jobs.connect() as c:                                   # what a 15-minute sleep looks like to the lease
        c.execute('UPDATE jobs SET lease_until=? WHERE id=?', (time.time() - 900, job['id']))
    sup.tick()
    assert jobs.get(job['id'])['state'] == 'running' and jobs.get(job['id'])['attempts'] == 1
    jobs.cancel(job['id'], 'alice')
    wait(job['id'], jobs.TERMINAL, sup=sup)
