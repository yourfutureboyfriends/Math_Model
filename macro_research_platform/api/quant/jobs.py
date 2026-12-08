"""
Background jobs for long Quant Lab work (large-universe Code Lab runs in the sandbox, real-LEAN backtests and
optimisations, options-research stages). Worker model — see docs/QUANT_JOBS.md:

* **Execution is local to the accepting process.** A job is a Python callable, so the API process that accepted it
  runs it on its own bounded thread pool; it is never handed to another process.
* **Acceptance is durable.** The job row is written (in one IMMEDIATE transaction with the per-user limit check)
  *before* the API reports success. A storage failure raises `JobStorageError` (HTTP 503) — nothing is queued.
* **Ownership and leases.** Each process has a worker id. Its heartbeat thread renews the lease of every job it
  owns; only a job whose lease has **expired** (its process stopped) is marked `interrupted` by anyone. Another
  process — a second API worker, a CLI, a test run — can no longer interrupt a healthy worker's jobs.
* **Cancellation is persisted.** A cancel writes `cancel_requested`; the owning worker sees it within one heartbeat
  (at once when the request reaches the same process), sets the job's cancel flag (the sandbox / LEAN runner kills
  its process), and records `cancel_ack`. Every final transition is fenced (`WHERE worker = ? AND state =
  'running'`) and a recorded cancel request always wins, so a cancelled job can never later appear completed.
* **No automatic re-runs.** Interrupted jobs keep their request; the user resubmits explicitly. Some job kinds read
  external data, so silent re-execution is not safe. Duplicate submissions with the same client idempotency key
  return the existing job instead of starting another.
* **Limits** (two active jobs per user, across processes) are counted in the database.

Lifecycle: queued → running → done | failed | cancelled | interrupted.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import logging
import os
import socket
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_PARALLEL = 2                    # threads per process running jobs
PER_USER_ACTIVE = 2                 # queued + running jobs per user, all processes
LEASE_S = 45.0                      # a lease not renewed for this long means the owning process is gone
HEARTBEAT_S = 5.0
KEEP_DAYS = 7                       # finished rows are kept this long
REQUEST_MAX_BYTES = 600_000         # stored request (for an explicit resubmit) — larger requests are not resubmittable
TERMINAL = ("done", "failed", "cancelled", "interrupted")
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"

_pool = ThreadPoolExecutor(MAX_PARALLEL, thread_name_prefix="quant-job")
_jobs: Dict[str, "Job"] = {}        # jobs owned by this process that are not yet settled
_lock = threading.Lock()
_ready_path: Optional[str] = None
_hb: Optional[threading.Thread] = None


class JobStorageError(RuntimeError):
    """The job store could not record a job — the job was NOT accepted."""


def _conn() -> sqlite3.Connection:
    from api.core.app_db import app_db_path
    c = connect_db(app_db_path(), timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    return c


_COLS = {"worker": "TEXT", "lease_until": "REAL", "heartbeat": "REAL", "cancel_requested": "REAL", "cancel_ack": "REAL",
         "idem_key": "TEXT", "request": "TEXT", "attempt": "INTEGER", "resubmitted_from": "TEXT", "recovery": "TEXT"}


def _init() -> None:
    """Create / migrate the table (idempotent). Raises JobStorageError when the store is unusable."""
    global _ready_path
    from api.core.app_db import app_db_path
    path = str(app_db_path())
    if _ready_path == path:
        return
    try:
        c = _conn()
        try:
            c.execute("""CREATE TABLE IF NOT EXISTS quant_jobs (id TEXT PRIMARY KEY, owner TEXT, kind TEXT, state TEXT,
                         message TEXT, error TEXT, created REAL, started REAL, finished REAL, result TEXT)""")
            have = {r[1] for r in c.execute("PRAGMA table_info(quant_jobs)").fetchall()}
            for col, typ in _COLS.items():
                if col not in have:
                    try:
                        c.execute(f"ALTER TABLE quant_jobs ADD COLUMN {col} {typ}")
                    except sqlite3.OperationalError as e:            # another process added it first
                        if "duplicate column" not in str(e):
                            raise
            c.execute("CREATE INDEX IF NOT EXISTS ix_quant_jobs_owner ON quant_jobs(owner, state)")
            c.execute("CREATE INDEX IF NOT EXISTS ix_quant_jobs_idem ON quant_jobs(owner, idem_key)")
            c.execute("DELETE FROM quant_jobs WHERE finished IS NOT NULL AND finished < ? AND state IN ('done','failed','cancelled','interrupted')",
                      (time.time() - KEEP_DAYS * 86400,))
        finally:
            c.close()
    except sqlite3.Error as e:
        raise JobStorageError(f"The job store is unavailable ({e}).") from e
    _ready_path = path


def recover_expired(now: Optional[float] = None) -> int:
    """Mark queued/running jobs whose lease expired (their process stopped) as interrupted. Never re-runs them.
    Jobs with a live lease — another healthy process's — are left alone. Returns how many were marked."""
    _init()
    now = time.time() if now is None else now
    c = _conn()
    try:
        cur = c.execute(
            "UPDATE quant_jobs SET state = 'interrupted', finished = ?, lease_until = NULL, "
            "message = 'The worker running this job stopped (its lease expired) — it was not re-run automatically. '"
            " || CASE WHEN request IS NOT NULL THEN 'Resubmit it from the run queue.' ELSE 'Run it again.' END, "
            "recovery = CASE WHEN request IS NOT NULL THEN 'resubmit' ELSE 'rerun_manually' END "
            "WHERE state IN ('queued', 'running') AND (lease_until IS NULL OR lease_until < ?) AND (worker IS NULL OR worker != ?)",
            (now, now, WORKER_ID))
        return cur.rowcount
    finally:
        c.close()


