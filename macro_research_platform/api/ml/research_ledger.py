"""Append-only research evidence and immutable content-addressed inputs."""
from __future__ import annotations
from api.core.app_db import connect as connect_db
from contextlib import contextmanager
import hashlib
import json
import os
import tempfile
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# ML_RESEARCH_ROOT isolates fixtures and job children; real evidence lives in the default folder.
ROOT=Path(os.environ.get('ML_RESEARCH_ROOT') or Path(__file__).resolve().parents[2]/'data/processed/factor_research')


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@contextmanager
def connect():
    ROOT.mkdir(parents=True,exist_ok=True)
    c=connect_db(ROOT/'ledger.sqlite',timeout=30,isolation_level=None)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, identity TEXT NOT NULL, recorded_at TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(kind,identity))')
    c.execute('CREATE INDEX IF NOT EXISTS ix_events_kind_id ON events(kind, id DESC)')
    c.execute("CREATE TRIGGER IF NOT EXISTS no_event_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'Evidence is append-only'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS no_event_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'Evidence is append-only'); END")
    try:
        yield c
    finally:c.close()


def append(kind,identity,payload):
    """Record one immutable fact. Re-recording the same fact is a no-op; contradicting it is an error.

    The read-then-write is wrapped in BEGIN IMMEDIATE so two concurrent workers cannot both pass the
    duplicate check and have one die on the UNIQUE constraint.
    """
    body=canonical(payload)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old=c.execute('SELECT payload FROM events WHERE kind=? AND identity=?',(kind,identity)).fetchone()
        if not old:
            c.execute('INSERT INTO events(kind,identity,recorded_at,payload) VALUES(?,?,?,?)',
                      (kind,identity,datetime.now(timezone.utc).isoformat(),body))
        c.execute('COMMIT')
    # Raised outside the transaction so the conflict is never masked by a rollback failure.
    if old and old['payload']!=body:raise ValueError('Immutable evidence conflict')
    return not old


def events(kind,limit=100):
    with connect() as c:
        return [{'identity':r['identity'],'recorded_at':r['recorded_at'],**json.loads(r['payload'])}
                for r in c.execute('SELECT * FROM events WHERE kind=? ORDER BY id DESC LIMIT ?',(kind,limit))]


def count_events(kind) -> int:
    """Fast indexed count without deserializing JSON payloads."""
    with connect() as c:
        row = c.execute('SELECT COUNT(*) AS n FROM events WHERE kind=?', (kind,)).fetchone()
        return int(row['n']) if row else 0


def latest_event(kind, identity=None):
    """Fetch only the most recent event (or a single identity) via indexed lookup."""
    with connect() as c:
        if identity is not None:
            r = c.execute('SELECT * FROM events WHERE kind=? AND identity=? LIMIT 1', (kind, identity)).fetchone()
        else:
            r = c.execute('SELECT * FROM events WHERE kind=? ORDER BY id DESC LIMIT 1', (kind,)).fetchone()
        if not r:
            return None
        return {'identity': r['identity'], 'recorded_at': r['recorded_at'], **json.loads(r['payload'])}


def snapshot(value):
    body=canonical(value);key=hashlib.sha256(body.encode()).hexdigest()
    folder=ROOT/'snapshots';folder.mkdir(parents=True,exist_ok=True)
    path=folder/(key+'.json')
    # Publish only a fully flushed file. A hard link is an atomic create-if-absent,
    # so concurrent writers cannot overwrite an existing immutable artifact.
    fd, temporary = tempfile.mkstemp(prefix='.snapshot-', dir=folder)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_text(encoding='utf-8') != body:
                raise ValueError('Snapshot integrity failure')
    finally:
        os.unlink(temporary)
    return key


def interrupted():
    """Runs that were started and never settled: a worker killed mid-scan, or a host that stopped.

    The ledger cannot know why, and does not guess. It reports the run ids so an operator can tell an
    interrupted scan apart from one that simply has not run yet.
    """
    started={r['identity']:r['recorded_at'] for r in events('run_started',1000)}
    settled={r['identity'] for r in events('run_finished',1000)}|{r['identity'] for r in events('run_failed',1000)}
    return [{'run_id':k,'started_at':v} for k,v in sorted(started.items(),key=lambda kv:kv[1]) if k not in settled][-5:]


def summary():
    with connect() as c:counts={r[0]:r[1] for r in c.execute('SELECT kind,count(*) FROM events GROUP BY kind')}
    # Run reports carry every evaluation (megabytes); the summary is polled, so it carries only run metadata.
    # Full evaluations are served per run by /api/v1/ml/experiments/{run_id}.
    runs=[{'identity':r['identity'],'recorded_at':r['recorded_at'],'run_at':r.get('run_at'),'run_id':r.get('run_id'),
           'result_count':len(r.get('results') or []),'tested_factors':r.get('tested_factors')} for r in events('run_finished',10)]
    return {'counts':counts,'recent_runs':runs,'recent_failures':events('run_failed',10)+events('worker_failed',10),
            'interrupted_runs':interrupted(),
            'invented_recipes':events('agent_recipes',10),'sources':events('source_version',30),'source_batches':events('source_batch',10),
            'source_rejections':events('source_rejected',10),
            'forecasts':events('forecast',24),'abstentions':events('abstention',24),'hypotheses':events('agent_proposals',5),
            'agent_failures':events('agent_unavailable',5)+events('agent_recipe_failure',5),
            'candidates':events('candidate',24),'evaluations':events('shadow_score',24),'outcomes':events('outcome',24),
            'label_revisions':events('label_revision',24),
            'retirements':events('retirement',10),'transitions':events('transition',10),'holds':events('hold',10),
            'policy':'Append-only research evidence. Shadow scores cannot change a production champion.'}
