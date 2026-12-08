"""Durable ML job management: one persisted queue for scheduled and manual research work.

Replaces the in-memory flag and daemon thread that factor discovery used. Every job has a persisted
id, kind, validated config, owner and idempotency key. States:

    queued -> running -> completed | failed | cancelled | interrupted

* Claiming is a single `BEGIN IMMEDIATE` transaction, so two API processes (a duplicate launch) can
  never both run the same job.
* A running job holds a lease that the supervisor renews while the child process is alive. A lease
  that expires (the API died, the host slept) is recovered: the abandoned process group is killed and
  the job is requeued until `max_attempts` is reached, then marked `interrupted`.
* Each job runs in its own process session, so cancellation and timeouts kill the job *and* every
  child it started (the evaluator subprocess included) with SIGTERM, then SIGKILL.
* Budgets: wall-clock timeout, CPU seconds (RLIMIT_CPU), resident memory (polled; RLIMIT_AS is not
  enforceable on macOS), a global concurrency limit, one job per exclusive group, and a storage quota
  for the research directory checked before a job starts.
* Progress stages, heartbeats and failure reasons are written by the child into the job row, and every
  state change is appended to `job_events`, so a restart never loses history.

The handlers themselves are idempotent: discovery uses the job id as its run id and resumes tasks it
already evaluated, so a retry never duplicates evidence.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from api.ml import research_ledger as L

STATES = ('queued', 'running', 'completed', 'failed', 'cancelled', 'interrupted')
TERMINAL = ('completed', 'failed', 'cancelled', 'interrupted')
LEASE_SECONDS = 45
POLL_SECONDS = 1.0
MAX_RUNNING = 2
STORAGE_QUOTA_BYTES = int(os.environ.get('ML_RESEARCH_STORAGE_QUOTA_BYTES', str(4 * 1024 ** 3)))
KILL_GRACE_SECONDS = 5
PROJECT = Path(__file__).resolve().parents[2]

# Each kind names its handler, its budgets and who may submit it. Unknown kinds are rejected, and the
# config each accepts is validated here, so an API caller cannot point a job at arbitrary code.
KINDS = {
    'factor_discovery': {'handler': 'api.ml.factor_discovery:job_discovery', 'timeout': 2400, 'cpu_seconds': 2400,
                         'memory_mb': 4096, 'max_attempts': 2, 'group': 'research', 'roles': ('pm', 'quant'),
                         'config': {}, 'label': 'Factor discovery'},
    'factor_shadow': {'handler': 'api.ml.factor_discovery:job_shadow', 'timeout': 600, 'cpu_seconds': 900,
                      'memory_mb': 2048, 'max_attempts': 2, 'group': 'research', 'roles': ('pm', 'quant'),
                      'config': {}, 'label': 'Shadow forecast update'},
    'experiment_replay': {'handler': 'api.ml.artifacts:job_replay', 'timeout': 900, 'cpu_seconds': 1200,
                          'memory_mb': 3072, 'max_attempts': 1, 'group': 'replay', 'roles': ('pm', 'quant', 'risk'),
                          'config': {'run_id': str}, 'label': 'Experiment replay'},
    'data_receipts': {'handler': 'api.ml.operations:job_receipts', 'timeout': 900, 'cpu_seconds': 900,
                      'memory_mb': 2048, 'max_attempts': 2, 'group': 'data', 'roles': ('pm', 'quant'),
                      'config': {}, 'label': 'Receipt and vintage collection'},
    'ml_backup': {'handler': 'api.ml.backup:job_backup', 'timeout': 1200, 'cpu_seconds': 900,
                  'memory_mb': 1024, 'max_attempts': 2, 'group': 'storage', 'roles': ('pm', 'risk'),
                  'config': {'keep': int}, 'label': 'ML backup (consistent snapshot + verification)'},
    'campaign_evaluation': {'handler': 'api.ml.campaigns:job_evaluate', 'timeout': 1800, 'cpu_seconds': 2400,
                            'memory_mb': 3072, 'max_attempts': 2, 'group': 'campaign', 'roles': ('pm', 'risk'),
                            'config': {'campaign_id': str, 'op_key': str}, 'label': 'Campaign final evaluation'},
    'retrain_check': {'handler': 'api.ml.retraining:job_check', 'timeout': 900, 'cpu_seconds': 900,
                      'memory_mb': 2048, 'max_attempts': 2, 'group': 'retrain_check', 'roles': ('pm', 'quant'),
                      'config': {}, 'label': 'Retraining check'},
    'factor_retrain': {'handler': 'api.ml.retraining:job_retrain', 'timeout': 900, 'cpu_seconds': 900,
                       'memory_mb': 2048, 'max_attempts': 2, 'group': 'research', 'roles': ('pm', 'quant'),
                       'config': {'candidate_id': str}, 'label': 'Factor retrain (new shadow generation)'},
    'model_comparison': {'handler': 'api.ml.comparison:job_run', 'timeout': 1800, 'cpu_seconds': 2400,
                         'memory_mb': 3072, 'max_attempts': 1, 'group': 'comparison', 'roles': ('pm', 'quant', 'risk'),
                         'config': {'task': str, 'factor': str}, 'label': 'Matched model comparison'},
    'comparison_replay': {'handler': 'api.ml.comparison:job_replay', 'timeout': 1800, 'cpu_seconds': 2400,
                          'memory_mb': 3072, 'max_attempts': 1, 'group': 'comparison', 'roles': ('pm', 'quant', 'risk'),
                          'config': {'comparison_id': str}, 'label': 'Comparison replay'},
    'native_fit': {'handler': 'api.ml.engine:job_native_fit', 'timeout': 3600, 'cpu_seconds': 3600, 'memory_mb': 4096,
                   'max_attempts': 2, 'group': 'native_fit', 'roles': ('pm', 'quant'), 'config': {'tasks': str}, 'nice': 10,
                   'label': 'Native task model fit (all tasks unless listed)'},
    'artifact_verify': {'handler': 'api.ml.artifacts:job_verify', 'timeout': 600, 'cpu_seconds': 600,
                        'memory_mb': 1024, 'max_attempts': 1, 'group': 'storage', 'roles': ('pm', 'quant', 'risk'),
                        'config': {}, 'label': 'Artifact integrity check'},
    'artifact_retention': {'handler': 'api.ml.artifacts:job_retention', 'timeout': 600, 'cpu_seconds': 600,
                           'memory_mb': 1024, 'max_attempts': 1, 'group': 'storage', 'roles': ('pm', 'risk'),
                           'config': {'apply': bool, 'older_than_days': int}, 'label': 'Artifact retention'},
}
# Test-only kinds are registered by tests through `register`, never through the API.
_EXTRA = {}


def register(kind, spec):
    _EXTRA[kind] = spec


def _test_kinds():
    if os.environ.get('ML_JOB_TEST_KINDS') == '1':
        from api.ml.job_fixtures import TEST_KINDS
        return TEST_KINDS
    return {}


def spec(kind):
    s = KINDS.get(kind) or _EXTRA.get(kind) or _test_kinds().get(kind)
    if s is None:
        raise ValueError(f'Unknown job kind {kind!r}')
    return s


def now():
    return time.time()


def iso(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).isoformat(timespec='seconds')


def path():
    return L.ROOT / 'jobs.sqlite'


_schema_ready = set()   # database files whose schema this process has already ensured


@contextmanager
def connect():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    p = path()
    fresh = str(p) not in _schema_ready or not p.exists()
    c = connect_db(p, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    if fresh:
        _ensure_schema(c)
        _schema_ready.add(str(p))
    try:
        yield c
    finally:
        c.close()


def _ensure_schema(c):
    # Schema statements run once per process and file: repeated on every connection they contend with the job
    # process's writes and slowed every read endpoint while a job ran.
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('''CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, owner TEXT NOT NULL, source TEXT NOT NULL, config TEXT NOT NULL,
        idempotency_key TEXT UNIQUE, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL, timeout_s REAL NOT NULL, budget TEXT NOT NULL,
        created_at REAL NOT NULL, started_at REAL, finished_at REAL, heartbeat_at REAL, lease_until REAL,
        worker TEXT, pid INTEGER, pgid INTEGER, stage TEXT, progress REAL, message TEXT, error TEXT,
        result TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0, cancelled_by TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS job_events (id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, at REAL NOT NULL,
        state TEXT, stage TEXT, message TEXT)''')
    c.execute("CREATE TRIGGER IF NOT EXISTS job_events_append_only BEFORE UPDATE ON job_events BEGIN SELECT RAISE(ABORT,'Job history is append-only'); END")
    c.execute('CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, created_at)')


def _event(c, job_id, state=None, stage=None, message=None):
    c.execute('INSERT INTO job_events(job_id,at,state,stage,message) VALUES(?,?,?,?,?)',
              (job_id, now(), state, stage, (message or '')[:600]))


def view(row, events=None):
    if row is None:
        return None
    r = dict(row)
    r['config'] = json.loads(r['config'])
    r['budget'] = json.loads(r['budget'])
    r['result'] = json.loads(r['result']) if r.get('result') else None
    r['cancel_requested'] = bool(r['cancel_requested'])
    for k in ('created_at', 'started_at', 'finished_at', 'heartbeat_at', 'lease_until'):
        r[k] = iso(r[k])
    r['label'] = (KINDS.get(r['kind']) or _EXTRA.get(r['kind']) or _test_kinds().get(r['kind']) or {}).get('label', r['kind'])
    if events is not None:
        r['events'] = [{'at': iso(e['at']), 'state': e['state'], 'stage': e['stage'], 'message': e['message']} for e in events]
    return r


def validate_config(kind, config):
    allowed = spec(kind)['config']
    config = dict(config or {})
    unknown = set(config) - set(allowed)
    if unknown:
        raise ValueError(f'Unsupported config for {kind}: {", ".join(sorted(unknown))}')
    for key, kind_type in allowed.items():
        if key in config and not isinstance(config[key], kind_type) or (kind_type is int and isinstance(config.get(key), bool)):
            raise ValueError(f'{key} must be {kind_type.__name__}')
    if kind == 'experiment_replay':
        rid = config.get('run_id')
        if not isinstance(rid, str) or not 8 <= len(rid) <= 80 or not all(ch.isalnum() or ch in '-_:' for ch in rid):
            raise ValueError('run_id required')
    if kind == 'native_fit' and config.get('tasks'):
        from api.ml.tasks import TASKS
        bad = [n for n in config['tasks'].split(',') if n not in TASKS]
        if bad or len(config['tasks']) > 400:
            raise ValueError(f"Unknown tasks: {', '.join(bad[:5])}")
    for key in ('campaign_id', 'op_key'):
        if key in allowed:
            v = config.get(key)
            if not isinstance(v, str) or not 2 <= len(v) <= 80 or not all(ch.isalnum() or ch in '-_:' for ch in v):
                raise ValueError(f'{key} required')
    for key in ('candidate_id', 'comparison_id'):
        if key in allowed:
            v = config.get(key)
            if not isinstance(v, str) or not 8 <= len(v) <= 80 or not all(ch.isalnum() for ch in v):
                raise ValueError(f'{key} required')
    if kind == 'model_comparison':
        from api.ml.tasks import TASKS
        if config.get('task') not in TASKS:
            raise ValueError('task must be a known task')
        f = config.get('factor')
        if f is not None and (not isinstance(f, str) or len(f) > 200 or any(ch in f for ch in '\n\r\x00')):
            raise ValueError('factor must be a recipe name')
    if 'older_than_days' in config and not 1 <= config['older_than_days'] <= 3650:
        raise ValueError('older_than_days must be between 1 and 3650')
    return config


def submit(kind, owner, config=None, idempotency_key=None, source='manual'):
    """Queue a job, or return the existing one.

    Deduplication: an explicit idempotency key (scheduled slots use one) returns the job it names, and a
    manual request identical to a queued or running job returns that job instead of starting a second.
    """
    s = spec(kind)
    config = validate_config(kind, config)
    if not owner:
        raise PermissionError('A job requires an identified owner')
    budget = {'timeout_s': s['timeout'], 'cpu_seconds': s['cpu_seconds'], 'memory_mb': s['memory_mb'],
              'group': s['group'], 'max_running': MAX_RUNNING, 'storage_quota_bytes': STORAGE_QUOTA_BYTES, 'nice': s.get('nice', 0)}
    body = L.canonical(config)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if idempotency_key:
            old = c.execute('SELECT * FROM jobs WHERE idempotency_key=?', (idempotency_key,)).fetchone()
        else:
            old = c.execute("SELECT * FROM jobs WHERE kind=? AND config=? AND state IN ('queued','running') "
                            'ORDER BY created_at LIMIT 1', (kind, body)).fetchone()
        if old:
            c.execute('COMMIT')
            return {'created': False, 'job': view(old),
                    'reason': 'Same scheduled slot already submitted' if idempotency_key else 'An identical job is already queued or running'}
        jid = uuid.uuid4().hex
        c.execute('INSERT INTO jobs(id,kind,owner,source,config,idempotency_key,state,max_attempts,timeout_s,budget,created_at,stage,message)'
                  " VALUES(?,?,?,?,?,?,'queued',?,?,?,?,?,?)",
                  (jid, kind, owner, source, body, idempotency_key, s['max_attempts'], s['timeout'],
                   L.canonical(budget), now(), 'queued', 'Waiting for a worker slot'))
        _event(c, jid, 'queued', 'queued', f'Submitted by {owner} ({source})')
        row = c.execute('SELECT * FROM jobs WHERE id=?', (jid,)).fetchone()
        c.execute('COMMIT')
    return {'created': True, 'job': view(row)}


def find_by_key(idempotency_key):
    """The job submitted under this idempotency key, or None."""
    with connect() as c:
        row = c.execute('SELECT * FROM jobs WHERE idempotency_key=?', (idempotency_key,)).fetchone()
    return view(row) if row is not None else None


def get(job_id, with_events=True):
    with connect() as c:
        row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        ev = c.execute('SELECT * FROM job_events WHERE job_id=? ORDER BY id', (job_id,)).fetchall() if with_events else None
    if row is None:
        raise LookupError('Unknown job')
    return view(row, ev)


def list_jobs(limit=50, state=None, kind=None):
    q, args = 'SELECT * FROM jobs WHERE 1=1', []
    if state:
        q += ' AND state=?'; args.append(state)
    if kind:
        q += ' AND kind=?'; args.append(kind)
    q += ' ORDER BY created_at DESC LIMIT ?'; args.append(max(1, min(int(limit), 500)))
    with connect() as c:
        return [view(r) for r in c.execute(q, args)]


def cancel(job_id, by):
    """Queued jobs are cancelled at once. A running job is flagged; the supervisor kills its process group
    and records `cancelled` only once the process has actually exited."""
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None:
            c.execute('ROLLBACK')
            raise LookupError('Unknown job')
        if row['state'] in TERMINAL:
            c.execute('COMMIT')
            return {'decision': 'rejected', 'reason': f"Job already {row['state']}", 'job': view(row)}
        if row['state'] == 'queued':
            c.execute("UPDATE jobs SET state='cancelled',finished_at=?,cancel_requested=1,cancelled_by=?,stage='cancelled',"
                      "message=? WHERE id=?", (now(), by, f'Cancelled by {by} before it started', job_id))
            _event(c, job_id, 'cancelled', 'cancelled', f'Cancelled by {by} while queued')
            decision = 'applied'
        else:
            c.execute('UPDATE jobs SET cancel_requested=1,cancelled_by=?,message=? WHERE id=?',
                      (by, f'Cancellation requested by {by}; stopping the worker', job_id))
            _event(c, job_id, None, row['stage'], f'Cancellation requested by {by}')
            decision = 'requested'
        row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        c.execute('COMMIT')
    return {'decision': decision, 'job': view(row)}


def storage_bytes():
    total = 0
    if L.ROOT.exists():
        for p in L.ROOT.rglob('*'):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                pass
    return total


def claim(worker, limit=MAX_RUNNING):
    """Atomically move the oldest eligible queued job to running under this worker's lease."""
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        running = c.execute("SELECT kind FROM jobs WHERE state='running'").fetchall()
        if len(running) >= limit:
            c.execute('COMMIT')
            return None
        busy = set()
        for r in running:
            try:
                busy.add(spec(r['kind'])['group'])
            except ValueError:
                pass
        for row in c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created_at").fetchall():
            if spec(row['kind'])['group'] in busy:
                continue
            t = now()
            c.execute("UPDATE jobs SET state='running',attempts=attempts+1,worker=?,started_at=?,heartbeat_at=?,lease_until=?,"
                      "stage='starting',message=?,pid=NULL,pgid=NULL WHERE id=? AND state='queued'",
                      (worker, t, t, t + LEASE_SECONDS, f'Claimed by worker {worker[:8]}', row['id']))
            _event(c, row['id'], 'running', 'starting', f"Attempt {row['attempts'] + 1} of {row['max_attempts']}")
            claimed = c.execute('SELECT * FROM jobs WHERE id=?', (row['id'],)).fetchone()
            c.execute('COMMIT')
            return view(claimed)
        c.execute('COMMIT')
    return None