class Job:
    """A background Quant Lab job: owner, kind, state, progress message, result or error, timings."""
    def __init__(self, owner: str, kind: str):
        self.id = uuid.uuid4().hex[:12]
        self.owner, self.kind = owner, kind
        self.state = "queued"
        self.message = "Waiting for a free worker…"
        self.created = time.time()
        self.started: Optional[float] = None
        self.finished: Optional[float] = None
        self.result: Any = None
        self.error: Optional[str] = None
        self.cancelled = False                 # read by the sandbox / LEAN runner to kill their process
        self.cancel_requested: Optional[float] = None
        self.cancel_ack: Optional[float] = None
        self.worker: Optional[str] = WORKER_ID
        self.lease_until: Optional[float] = None
        self.recovery: Optional[str] = None
        self.resubmittable = False
        self.storage_warning: Optional[str] = None
        self.duplicate = False
        self._last_progress_save = 0.0

    def progress(self, message: str) -> None:
        """Update the job's progress message (persisted at most once a second; a failed write is reported, not fatal)."""
        self.message = message
        if time.time() - self._last_progress_save >= 1:
            self._last_progress_save = time.time()
            try:
                c = _conn()
                try:
                    c.execute("UPDATE quant_jobs SET message = ? WHERE id = ? AND worker = ? AND state = 'running'",
                              (message[:500], self.id, WORKER_ID))
                finally:
                    c.close()
                self.storage_warning = None
            except sqlite3.Error as e:
                self.storage_warning = f"progress could not be saved ({e})"

    def view(self, with_result: bool = True) -> Dict[str, Any]:
        """The job as JSON, with its result when done."""
        end = self.finished or time.time()
        out = {"id": self.id, "kind": self.kind, "state": self.state, "message": self.message, "error": self.error,
               "created": self.created, "started": self.started, "finished": self.finished,
               "elapsed_s": round(end - (self.started or self.created), 1),
               "queued_s": round((self.started or end) - self.created, 1),
               "cancel_requested": self.cancel_requested is not None, "cancel_acknowledged": self.cancel_ack is not None,
               "recovery": self.recovery, "resubmittable": self.resubmittable, "duplicate": self.duplicate,
               "owner": self.owner}
        if self.storage_warning:
            out["storage_warning"] = self.storage_warning
        if with_result and self.state == "done":
            out["result"] = self.result
        return out


