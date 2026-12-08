"""Published results of the native task models, written only by the durable `native_fit` worker.

Why this exists: the native fits used to run inside the API process (a request thread and the post-restart warm-up),
holding the GIL for minutes, so health and task reads stalled for up to 26 s. Fits now run as `native_fit` jobs in a
separate, budgeted process (api/ml/jobs.py); the API only reads what they publish here.

Publication contract
* Payloads are content-addressed JSON files written to a temporary name and renamed into place; the pointer row is
  updated inside one `BEGIN IMMEDIATE` transaction. A reader sees the old result or the new one, never a mixture.
* Each publication carries the job's *generation* (the job's submission time). A worker whose generation is older than
  the published one is rejected, so a slow, failed, cancelled or superseded worker cannot overwrite a newer result.
  Every attempt, accepted or not, is appended to `publications` (append-only).
* Each result carries a *compatibility key* over the task definition (inputs, answer delay, horizon) and the model and
  feature code. A result whose key differs from the current one is never served: the page says why and a refit is
  queued.

States a reader can see: `fresh` (fitted this UTC month, compatible), `stale` (compatible, fitted in an earlier
month — still served, labelled), `incompatible` (definitions changed — not served), `none` (never fitted).
Provenance kept with each result: fit month, information cutoff (`as_of_inputs`), job id, generation, training time and
the issue time of the forecasts that fit logged. Reading a result never logs a forecast.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from api.ml import research_ledger as L

PROJECT = Path(__file__).resolve().parents[2]
CODE = ('api/ml/tasks.py', 'api/ml/features.py', 'api/ml/panel.py')   # engine: engine.model_definition_digest()
_read_cache = {}
_cache_lock = threading.Lock()
_schema_ready = set()
_pointers = {'key': None, 'rows': {}}
_compat = {}


@contextmanager
def connect():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    p = L.ROOT / 'native_results.sqlite'
    fresh = str(p) not in _schema_ready or not p.exists()
    c = connect_db(p, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    if fresh:
        _schema(c)
        _schema_ready.add(str(p))
    try:
        yield c
    finally:
        c.close()


def _schema(c):
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('''CREATE TABLE IF NOT EXISTS results (task TEXT PRIMARY KEY, compat TEXT, month TEXT, info_cutoff TEXT, job_id TEXT,
                 generation REAL, trained_at TEXT, published_at TEXT, path TEXT, digest TEXT, fit_seconds REAL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS publications (id INTEGER PRIMARY KEY, task TEXT, job_id TEXT, generation REAL, compat TEXT,
                 outcome TEXT, reason TEXT, at TEXT)''')
    c.execute("CREATE TRIGGER IF NOT EXISTS publications_append_only BEFORE UPDATE ON publications BEGIN SELECT RAISE(ABORT,'append-only'); END")


def _now():
    return datetime.now(timezone.utc)


def month_now():
    return _now().strftime('%Y-%m')


def _code_digest():
    h = hashlib.sha256()
    for rel in CODE:
        p = PROJECT / rel
        h.update(rel.encode())
        h.update(p.read_bytes() if p.exists() else b'missing')
    return h.hexdigest()


def compatibility(task):
    """Identity of everything a published result depends on except the data values themselves. Computed once per
    process: it describes the code this process loaded (a worker started after an edit reports the new identity, and the
    API serves that result only after it is restarted onto the same code)."""
    key = (task.name, tuple(task.features), task.known_after)
    if key not in _compat:
        _compat[key] = _compatibility(task)
    return _compat[key]


def _compatibility(task):
    from api.ml.forecast_contract import HORIZON, target_version
    body = {'task': task.name, 'features': list(task.features), 'known_after': task.known_after,
            'horizon': HORIZON.get(task.name), 'target': target_version(), 'code': _code_digest(),
            'models': __import__('api.ml.engine', fromlist=['model_definition_digest']).model_definition_digest()}
    return L.digest(body)[:24]


def publish(task_name, data, *, job_id, generation, compat, trained_at=None, fit_seconds=None):
    """Atomically publish one task's result. Returns {'outcome': 'published'|'rejected', 'reason'}."""
    stamp = _now().isoformat(timespec='seconds')
    body = json.dumps(data, default=str, sort_keys=True, allow_nan=False).encode()
    digest = hashlib.sha256(body).hexdigest()
    folder = L.ROOT / 'native_results'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{task_name}-{digest[:20]}.json'
    if not path.exists():
        tmp = folder / f'.{path.name}.{os.getpid()}.tmp'
        tmp.write_bytes(body)
        os.replace(tmp, path)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old = c.execute('SELECT * FROM results WHERE task=?', (task_name,)).fetchone()
        reason = None
        if old is not None and old['generation'] is not None and float(old['generation']) > float(generation):
            reason = f"a newer fit (job {str(old['job_id'])[:8]}) is already published"
        if reason:
            c.execute('INSERT INTO publications(task,job_id,generation,compat,outcome,reason,at) VALUES(?,?,?,?,?,?,?)',
                      (task_name, job_id, generation, compat, 'rejected', reason, stamp))
            c.execute('COMMIT')
            return {'outcome': 'rejected', 'reason': reason}
        c.execute('INSERT OR REPLACE INTO results VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                  (task_name, compat, data.get('month'), data.get('as_of_inputs'), job_id, generation, trained_at or stamp, stamp,
                   str(path.relative_to(L.ROOT)), digest, fit_seconds))
        c.execute('INSERT INTO publications(task,job_id,generation,compat,outcome,reason,at) VALUES(?,?,?,?,?,?,?)',
                  (task_name, job_id, generation, compat, 'published', None, stamp))
        c.execute('COMMIT')
    return {'outcome': 'published', 'reason': None, 'digest': digest}