def _set_process(job_id, worker, pid, pgid):
    with connect() as c:
        c.execute("UPDATE jobs SET pid=?,pgid=? WHERE id=? AND worker=? AND state='running'", (pid, pgid, job_id, worker))


def heartbeat(job_id, worker, stage=None, progress=None, message=None, renew=True):
    """Record progress and, for the supervisor only, renew the lease (fenced by worker id). Returns whether
    cancellation was requested, or None when this worker no longer owns the job (it was recovered elsewhere).

    A job process never renews its own lease: if the supervisor that started it dies, the lease expires and
    recovery kills the orphan and requeues the job, so timeouts and budgets are never left unenforced."""
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None or row['state'] != 'running' or row['worker'] != worker:
            c.execute('COMMIT')
            return None
        t = now()
        sets, args = (['heartbeat_at=?', 'lease_until=?'], [t, t + LEASE_SECONDS]) if renew else (['heartbeat_at=?'], [t])
        if stage is not None:
            sets.append('stage=?'); args.append(stage[:80])
        if progress is not None:
            sets.append('progress=?'); args.append(max(0.0, min(1.0, float(progress))))
        if message is not None:
            sets.append('message=?'); args.append(message[:600])
        c.execute(f'UPDATE jobs SET {",".join(sets)} WHERE id=?', (*args, job_id))
        if stage is not None and stage != row['stage']:
            _event(c, job_id, None, stage, message)
        c.execute('COMMIT')
        return bool(row['cancel_requested'])