def _from_row(r: sqlite3.Row, with_result: bool = True) -> Job:
    j = Job(r["owner"], r["kind"])
    j.id, j.state, j.message, j.error = r["id"], r["state"], r["message"], r["error"]
    j.created, j.started, j.finished = r["created"], r["started"], r["finished"]
    j.worker, j.lease_until = r["worker"], r["lease_until"]
    j.cancel_requested, j.cancel_ack, j.recovery = r["cancel_requested"], r["cancel_ack"], r["recovery"]
    j.resubmittable = r["request"] is not None and r["state"] in TERMINAL and r["state"] != "done"
    if with_result and r["state"] == "done" and r["result"]:
        j.result = json.loads(r["result"])
    return j


def _heartbeat_loop() -> None:
    while True:
        time.sleep(HEARTBEAT_S)
        try:
            beat()
        except Exception as e:                                   # noqa: BLE001 — retried next beat
            logger.warning("[quant-jobs] heartbeat failed: %s", e)


def _ensure_heartbeat() -> None:
    global _hb
    if _hb is None or not _hb.is_alive():
        _hb = threading.Thread(target=_heartbeat_loop, daemon=True, name="quant-job-heartbeat")
        _hb.start()


def beat(now: Optional[float] = None) -> None:
    """One heartbeat: renew this worker's leases, pick up cancel requests made through any process, and mark jobs
    of stopped workers interrupted."""
    now = time.time() if now is None else now
    with _lock:
        mine = [j for j in _jobs.values() if j.state not in TERMINAL]
    if mine:
        c = _conn()
        try:
            ids = [j.id for j in mine]
            q = ",".join("?" * len(ids))
            c.execute(f"UPDATE quant_jobs SET lease_until = ?, heartbeat = ? WHERE worker = ? AND id IN ({q}) "
                      "AND state IN ('queued', 'running')", (now + LEASE_S, now, WORKER_ID, *ids))
            rows = {r["id"]: r for r in c.execute(f"SELECT id, state, cancel_requested FROM quant_jobs WHERE id IN ({q})", ids)}
        finally:
            c.close()
        for j in mine:
            r = rows.get(j.id)
            if r is None:
                continue
            if r["cancel_requested"] is not None and not j.cancelled:
                j.cancel_requested = r["cancel_requested"]
                _acknowledge(j)
            if r["state"] in TERMINAL and j.state not in TERMINAL:   # settled elsewhere (expired lease): stop it
                j.cancelled = True
                j.state = r["state"]
    recover_expired(now)
    global _last_reconcile
    if time.time() - _last_reconcile > 60:
        _last_reconcile = time.time()
        try:
            reconcile_sandboxes()
        except Exception as e:                                   # noqa: BLE001 — retried next minute
            logger.info("[quant-jobs] sandbox reconciliation failed: %s", e)


_last_reconcile = 0.0


def _acknowledge(j: Job) -> None:
    j.cancelled = True
    j.message = "Cancelling…"
    j.cancel_ack = time.time()
    try:
        c = _conn()
        try:
            c.execute("UPDATE quant_jobs SET cancel_ack = ?, message = 'Cancelling…' WHERE id = ? AND worker = ? AND cancel_ack IS NULL",
                      (j.cancel_ack, j.id, WORKER_ID))
        finally:
            c.close()
    except sqlite3.Error as e:
        j.storage_warning = f"cancel acknowledgement could not be saved ({e})"


