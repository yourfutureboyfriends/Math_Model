"""Quant background jobs: durable acceptance, leases, persisted cancellation, fenced transitions (api/quant/jobs.py)."""
import sqlite3
import threading
import time

import pytest


@pytest.fixture()
def jobs(tmp_path, monkeypatch):
    from api.quant import jobs as J
    db = tmp_path / "jobs.db"

    def conn():
        c = sqlite3.connect(db, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(J, "_conn", conn)
    monkeypatch.setattr(J, "_ready_path", None)
    monkeypatch.setattr(J, "HEARTBEAT_S", 0.05)
    J._jobs.clear()
    J._init()
    J.db = db
    yield J
    J._jobs.clear()


def wait(J, jid, owner="u", states=("done", "failed", "cancelled", "interrupted"), t=5.0):
    end = time.time() + t
    while time.time() < end:
        j = J.get(jid, owner)
        if j and j.state in states:
            return j
        time.sleep(0.02)
    raise AssertionError(f"job {jid} did not reach {states}: {J.get(jid, owner).state}")


def row(J, jid):
    c = J._conn()
    try:
        return dict(c.execute("SELECT * FROM quant_jobs WHERE id = ?", (jid,)).fetchone())
    finally:
        c.close()


def insert_foreign(J, jid, state="running", lease_until=None, worker="otherhost:1:abc", owner="u", request='{"code": "x"}'):
    c = J._conn()
    try:
        c.execute("INSERT INTO quant_jobs (id, owner, kind, state, message, created, started, worker, lease_until, request) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)", (jid, owner, "code_run", state, "Running…", time.time(), time.time(), worker,
                                                   lease_until, request))
    finally:
        c.close()


def test_acceptance_is_durable_and_result_persisted(jobs):
    j = jobs.submit("u", "code_run", lambda job: {"ok": 1}, request={"code": "c"})
    assert row(jobs, j.id)["state"] in ("queued", "running", "done")         # recorded before submit returned
    done = wait(jobs, j.id)
    assert done.state == "done" and done.result == {"ok": 1}
    assert row(jobs, j.id)["lease_until"] is None


def test_storage_failure_at_submit_is_reported_and_nothing_runs(jobs, monkeypatch):
    ran = []

    def broken():
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(jobs, "_conn", broken)
    with pytest.raises(jobs.JobStorageError):
        jobs.submit("u", "code_run", lambda job: ran.append(1))
    time.sleep(0.1)
    assert ran == [] and not jobs._jobs


def test_router_maps_storage_failure_to_503(jobs, monkeypatch):
    from fastapi import HTTPException
    from api.routers import quant as R

    def boom(*a, **k):
        raise jobs.JobStorageError("The job could not be recorded")
    monkeypatch.setattr(jobs, "submit", boom)
    with pytest.raises(HTTPException) as e:
        R._submit({"username": "u"}, "code_run", lambda job: None, {"code": "c"}, None)
    assert e.value.status_code == 503


def test_restart_interrupts_only_expired_leases(jobs, monkeypatch):
    # The shared heartbeat thread (started by earlier tests in the run) calls beat() → recover_expired() every 0.05 s;
    # if it fired between the inserts and the call below it marked the rows first and this saw 0 (flaky in full runs).
    monkeypatch.setattr(jobs, "beat", lambda now=None: None)
    insert_foreign(jobs, "alive", lease_until=time.time() + 60)              # another healthy process
    insert_foreign(jobs, "dead", lease_until=time.time() - 1)                # its process stopped
    insert_foreign(jobs, "legacy", lease_until=None, worker=None, request=None)   # row from before leases
    jobs._ready_path = None                                                  # a "new process" initialises
    # Other jobs' threads from earlier tests (list / submit) also call recover_expired, so this call may find the
    # rows already marked: check the outcome — exactly the two dead rows interrupted — not who marked them.
    assert jobs.recover_expired() in (0, 1, 2)
    assert {k: row(jobs, k)["state"] for k in ("alive", "dead", "legacy")} == {"alive": "running", "dead": "interrupted", "legacy": "interrupted"}
    assert row(jobs, "alive")["state"] == "running"
    d = row(jobs, "dead")
    assert d["state"] == "interrupted" and d["recovery"] == "resubmit" and "not re-run" in d["message"]
    assert row(jobs, "legacy")["recovery"] == "rerun_manually"
    assert jobs.stored_request("dead", "u")["request"] == {"code": "x"}


def test_cancel_from_another_process_is_seen_by_the_worker(jobs):
    gate = threading.Event()

    def fn(job):
        while not job.cancelled:
            time.sleep(0.01)
        gate.set()
        return {"partial": True}
    j = jobs.submit("u", "code_run", fn)
    wait(jobs, j.id, states=("running",))
    c = jobs._conn()                                    # another process writes the request directly
    try:
        c.execute("UPDATE quant_jobs SET cancel_requested = ? WHERE id = ?", (time.time(), j.id))
    finally:
        c.close()
    jobs.beat()
    assert gate.wait(2)
    done = wait(jobs, j.id)
    r = row(jobs, j.id)
    assert done.state == "cancelled" and r["result"] is None and r["cancel_ack"] is not None


def test_cancel_request_wins_over_a_concurrent_finish(jobs):
    def fn(job):
        c = jobs._conn()                                # cancel lands just before the worker writes its result
        try:
            c.execute("UPDATE quant_jobs SET cancel_requested = ? WHERE id = ?", (time.time(), job.id))
        finally:
            c.close()
        return {"would": "be done"}
    j = jobs.submit("u", "code_run", fn)
    done = wait(jobs, j.id)
    assert done.state == "cancelled" and done.result is None and row(jobs, j.id)["result"] is None


def test_cancel_queued_job_never_starts(jobs, monkeypatch):
    started = []
    block = threading.Event()
    a = jobs.submit("u", "code_run", lambda job: block.wait(3))
    b = jobs.submit("v", "code_run", lambda job: block.wait(3))
    c = jobs.submit("w", "code_run", lambda job: started.append(1))     # third: waits for a pool thread
    out = jobs.cancel(c.id, "w")
    assert out["accepted"] and out["state"] == "cancelled" and out["acknowledged"]
    block.set()
    wait(jobs, a.id, "u"), wait(jobs, b.id, "v")
    assert wait(jobs, c.id, "w").state == "cancelled" and started == []


def test_cancel_of_job_whose_worker_died_settles_it(jobs):
    insert_foreign(jobs, "orphan", lease_until=time.time() + 60)
    out = jobs.cancel("orphan", "u")
    assert out["accepted"] and out["state"] == "running" and not out["acknowledged"]   # live foreign worker will stop it
    c = jobs._conn()
    try:
        c.execute("UPDATE quant_jobs SET lease_until = ? WHERE id = 'orphan'", (time.time() - 1,))
    finally:
        c.close()
    assert jobs.cancel("orphan", "u")["state"] == "interrupted"


def test_per_user_limit_counts_other_processes(jobs):
    insert_foreign(jobs, "f1", lease_until=time.time() + 60)
    insert_foreign(jobs, "f2", lease_until=time.time() + 60)
    with pytest.raises(ValueError):
        jobs.submit("u", "code_run", lambda job: None)
    jobs.submit("someone_else", "code_run", lambda job: None)


def test_duplicate_submission_returns_existing_job(jobs):
    block = threading.Event()
    a = jobs.submit("u", "code_run", lambda job: block.wait(2), idempotency_key="k1")
    b = jobs.submit("u", "code_run", lambda job: None, idempotency_key="k1")
    assert b.id == a.id and b.duplicate
    block.set()
    wait(jobs, a.id)


def test_ownership_enforced(jobs):
    j = jobs.submit("u", "code_run", lambda job: 1)
    wait(jobs, j.id)
    assert jobs.get(j.id, "intruder") is None
    assert jobs.get(j.id, "intruder", is_admin=True) is not None
    assert not jobs.cancel(j.id, "intruder")["accepted"]
    assert jobs.stored_request(j.id, "intruder") is None


def test_lease_is_renewed_while_running(jobs):
    block = threading.Event()
    j = jobs.submit("u", "code_run", lambda job: block.wait(3))
    wait(jobs, j.id, states=("running",))
    first = row(jobs, j.id)["lease_until"]
    time.sleep(0.02)
    jobs.beat()
    assert row(jobs, j.id)["lease_until"] > first
    jobs._ready_path = None                                 # another process starting up must not interrupt it
    jobs.recover_expired()
    assert row(jobs, j.id)["state"] == "running"
    block.set()
    assert wait(jobs, j.id).state == "done"


def test_list_and_failure_information(jobs):
    def bad(job):
        raise RuntimeError("no data for XYZ")
    j = jobs.submit("u", "code_run", bad, request={"code": "c"})
    assert wait(jobs, j.id).state == "failed"
    rows = jobs.list_jobs("u")
    assert rows[0]["id"] == j.id and rows[0]["error"] == "no data for XYZ" and rows[0]["resubmittable"]