def finish(job_id, worker, state, result=None, error=None, message=None):
    """Settle a job. Fenced: a worker that lost its lease cannot overwrite the recovered job."""
    assert state in TERMINAL
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        n = c.execute(f"UPDATE jobs SET state=?,finished_at=?,stage=?,result=?,error=?,message=COALESCE(?,message),lease_until=NULL"
                      " WHERE id=? AND worker=? AND state='running'",
                      (state, now(), state, None if result is None else json.dumps(result, default=str, allow_nan=False),
                       (error or None) and error[:1000], message, job_id, worker)).rowcount
        if n:
            _event(c, job_id, state, state, error or message)
        c.execute('COMMIT')
    return bool(n)


def kill_group(pgid, grace=KILL_GRACE_SECONDS):
    """SIGTERM the whole process group, then SIGKILL whatever is still there."""
    if not pgid or pgid == os.getpgid(0):
        return False
    # macOS reports EPERM for a group whose members are all zombies; treat that as already stopped.
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return True
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return True
        time.sleep(0.1)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return True


def recover(t=None):
    """Requeue (or mark interrupted) running jobs whose lease expired, killing any abandoned process group."""
    t = t or now()
    out = []
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        rows = c.execute("SELECT * FROM jobs WHERE state='running' AND (lease_until IS NULL OR lease_until<?)", (t,)).fetchall()
        for row in rows:
            if row['pgid']:
                try:
                    os.killpg(row['pgid'], signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            if row['cancel_requested']:
                state, msg = 'cancelled', 'Cancelled; the worker was lost before it confirmed'
            elif row['attempts'] < row['max_attempts']:
                state, msg = 'queued', f"Worker lost (lease expired); retry {row['attempts'] + 1} of {row['max_attempts']}"
            else:
                state, msg = 'interrupted', f"Worker lost after {row['attempts']} attempt(s); not retried further"
            c.execute('UPDATE jobs SET state=?,worker=NULL,pid=NULL,pgid=NULL,lease_until=NULL,stage=?,message=?,finished_at=?'
                      ' WHERE id=?', (state, state, msg, None if state == 'queued' else t, row['id']))
            _event(c, row['id'], state, state, msg)
            out.append({'id': row['id'], 'state': state})
        c.execute('COMMIT')
    return out


def _rss_mb(pid):
    try:
        import psutil
        proc = psutil.Process(pid)
        return sum(p.memory_info().rss for p in [proc] + proc.children(recursive=True)) / 1024 ** 2
    except Exception:  # noqa: BLE001 — psutil missing or the process just exited
        try:
            out = subprocess.run(['ps', '-o', 'rss=', '-p', str(pid)], capture_output=True, text=True, timeout=2).stdout
            return float(out.strip() or 0) / 1024
        except Exception:  # noqa: BLE001
            return 0.0


def _limits(budget):
    def apply():
        import resource
        os.environ['OMP_NUM_THREADS'] = '1'
        try:
            cpu = int(budget['cpu_seconds'])
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 5))
        except (ValueError, OSError):
            pass
        try:
            if budget.get('nice'):
                os.nice(int(budget['nice']))   # long fits yield the CPU to the API and other interactive work
        except (ValueError, OSError):
            pass
    return apply