def _finish(job: Job, state: str, result: Any = None, error: Optional[str] = None) -> None:
    """Fenced final transition: only this worker, only from 'running'; a recorded cancel request wins over 'done'."""
    now = time.time()
    msg = {"done": "Finished.", "cancelled": "Cancelled.", "failed": "Failed."}.get(state, job.message)
    payload = json.dumps(result, default=str) if state == "done" else None
    try:
        c = _conn()
        try:
            cur = c.execute(
                "UPDATE quant_jobs SET "
                "state = CASE WHEN cancel_requested IS NOT NULL THEN 'cancelled' ELSE ? END, "
                "result = CASE WHEN cancel_requested IS NOT NULL THEN NULL ELSE ? END, "
                "message = CASE WHEN cancel_requested IS NOT NULL THEN 'Cancelled.' ELSE ? END, "
                "error = ?, finished = ?, lease_until = NULL WHERE id = ? AND worker = ? AND state = 'running'",
                (state, payload, msg, error, now, job.id, WORKER_ID))
            row = c.execute("SELECT state, message, cancel_requested FROM quant_jobs WHERE id = ?", (job.id,)).fetchone()
        finally:
            c.close()
        if cur.rowcount == 0:                                        # lost the lease: someone settled it already
            logger.warning("[quant-jobs] %s finished after its lease was lost; stored state kept (%s)", job.id,
                           row["state"] if row else "missing")
        if row:
            job.state, job.message = row["state"], row["message"]
            if row["cancel_requested"] is not None:
                job.result = None
        else:
            job.state, job.message = state, msg
        if job.state == "done":
            job.result = result
        job.error = error
    except sqlite3.Error as e:
        # the outcome could not be stored: report a failure from memory instead of a result nobody can audit
        job.state, job.result = "failed", None
        job.error = f"The job ran but its outcome could not be stored ({e})."
        job.message = "Failed."
    job.finished = now


def submit(owner: str, kind: str, fn: Callable[[Job], Any], request: Optional[Dict[str, Any]] = None,
           idempotency_key: Optional[str] = None, resubmitted_from: Optional[str] = None) -> Job:
    """Accept a job: record it durably (with the per-user limit checked in the same transaction), then queue
    `fn(job)` on this process's pool.

    Raises:
        JobStorageError: the job could not be recorded (it was not accepted).
        ValueError: the per-user active-job limit is reached.
    """
    _init()
    try:
        recover_expired()
    except sqlite3.Error as e:
        raise JobStorageError(f"The job store is unavailable ({e}).") from e
    job = Job(owner, kind)
    req = None
    if request is not None:
        req = json.dumps(request, default=str)
        if len(req) > REQUEST_MAX_BYTES:
            req = None
    key = (idempotency_key or "")[:120] or None
    try:
        c = _conn()
        try:
            c.execute("BEGIN IMMEDIATE")
            if key:
                hit = c.execute("SELECT * FROM quant_jobs WHERE owner = ? AND idem_key = ? AND kind = ? AND state != 'interrupted' "
                                "ORDER BY created DESC LIMIT 1", (owner, key, kind)).fetchone()
                if hit is not None:
                    c.execute("COMMIT")
                    dup = _from_row(hit, with_result=False)
                    dup.duplicate = True
                    return dup
            active = c.execute("SELECT COUNT(*) FROM quant_jobs WHERE owner = ? AND state IN ('queued', 'running')",
                               (owner,)).fetchone()[0]
            if active >= PER_USER_ACTIVE:
                c.execute("ROLLBACK")
                raise ValueError(f"You already have {active} jobs queued or running — wait for one or cancel it.")
            now = time.time()
            c.execute("INSERT INTO quant_jobs (id, owner, kind, state, message, created, worker, lease_until, heartbeat, "
                      "idem_key, request, attempt, resubmitted_from) VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?)",
                      (job.id, owner, kind, job.state, job.message, job.created, WORKER_ID, now + LEASE_S, now, key, req,
                       resubmitted_from))
            c.execute("COMMIT")
        finally:
            c.close()
    except sqlite3.Error as e:
        raise JobStorageError(f"The job could not be recorded, so it was not started ({e}).") from e
    job.resubmittable = req is not None
    with _lock:
        _jobs[job.id] = job
    _ensure_heartbeat()

    def run():
        try:
            c = _conn()
            try:
                started = time.time()
                cur = c.execute("UPDATE quant_jobs SET state = 'running', started = ?, message = 'Running…', lease_until = ? "
                                "WHERE id = ? AND worker = ? AND state = 'queued' AND cancel_requested IS NULL",
                                (started, started + LEASE_S, job.id, WORKER_ID))
            finally:
                c.close()
        except sqlite3.Error as e:
            job.state, job.error, job.finished = "failed", f"The job could not be started ({e}).", time.time()
            return _forget(job)
        if cur.rowcount == 0:                                     # cancelled (or settled) while queued
            job.state, job.finished, job.message = "cancelled", time.time(), "Cancelled before it started."
            return _forget(job)
        job.state, job.started, job.message = "running", started, "Running…"
        try:
            res = fn(job)
            _finish(job, "cancelled" if job.cancelled else "done", res)
        except Exception as e:                                   # noqa: BLE001 — reported to the user
            _finish(job, "cancelled" if job.cancelled else "failed", None, str(e)[:600])
        _forget(job)
    _pool.submit(run)
    return job