def _db_stamp():
    out = []
    for suffix in ('', '-wal'):
        try:
            st = (L.ROOT / f'native_results.sqlite{suffix}').stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return (str(L.ROOT), tuple(out))


def pointer(task_name):
    """The published pointer row; re-read only when the results database changed (a stat, not a query, per call)."""
    stamp = _db_stamp()
    with _cache_lock:
        if _pointers['key'] == stamp:
            r = _pointers['rows'].get(task_name)
            return dict(r) if r else None
    with connect() as c:
        rows = {r['task']: dict(r) for r in c.execute('SELECT * FROM results')}
    with _cache_lock:
        _pointers.update(key=stamp, rows=rows)
    r = rows.get(task_name)
    return dict(r) if r else None


def read(task):
    """{'state', 'data' (None unless servable), 'meta'} for one task. Never fits, never logs a forecast."""
    p = pointer(task.name)
    if p is None:
        return {'state': 'none', 'data': None, 'meta': None}
    meta = {k: p[k] for k in ('month', 'info_cutoff', 'job_id', 'generation', 'trained_at', 'published_at', 'digest', 'fit_seconds')}
    current = compatibility(task)
    if p['compat'] != current:
        return {'state': 'incompatible', 'data': None, 'meta': {**meta, 'reason': 'Task, target or model definitions changed since this '
                'result was fitted; it is not served until a compatible refit completes.'}}
    with _cache_lock:
        data = _read_cache.get(p['digest'])
    if data is None:
        try:
            data = json.loads((L.ROOT / p['path']).read_bytes())
        except (OSError, ValueError):
            return {'state': 'none', 'data': None, 'meta': {**meta, 'reason': 'Published payload missing or unreadable'}}
        with _cache_lock:
            if len(_read_cache) > 32:
                _read_cache.clear()
            _read_cache[p['digest']] = data
    return {'state': 'fresh' if p['month'] == month_now() else 'stale', 'data': data, 'meta': meta}


def publications(limit=50):
    with connect() as c:
        return [dict(r) for r in c.execute('SELECT * FROM publications ORDER BY id DESC LIMIT ?', (limit,))]