class Supervisor:
    """Claims queued jobs, starts each in its own session, renews leases, and enforces cancel/timeout/memory."""

    def __init__(self, max_running=MAX_RUNNING, poll=POLL_SECONDS, schedules=False):
        # Only the application's supervisor (start_supervisor) reconciles schedules and incidents; a supervisor built
        # for a test, drill or one-off execution never submits scheduled work into whatever root it runs against.
        self.schedules = schedules
        self.worker = f'{os.uname().nodename}:{os.getpid()}:{uuid.uuid4().hex[:8]}'
        self.max_running = max_running
        self.poll = poll
        self.children = {}
        self.stop_event = threading.Event()
        self.thread = None
        self.last_tick = None
        self.started_at = now()

    def start(self):
        recover()
        self.thread = threading.Thread(target=self.loop, name='ml-job-supervisor', daemon=True)
        self.thread.start()
        return self

    def loop(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 — the supervisor must survive one bad tick
                import logging
                logging.getLogger(__name__).warning('[ml-jobs] supervisor tick failed: %s', exc)
            self.stop_event.wait(self.poll)

    def tick(self):
        self.last_tick = now()
        _write_heartbeat(self)
        # Renew our own live children before recovering expired leases. After the machine sleeps, every lease has
        # lapsed by the wall clock, but our worker is only suspended, not lost: recovering first killed it (1 Dec 2026,
        # the 07:00 monthly ML fit, twice, during the Mac's overnight sleep). A child that has really died is still
        # caught by _watch below.
        for job_id, child in list(self.children.items()):
            if child['proc'].poll() is None and not child['killed']:
                try:
                    heartbeat(job_id, self.worker)
                except Exception:                                       # noqa: BLE001 — recovery decides below
                    pass
        recover()
        # Schedules and incidents ride on the same supervisor, about once a minute.
        if self.schedules and now() - getattr(self, '_ops_at', 0) >= 60:
            self._ops_at = now()
            try:
                from api.ml import operations
                operations.tick()
                operations.evaluate_incidents()
            except Exception as exc:  # noqa: BLE001 — operations must not stop job execution
                import logging
                logging.getLogger(__name__).warning('[ml-jobs] operations tick failed: %s', exc)
        for job_id, child in list(self.children.items()):
            self._watch(job_id, child)
        while len(self.children) < self.max_running:
            job = claim(self.worker, self.max_running)
            if job is None:
                break
            self._launch(job)

    def _launch(self, job):
        if storage_bytes() > job['budget']['storage_quota_bytes']:
            finish(job['id'], self.worker, 'failed', error='Storage budget exceeded: research directory is over its quota. '
                   'Run artifact retention (dry run first) or raise ML_RESEARCH_STORAGE_QUOTA_BYTES.')
            return
        log = (L.ROOT / 'job_logs')
        log.mkdir(parents=True, exist_ok=True)
        stream = (log / f"{job['id']}.log").open('ab')
        env = {**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'ML_RESEARCH_ROOT': str(L.ROOT)}
        proc = subprocess.Popen([sys.executable, '-m', 'api.ml.jobs', 'run', job['id'], self.worker], cwd=PROJECT,
                                env=env, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True,
                                preexec_fn=_limits(job['budget']))
        stream.close()
        _set_process(job['id'], self.worker, proc.pid, proc.pid)
        self.children[job['id']] = {'proc': proc, 'started': time.monotonic(), 'job': job, 'killed': None}

    def _watch(self, job_id, child):
        proc, job = child['proc'], child['job']
        code = proc.poll()
        if code is not None:
            # The child normally settles itself. If it died without doing so, say how.
            reason = child['killed'] or f'Worker exited with code {code} without reporting a result'
            state = 'cancelled' if child['killed'] == 'cancelled' else 'failed'
            if child['killed'] and child['killed'].startswith('Timeout'):
                state = 'failed'
            finish(job_id, self.worker, state, error=None if state == 'cancelled' else reason,
                   message='Cancelled; worker and its child processes stopped' if state == 'cancelled' else None)
            # The process group may hold grandchildren (the evaluator) that outlived the leader.
            kill_group(proc.pid, grace=1)
            self.children.pop(job_id, None)
            return
        flag = heartbeat(job_id, self.worker)
        elapsed = time.monotonic() - child['started']
        if child['killed']:
            return
        if flag is None:
            child['killed'] = 'Lease lost to another worker'
        elif flag:
            child['killed'] = 'cancelled'
        elif elapsed > job['budget']['timeout_s']:
            child['killed'] = f"Timeout after {int(job['budget']['timeout_s'])}s; worker and evaluator processes stopped"
        elif _rss_mb(proc.pid) > job['budget']['memory_mb']:
            child['killed'] = f"Memory budget exceeded ({job['budget']['memory_mb']} MB); worker stopped"
        if child['killed']:
            threading.Thread(target=kill_group, args=(proc.pid,), daemon=True).start()

    def stop(self, timeout=10):
        """Graceful shutdown: stop claiming, kill children, and release their leases so the next start
        requeues them (counted as an attempt) instead of leaving them looking alive."""
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout)
        for job_id, child in list(self.children.items()):
            kill_group(child['proc'].pid, grace=3)
            with connect() as c:
                c.execute("UPDATE jobs SET lease_until=0,message='API shut down while running; will be recovered on next start'"
                          " WHERE id=? AND worker=? AND state='running'", (job_id, self.worker))
        self.children.clear()
        recover()