def _forget(job: Job) -> None:
    with _lock:
        _jobs.pop(job.id, None)


def get(job_id: str, owner: str, is_admin: bool = False, with_result: bool = True) -> Optional[Job]:
    """A job by id if the user owns it (or is an administrator). The database is the source of truth; the live
    in-memory copy adds the current progress message and any storage warning."""
    live = _jobs.get(job_id)
    try:
        _init()
        c = _conn()
        try:
            r = c.execute("SELECT * FROM quant_jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            c.close()
    except (sqlite3.Error, JobStorageError) as e:
        if live and (live.owner == owner or is_admin):
            live.storage_warning = f"job store unavailable ({e}); showing this worker's copy"
            return live
        raise JobStorageError(f"The job store is unavailable ({e}).")
    if r is None:
        return None
    j = _from_row(r, with_result)
    if live is not None and j.state not in TERMINAL:
        j.message, j.storage_warning = live.message, live.storage_warning
    return j if (j.owner == owner or is_admin) else None


def list_jobs(owner: str, is_admin: bool = False, limit: int = 30, everyone: bool = False) -> List[Dict[str, Any]]:
    """Recent jobs (no result bodies), newest first: the run queue."""
    _init()
    recover_expired()
    c = _conn()
    try:
        cols = "id, owner, kind, state, message, error, created, started, finished, worker, lease_until, cancel_requested, " \
               "cancel_ack, request IS NOT NULL AS has_request, recovery, resubmitted_from"
        rows = (c.execute(f"SELECT {cols} FROM quant_jobs ORDER BY created DESC LIMIT ?", (limit,)) if everyone and is_admin else
                c.execute(f"SELECT {cols} FROM quant_jobs WHERE owner = ? ORDER BY created DESC LIMIT ?", (owner, limit))).fetchall()
    finally:
        c.close()
    out = []
    now = time.time()
    for r in rows:
        live = _jobs.get(r["id"])
        end = r["finished"] or now
        out.append({"id": r["id"], "owner": r["owner"], "kind": r["kind"], "state": r["state"],
                    "message": live.message if live and r["state"] not in TERMINAL else r["message"], "error": r["error"],
                    "created": r["created"], "started": r["started"], "finished": r["finished"],
                    "elapsed_s": round(end - (r["started"] or r["created"]), 1),
                    "cancel_requested": r["cancel_requested"] is not None, "cancel_acknowledged": r["cancel_ack"] is not None,
                    "lease_live": bool(r["lease_until"] and r["lease_until"] >= now),
                    "resubmittable": bool(r["has_request"]) and r["state"] in ("failed", "cancelled", "interrupted"),
                    "recovery": r["recovery"], "resubmitted_from": r["resubmitted_from"]})
    return out


def stored_request(job_id: str, owner: str, is_admin: bool = False) -> Optional[Dict[str, Any]]:
    """The request a job was submitted with (for an explicit resubmit), if it was stored and the user may see it."""
    _init()
    c = _conn()
    try:
        r = c.execute("SELECT owner, kind, state, request FROM quant_jobs WHERE id = ?", (job_id,)).fetchone()
    finally:
        c.close()
    if not r or not (r["owner"] == owner or is_admin) or not r["request"]:
        return None
    return {"kind": r["kind"], "state": r["state"], "owner": r["owner"], "request": json.loads(r["request"])}


def cancel(job_id: str, owner: str, is_admin: bool = False) -> Dict[str, Any]:
    """Request cancellation. A queued job is cancelled at once; a running one is stopped by its worker within a
    heartbeat (immediately when it runs in this process). Returns {accepted, state, acknowledged, message}."""
    _init()
    now = time.time()
    c = _conn()
    try:
        r = c.execute("SELECT owner, state, worker, lease_until FROM quant_jobs WHERE id = ?", (job_id,)).fetchone()
        if not r or not (r["owner"] == owner or is_admin):
            return {"accepted": False, "state": None, "acknowledged": False, "message": "Unknown job."}
        if r["state"] in TERMINAL:
            return {"accepted": False, "state": r["state"], "acknowledged": False, "message": f"The job is already {r['state']}."}
        c.execute("UPDATE quant_jobs SET cancel_requested = COALESCE(cancel_requested, ?) WHERE id = ?", (now, job_id))
        # queued: settle now (the run() start transition refuses a job with a cancel request)
        c.execute("UPDATE quant_jobs SET state = 'cancelled', finished = ?, message = 'Cancelled before it started.', "
                  "cancel_ack = ?, lease_until = NULL WHERE id = ? AND state = 'queued'", (now, now, job_id))
        # running on a worker whose lease expired: nobody will acknowledge — settle it as interrupted
        c.execute("UPDATE quant_jobs SET state = 'interrupted', finished = ?, lease_until = NULL, recovery = 'resubmit', "
                  "message = 'Cancelled; its worker had already stopped.' WHERE id = ? AND state = 'running' AND "
                  "(lease_until IS NULL OR lease_until < ?) AND (worker IS NULL OR worker != ?)", (now, job_id, now, WORKER_ID))
        row = c.execute("SELECT state, cancel_ack FROM quant_jobs WHERE id = ?", (job_id,)).fetchone()
    finally:
        c.close()
    live = _jobs.get(job_id)
    if live is not None and not live.cancelled:
        live.cancel_requested = now
        _acknowledge(live)
        row = {"state": row["state"], "cancel_ack": live.cancel_ack}
    acked = row["cancel_ack"] is not None or row["state"] in TERMINAL
    return {"accepted": True, "state": row["state"], "acknowledged": acked,
            "message": "Cancelled." if row["state"] in TERMINAL else
                       "Cancellation acknowledged — the job is stopping." if acked else
                       "Cancellation requested — the worker will stop it within a few seconds."}


def job_state(job_id: str) -> Optional[str]:
    """A job's stored state (for sandbox container reconciliation), or None when unknown."""
    try:
        _init()
        c = _conn()
        try:
            r = c.execute("SELECT state FROM quant_jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            c.close()
        return r["state"] if r else None
    except (sqlite3.Error, JobStorageError):
        return None


def reconcile_sandboxes() -> List[Dict[str, Any]]:
    """Startup / heartbeat reconciliation of owned sandbox containers (api/quant/sandbox.reconcile_containers)."""
    from api.quant import sandbox
    return sandbox.reconcile_containers()


def health() -> Dict[str, Any]:
    """The worker model and this process's state, for diagnostics."""
    return {"worker": WORKER_ID, "model": "local execution per accepting process; durable acceptance, leases, persisted cancellation",
            "max_parallel_per_process": MAX_PARALLEL, "per_user_active": PER_USER_ACTIVE, "lease_s": LEASE_S,
            "heartbeat_s": HEARTBEAT_S, "running_here": len(_jobs), "heartbeat_alive": bool(_hb and _hb.is_alive())}