_supervisor = None


def _write_heartbeat(sup):
    try:
        (L.ROOT / 'supervisor.json').write_text(json.dumps({'worker': sup.worker, 'at': now(), 'pid': os.getpid(),
                                                            'running': list(sup.children)}))
    except OSError:
        pass


def start_supervisor():
    global _supervisor
    if _supervisor is None:
        # MACRO_NO_BACKGROUND=1 (tests, the isolated drill) keeps scheduled work off unless ML_SCHEDULES=1 asks for it.
        quiet = os.getenv('MACRO_NO_BACKGROUND') == '1' or bool(os.getenv('PYTEST_CURRENT_TEST'))
        _supervisor = Supervisor(schedules=os.getenv('ML_SCHEDULES', '0' if quiet else '1') == '1').start()
    return _supervisor


def stop_supervisor():
    global _supervisor
    if _supervisor is not None:
        _supervisor.stop()
        _supervisor = None


_storage_memo = {'at': 0.0, 'root': None, 'bytes': 0}


def _storage_cached(ttl=30.0):
    """Directory size for display (walking the research tree on every job-list read was its main cost). The quota
    check before a job starts still measures exactly."""
    if _storage_memo['root'] != str(L.ROOT) or time.monotonic() - _storage_memo['at'] > ttl:
        _storage_memo.update(at=time.monotonic(), root=str(L.ROOT), bytes=storage_bytes())
    return _storage_memo['bytes']


def health():
    """Queue and worker health for the operations view and `/api/health`-style checks."""
    with connect() as c:
        counts = {r['state']: r['n'] for r in c.execute('SELECT state,count(*) n FROM jobs GROUP BY state')}
        oldest = c.execute("SELECT min(created_at) FROM jobs WHERE state='queued'").fetchone()[0]
        recent_failures = [view(r) for r in c.execute(
            "SELECT * FROM jobs WHERE state IN ('failed','interrupted') ORDER BY finished_at DESC LIMIT 5")]
    beat = None
    try:
        beat = json.loads((L.ROOT / 'supervisor.json').read_text())
    except (OSError, ValueError):
        pass
    alive = bool(beat and now() - beat['at'] < LEASE_SECONDS)
    used = _storage_cached()
    return {'worker': {'alive': alive, 'last_heartbeat': iso(beat['at']) if beat else None,
                       'pid': beat.get('pid') if beat else None, 'in_this_process': _supervisor is not None,
                       'running': beat.get('running', []) if beat else []},
            'queue': {s: counts.get(s, 0) for s in STATES},
            'oldest_queued_age_s': None if oldest is None else round(now() - oldest),
            'recent_failures': [{'id': f['id'], 'kind': f['kind'], 'state': f['state'], 'error': f['error'] or f['message'],
                                 'finished_at': f['finished_at']} for f in recent_failures],
            'storage': {'used_bytes': used, 'quota_bytes': STORAGE_QUOTA_BYTES, 'share': round(used / STORAGE_QUOTA_BYTES, 4)},
            'limits': {'max_running': MAX_RUNNING, 'lease_seconds': LEASE_SECONDS,
                       'memory': 'Polled resident memory of the job and its children; RLIMIT_AS is not enforceable on macOS',
                       'cpu': 'RLIMIT_CPU per job process'},
            'kinds': {k: {'label': v['label'], 'timeout_s': v['timeout'], 'max_attempts': v['max_attempts'],
                          'roles': list(v['roles']), 'config': {n: t.__name__ for n, t in v['config'].items()}}
                      for k, v in KINDS.items()}}


class Cancelled(Exception):
    pass


class Progress:
    """Handed to a handler: `progress(stage, fraction, message)` records progress and raises `Cancelled`
    when an operator asked to stop, so a handler can stop between steps cleanly."""

    def __init__(self, job_id, worker):
        self.job_id, self.worker = job_id, worker

    def __call__(self, stage, fraction=None, message=None):
        flag = heartbeat(self.job_id, self.worker, stage, fraction, message, renew=False)
        if flag is None:
            raise Cancelled('This worker no longer owns the job')
        if flag:
            raise Cancelled('Cancellation requested')


def run_child(job_id, worker):
    import importlib
    job = get(job_id, with_events=False)
    if job['state'] != 'running' or job['worker'] != worker:
        return 0
    module, _, fn = spec(job['kind'])['handler'].partition(':')
    progress = Progress(job_id, worker)
    try:
        progress('running', 0.0, 'Started')
        result = getattr(importlib.import_module(module), fn)(job['config'], progress, job)
        finish(job_id, worker, 'completed', result=result, message='Completed')
    except Cancelled as exc:
        finish(job_id, worker, 'cancelled', message=str(exc))
    except BaseException as exc:  # noqa: BLE001 — every failure is recorded with a reason
        finish(job_id, worker, 'failed', error=f'{type(exc).__name__}: {str(exc)[:400]}')
    return 0


if __name__ == '__main__':
    if len(sys.argv) >= 4 and sys.argv[1] == 'run':
        root = os.environ.get('ML_RESEARCH_ROOT')
        if root:
            L.ROOT = Path(root)
        from dotenv import load_dotenv
        load_dotenv(PROJECT / '.env')
        import socket
        socket.setdefaulttimeout(15)
        sys.exit(run_child(sys.argv[2], sys.argv[3]))
    print('usage: python -m api.ml.jobs run <job_id> <worker>', file=sys.stderr)
    sys.exit(2)
