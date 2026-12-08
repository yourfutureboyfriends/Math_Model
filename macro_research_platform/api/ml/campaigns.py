"""Research campaigns: frozen definitions, transactional budgets, a restricted-outcome vault and audited disclosure.

State lives in `evaluation.sqlite` (mutable, transactional); every state change is also appended to the research
ledger as audit evidence.

States
------
open        registering candidates (slots are claimed atomically, up to the frozen candidate budget)
sealed      membership frozen and the statistical allocation persisted; outcomes still restricted
evaluating  a final-evaluation reservation is active
disclosed   final results disclosed (evaluation budget spent); the cohort is released, labelled as disclosed
closed      closed without disclosure; the cohort is released, labelled as never evaluated
invalidated the cohort was exposed or misused; released, labelled exposed, never called untouched
legacy      created before frozen definitions existed; history kept, evaluation refused (open a new campaign)

Access policy (authoritative for the whole ML research path)
-----------------------------------------------------------
A target month is *restricted* for a task while any campaign in open/sealed/evaluating/legacy covers it. Then:
* raw labels are removed from every non-final read (`research_inputs.targets`), including scoring;
* shadow scoring still collects each matured outcome, but writes it to the vault (`vault` table) instead of the
  public ledger, so aggregates, calibration, coverage, gate cohorts, reports, rankings, exports and retraining —
  which all read the public ledger — cannot see it or anything derived from it;
* only the final-evaluation job reads the vault, after reserving budget, and publishes through `disclosures`.
When no active campaign restricts a month any longer, vaulted outcomes are released to the ledger with their
original observation time and the reason. Overlapping campaigns keep a month restricted until all release it.

Boundary: these are application controls. Outcome labels are public economic data; nothing here stops a privileged
operator reading them elsewhere, or reading the SQLite files directly.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import hashlib
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from api.ml import research_ledger as L

STAGES = ('exploratory', 'historically_validated', 'awaiting_prospective_outcomes', 'finally_evaluated', 'eligible', 'held')
RESTRICTIVE = ('open', 'sealed', 'evaluating', 'legacy')
OP_LIVE = ('reserved', 'running', 'read')
IMPLEMENTATION_FILES = ('forecast_contract.py', 'promotion_gate.py', 'campaigns.py')


class Hold(ValueError):
    """A request the frozen rules cannot support right now; nothing was changed."""


class Stale(ValueError):
    """The caller acted on state that changed, or on an operation it no longer owns."""


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _stamp(now=None):
    return _now(now).isoformat(timespec='seconds')


def _shift(month, n):
    v = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f'{v // 12:04d}-{v % 12 + 1:02d}'


def implementation_digest():
    here = Path(__file__).parent
    return {name: hashlib.sha256((here / name).read_bytes()).hexdigest() for name in IMPLEMENTATION_FILES}


@contextmanager
def connect():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    c = connect_db(L.ROOT / 'evaluation.sqlite', timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('''CREATE TABLE IF NOT EXISTS campaigns (id TEXT PRIMARY KEY, name TEXT, owner TEXT, state TEXT NOT NULL,
                 frozen TEXT, frozen_digest TEXT, created_at TEXT, sealed_at TEXT, ended_at TEXT, end_reason TEXT,
                 exposure TEXT, version INTEGER NOT NULL DEFAULT 0)''')
    c.execute('''CREATE TABLE IF NOT EXISTS members (campaign_id TEXT, slot INTEGER, candidate_id TEXT, model_digest TEXT,
                 task TEXT, registered_by TEXT, registered_at TEXT, PRIMARY KEY(campaign_id, slot), UNIQUE(campaign_id, candidate_id))''')
    c.execute('''CREATE TABLE IF NOT EXISTS operations (op_key TEXT PRIMARY KEY, campaign_id TEXT, eval_index INTEGER, state TEXT,
                 owner TEXT, job_id TEXT, requested_by TEXT, created_at TEXT, updated_at TEXT, read_at TEXT, result TEXT,
                 error TEXT, UNIQUE(campaign_id, eval_index))''')
    c.execute('''CREATE TABLE IF NOT EXISTS disclosures (id INTEGER PRIMARY KEY, campaign_id TEXT, op_key TEXT, scope TEXT,
                 by TEXT, at TEXT)''')
    c.execute("CREATE TRIGGER IF NOT EXISTS disclosures_append_only BEFORE UPDATE ON disclosures BEGIN SELECT RAISE(ABORT,'append-only'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS disclosures_no_delete BEFORE DELETE ON disclosures BEGIN SELECT RAISE(ABORT,'append-only'); END")
    c.execute('''CREATE TABLE IF NOT EXISTS vault (identity TEXT PRIMARY KEY, task TEXT, origin TEXT, candidate_id TEXT,
                 payload TEXT NOT NULL, stored_at TEXT)''')
    c.execute("CREATE TRIGGER IF NOT EXISTS vault_append_only BEFORE UPDATE ON vault BEGIN SELECT RAISE(ABORT,'append-only'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS vault_no_delete BEFORE DELETE ON vault BEGIN SELECT RAISE(ABORT,'append-only'); END")
    # Statistical allocation ledger shared with the promotion gate: one row per (family, candidate order, attempt).
    c.execute('''CREATE TABLE IF NOT EXISTS alpha (family TEXT, candidate_id TEXT, rank INTEGER, attempt INTEGER, alpha REAL NOT NULL,
                 evidence_digest TEXT, purpose TEXT, claimed_at TEXT, result TEXT, PRIMARY KEY(family, candidate_id, attempt),
                 UNIQUE(family, candidate_id, evidence_digest))''')
    c.execute('CREATE TABLE IF NOT EXISTS ranks (family TEXT, candidate_id TEXT, rank INTEGER, assigned_at TEXT, PRIMARY KEY(family, candidate_id), UNIQUE(family, rank))')
    c.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)')
    _migrate_legacy(c)
    try:
        yield c
    finally:
        c.close()


def _migrate_legacy(c):
    """Round-2 campaigns lived only as ledger events without frozen definitions. Import them once as `legacy`."""
    if c.execute("SELECT 1 FROM meta WHERE key='legacy_import'").fetchone():
        return
    c.execute('BEGIN IMMEDIATE')
    if not c.execute("SELECT 1 FROM meta WHERE key='legacy_import'").fetchone():
        n = 0
        for r in L.events('campaign_opened', 10000):
            if r.get('frozen'):
                continue
            closed = any(x['identity'] == r['identity'] for x in L.events('campaign_closed', 10000))
            invalid = any(x['identity'] == r['identity'] for x in L.events('campaign_invalidated', 10000))
            state = 'invalidated' if invalid else 'closed' if closed else 'legacy'
            n += c.execute('INSERT OR IGNORE INTO campaigns(id,name,owner,state,frozen,frozen_digest,created_at,exposure) VALUES(?,?,?,?,?,?,?,?)',
                           (r['identity'], r.get('name'), r.get('opened_by'), state,
                            json.dumps({'legacy': True, 'tasks': r.get('tasks', []), 'final_start': r.get('final_start'),
                                        'final_end': r.get('final_start'), 'recorded': {k: r.get(k) for k in ('policy_version', 'policy_digest', 'protocol')}}),
                            None, r['recorded_at'], 'Legacy campaign: frozen policy, pairing and implementation definitions were not recorded; '
                            'evaluation is refused. Open a new campaign.')).rowcount
        c.execute("INSERT INTO meta VALUES('legacy_import', ?)", (json.dumps({'imported': n, 'at': _stamp()}),))
    c.execute('COMMIT')


def _audit(kind, identity, payload):
    L.append(kind, identity, payload)


# ── access policy ──────────────────────────────────────────────────────────────
def restricted_windows():
    with connect() as c:
        rows = c.execute('SELECT id, state, frozen FROM campaigns').fetchall()
    out = []
    for r in rows:
        if r['state'] not in RESTRICTIVE:
            continue
        f = json.loads(r['frozen'] or '{}')
        for task in f.get('tasks', []):
            if f.get('final_start'):
                out.append({'campaign_id': r['id'], 'task': task, 'from': f['final_start'], 'to': f.get('final_end') or '9999-12'})
    return out


def restricted(task, origin, windows=None):
    return any(w['task'] == task and w['from'] <= origin <= w['to'] for w in (windows if windows is not None else restricted_windows()))


def restricted_from(task):
    starts = [w['from'] for w in restricted_windows() if w['task'] == task]
    return min(starts) if starts else None


def guard(task, labels):
    """Remove restricted target months from any non-final label read."""
    windows = [w for w in restricted_windows() if w['task'] == task]
    if not windows:
        return labels
    return {m: y for m, y in labels.items() if not restricted(task, m, windows)}


def mask_months(task, months, values):
    """For display APIs that list outcomes by month: restricted months become None, with the count masked."""
    windows = [w for w in restricted_windows() if w['task'] == task]
    if not windows:
        return values, 0
    out, n = [], 0
    for m, v in zip(months, values):
        if restricted(task, m, windows) and v is not None:
            out.append(None); n += 1
        else:
            out.append(v)
    return out, n


def vault_outcome(identity, task, origin, candidate_id, payload):
    """Store a matured restricted outcome inside the evaluation boundary (idempotent, immutable)."""
    with connect() as c:
        c.execute('INSERT OR IGNORE INTO vault VALUES(?,?,?,?,?,?)', (identity, task, origin, candidate_id,
                  json.dumps(payload, sort_keys=True), _stamp()))


def vaulted_identities():
    with connect() as c:
        return {r[0] for r in c.execute('SELECT identity FROM vault')}


def vault_counts():
    """Counts only (no values): how many restricted outcomes are held, per task. Calendar facts, not performance."""
    with connect() as c:
        return {r['task']: r['n'] for r in c.execute('SELECT task, count(*) n FROM vault GROUP BY task')}


def release(reason):
    """Publish vaulted outcomes whose months no active campaign restricts any longer."""
    windows = restricted_windows()
    published = {r['identity'] for r in L.events('outcome', 100000)}
    with connect() as c:
        rows = c.execute('SELECT * FROM vault').fetchall()
    n = 0
    for r in rows:
        if r['identity'] in published or restricted(r['task'], r['origin'], windows):
            continue
        L.append('outcome', r['identity'], {**json.loads(r['payload']), 'released_from_vault': reason, 'vaulted_at': r['stored_at']})
        n += 1
    return n


# ── campaign lifecycle ─────────────────────────────────────────────────────────
def _row(c, cid):
    r = c.execute('SELECT * FROM campaigns WHERE id=?', (cid,)).fetchone()
    if r is None:
        raise LookupError('Unknown campaign')
    return r


def view(cid):
    with connect() as c:
        r = _row(c, cid)
        members = [dict(m) for m in c.execute('SELECT * FROM members WHERE campaign_id=? ORDER BY slot', (cid,))]
        ops = [dict(o) for o in c.execute('SELECT * FROM operations WHERE campaign_id=? ORDER BY eval_index', (cid,))]
        disclosures = [dict(d) for d in c.execute('SELECT * FROM disclosures WHERE campaign_id=? ORDER BY id', (cid,))]
        alpha = [dict(a) for a in c.execute("SELECT family,candidate_id,rank,attempt,alpha,purpose,claimed_at FROM alpha WHERE family=?", ('campaign:' + cid,))]
    f = json.loads(r['frozen'] or '{}')
    budgets = f.get('budgets', {})
    spent = [o for o in ops if o['state'] in ('read', 'completed')]
    out = {'campaign_id': cid, 'name': r['name'], 'owner': r['owner'], 'state': r['state'], 'created_at': r['created_at'],
           'sealed_at': r['sealed_at'], 'ended_at': r['ended_at'], 'end_reason': r['end_reason'], 'exposure': r['exposure'],
           'version': r['version'], 'frozen_digest': r['frozen_digest'], 'legacy': bool(f.get('legacy')),
           'tasks': f.get('tasks', []), 'final_start': f.get('final_start'), 'final_end': f.get('final_end'),
           'development_through': f.get('development_through'), 'budgets': budgets,
           'policy_version': (f.get('policy') or {}).get('version') or (f.get('recorded') or {}).get('policy_version'),
           'policy_digest': (f.get('policy') or {}).get('digest'), 'protocol': f.get('protocol'),
           'implementation': f.get('implementation'), 'incumbent_rule': f.get('incumbent_rule'), 'stopping_rule': f.get('stopping_rule'),
           'members': members, 'candidates': [m['candidate_id'] for m in members],
           'remaining': {'candidates': max(0, budgets.get('max_candidates', 0) - len(members)) if r['state'] == 'open' else 0,
                         'evaluations': max(0, budgets.get('max_final_evaluations', 0) - len([o for o in ops if o['state'] in OP_LIVE + ('completed',)])),
                         'alpha_unclaimed': round(sum(a['alpha'] for a in alpha if a['purpose'] == 'reserved'), 6)},
           'alpha_allocation': alpha, 'operations': [{k: v for k, v in o.items() if k != 'result'} for o in ops],
           'disclosures': [{**d, 'scope': json.loads(d['scope'])} for d in disclosures],
           'restricted': r['state'] in RESTRICTIVE, 'untouched': r['state'] in ('open', 'sealed', 'evaluating') and not spent and not r['exposure'],
           'vaulted_outcomes': None}
    # Final results only when disclosure happened; never inferred from vault contents.
    if r['state'] in ('disclosed',) or any(o['state'] == 'completed' for o in ops):
        out['results'] = [json.loads(o['result']) for o in ops if o['state'] == 'completed' and o['result']]
    return out


def get(cid):
    return view(cid)


def list_campaigns():
    try:
        reconcile()
    except Exception:  # noqa: BLE001 — listing must not fail because a job record is unreadable
        pass
    with connect() as c:
        ids = [r['id'] for r in c.execute('SELECT id FROM campaigns ORDER BY created_at DESC')]
    return [view(i) for i in ids]


def open_campaign(name, tasks, by, *, max_candidates=3, max_final_evaluations=1, final_months=24, search_budget=None, now=None):
    """Freeze every definition the final evaluation will use, and the budgets."""
    from api.ml import data_contracts, factor_discovery, forecast_contract as FC
    from api.ml.factor_evaluation import PROTOCOL
    from api.ml.tasks import TASKS
    if not by:
        raise PermissionError('Opening a campaign requires an identified user')
    unknown = [t for t in tasks if t not in TASKS]
    if not tasks or unknown:
        raise ValueError(f'Unknown or empty task list: {unknown}')
    if not 1 <= int(max_candidates) <= 10 or not 1 <= int(max_final_evaluations) <= 3 or not 6 <= int(final_months) <= 60:
        raise ValueError('Budgets out of range (candidates 1-10, final evaluations 1-3, final cohort 6-60 months)')
    month = _now(now).strftime('%Y-%m')
    policy = FC.policy()
    runs = L.events('run_finished', 1)
    final_start = _shift(month, 1)
    frozen = {'tasks': sorted(tasks), 'opened_month': month, 'development_through': _shift(month, -1),
              'final_start': final_start, 'final_end': _shift(final_start, int(final_months) - 1),
              'policy': policy, 'pairing': policy['forecast_pairing'],
              'targets': {t: {**data_contracts.target_contract(TASKS[t]), 'horizon_months': FC.HORIZON.get(t)} for t in sorted(tasks)},
              'target_version': FC.target_version(), 'protocol': PROTOCOL, 'research_code': factor_discovery.code_digests(),
              'implementation': implementation_digest(),
              'universe': {'tasks': sorted(tasks), 'input_digest': runs[0].get('input_digest') if runs else None,
                           'candidate_universe': runs[0].get('candidate_universe') if runs else None,
                           'members': 'Frozen shadow candidates for these tasks, enrolled before final_start'},
              'budgets': {'max_candidates': int(max_candidates), 'max_final_evaluations': int(max_final_evaluations),
                          'search': search_budget or {'batch_size': factor_discovery.BATCH_SIZE},
                          'family_alpha': policy['statistics']['family_alpha']},
              'incumbent_rule': 'The serving incumbent recorded at sealing; its own forecasts under the frozen pairing contract.',
              'stopping_rule': (f"One confirmatory evaluation per allowed attempt, only when every member has at least "
                                f"{policy['statistics']['minimum_paired_origins']} paired target months whose outcomes have matured "
                                f"(by calendar), or after the final cohort's last month has matured; membership seals no later than final_start.")}
    digest = L.digest(frozen)
    cid = digest[:16]
    stamp = _stamp(now)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM campaigns WHERE id=?', (cid,)).fetchone():
            c.execute('COMMIT')
            return view(cid)
        # A window that overlaps a cohort another campaign already disclosed or exposed is not untouched.
        exposure = None
        for r in c.execute("SELECT id, state, frozen FROM campaigns WHERE state IN ('disclosed','invalidated')").fetchall():
            f = json.loads(r['frozen'] or '{}')
            if set(f.get('tasks', [])) & set(tasks) and f.get('final_start') and f['final_start'] <= frozen['final_end'] and (f.get('final_end') or '9999') >= final_start:
                exposure = f"Overlaps the cohort of campaign {r['id']} ({r['state']})"
        c.execute('INSERT INTO campaigns(id,name,owner,state,frozen,frozen_digest,created_at,exposure) VALUES(?,?,?,?,?,?,?,?)',
                  (cid, str(name)[:120], by, 'open', json.dumps(frozen, sort_keys=True), digest, stamp, exposure))
        c.execute('COMMIT')
    _audit('campaign_opened', cid, {'name': str(name)[:120], 'opened_by': by, 'frozen_digest': digest, 'frozen': True,
                                    'tasks': frozen['tasks'], 'final_start': final_start, 'final_end': frozen['final_end'],
                                    'policy_version': policy['version'], 'exposure': exposure})
    return view(cid)


def register_candidate(cid, candidate_id, by, now=None):
    """Claim one candidate slot atomically. The artifact's model digest is bound to the slot."""
    from api.ml import factor_serving, lifecycle
    rec = next((r for r in L.events('candidate', 100000) if r['identity'] == candidate_id), None)
    if rec is None:
        raise ValueError('Unknown candidate')
    try:
        factor_serving.bundle(candidate_id)
    except (LookupError, ValueError, KeyError) as exc:
        raise ValueError(f'Candidate artifact does not verify: {exc}')
    if candidate_id in lifecycle.retired():
        raise ValueError('Candidate is retired')
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        r = _row(c, cid)
        f = json.loads(r['frozen'] or '{}')
        existing = c.execute('SELECT * FROM members WHERE campaign_id=? AND candidate_id=?', (cid, candidate_id)).fetchone()
        if existing:
            c.execute('COMMIT')
            if existing['model_digest'] != rec['model_digest']:
                raise Stale('Registered artifact digest differs from the current record under this identity')
            return view(cid)
        if r['state'] != 'open':
            c.execute('ROLLBACK'); raise Hold(f"Campaign is {r['state']}; membership is sealed")
        if _now(now).strftime('%Y-%m') >= f['final_start']:
            c.execute('ROLLBACK'); raise Hold('The final cohort has started; membership is sealed')
        if rec['specification']['task'] not in f['tasks']:
            c.execute('ROLLBACK'); raise ValueError('Candidate task is outside the campaign')
        if rec.get('enrolled_month') and rec['enrolled_month'] >= f['final_start']:
            c.execute('ROLLBACK'); raise ValueError('Candidate was enrolled after the final cohort started')
        n = c.execute('SELECT count(*) FROM members WHERE campaign_id=?', (cid,)).fetchone()[0]
        if n >= f['budgets']['max_candidates']:
            c.execute('ROLLBACK'); raise Hold('Candidate budget for this campaign is spent')
        c.execute('INSERT INTO members VALUES(?,?,?,?,?,?,?)', (cid, n + 1, candidate_id, rec['model_digest'],
                  rec['specification']['task'], by, _stamp(now)))
        c.execute('UPDATE campaigns SET version=version+1 WHERE id=?', (cid,))
        c.execute('COMMIT')
    _audit('campaign_candidate', f'{cid}:{candidate_id}', {'campaign_id': cid, 'candidate_id': candidate_id, 'slot': n + 1,
                                                           'model_digest': rec['model_digest'], 'by': by})
    return view(cid)


def seal(cid, by, expected_version=None, now=None):
    """Freeze membership and persist the fixed statistical allocation before any restricted outcome is read."""
    from api.ml import lifecycle
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        r = _row(c, cid)
        if r['state'] == 'sealed':
            c.execute('COMMIT'); return view(cid)
        if r['state'] != 'open':
            c.execute('ROLLBACK'); raise Hold(f"Campaign is {r['state']}")
        if expected_version is not None and int(expected_version) != r['version']:
            c.execute('ROLLBACK'); raise Stale('Campaign membership changed since this view was loaded')
        members = c.execute('SELECT * FROM members WHERE campaign_id=? ORDER BY slot', (cid,)).fetchall()
        if not members:
            c.execute('ROLLBACK'); raise Hold('No registered candidate to seal')
        f = json.loads(r['frozen'])
        e = f['budgets']['max_final_evaluations']
        each = f['budgets']['family_alpha'] / (len(members) * e)  # fixed finite allocation: sums to family_alpha
        stamp = _stamp(now)
        for m in members:
            for k in range(1, e + 1):
                c.execute('INSERT INTO alpha(family,candidate_id,rank,attempt,alpha,purpose,claimed_at) VALUES(?,?,?,?,?,?,?)',
                          ('campaign:' + cid, m['candidate_id'], m['slot'], k, each, 'reserved', stamp))
        incumbents = {t: lifecycle.incumbent(t).get('identity') for t in f['tasks']}
        f['sealed_incumbents'] = incumbents
        c.execute("UPDATE campaigns SET state='sealed', sealed_at=?, version=version+1, frozen=? WHERE id=?",
                  (stamp, json.dumps(f, sort_keys=True), cid))
        c.execute('COMMIT')
    _audit('campaign_sealed', cid, {'by': by, 'at': stamp, 'members': [m['candidate_id'] for m in members],
                                    'alpha_each': each, 'incumbents': incumbents})
    return view(cid)


def _pairs_ready(f, members, now):
    """Stopping rule check from forecasts and the calendar only — no outcome is read."""
    from api.ml import forecast_contract as FC
    month = _now(now).strftime('%Y-%m')
    window = f['pairing']['issue_window_days']
    final_matured = all(_shift(f['final_end'], f['targets'][t]['known_after_months']) < month for t in f['tasks'])
    counts = {}
    for m in members:
        fc = [r for r in L.events('forecast', 100000) if r['candidate_id'] == m['candidate_id']]
        ka = f['targets'][m['task']]['known_after_months']
        ok = [r for r in fc if f['final_start'] <= r['origin'] <= f['final_end'] and _shift(r['origin'], ka) < month
              and not FC.eligibility(FC.factor_forecast(r, r.get('model_digest')), window_days=window, target=f['target_version'])]
        counts[m['candidate_id']] = len(ok)
    enough = all(n >= f['policy']['statistics']['minimum_paired_origins'] for n in counts.values())
    return enough or final_matured, counts, final_matured


def reserve_evaluation(cid, op_key, by, now=None):
    """Reserve one final evaluation (idempotent by op_key) and queue the durable job that performs it."""
    from api.ml import jobs
    if not op_key or len(op_key) > 80 or not all(ch.isalnum() or ch in '-_:' for ch in op_key):
        raise ValueError('A valid idempotency key is required')
    reconcile()  # a reservation whose job died before reading must not keep holding the budget
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        existing = c.execute('SELECT * FROM operations WHERE op_key=?', (op_key,)).fetchone()
        if existing:
            c.execute('COMMIT')
            if existing['campaign_id'] != cid:
                raise Stale('Idempotency key belongs to another campaign')
            return {'operation': dict(existing), 'created': False, 'campaign': view(cid)}
        r = _row(c, cid)
        f = json.loads(r['frozen'] or '{}')
        if r['state'] == 'legacy' or f.get('legacy'):
            c.execute('ROLLBACK'); raise Hold('Legacy campaign without frozen definitions; open a new campaign')
        if r['state'] not in ('sealed',):
            c.execute('ROLLBACK'); raise Hold(f"Campaign is {r['state']}; only a sealed campaign can be evaluated")
        if implementation_digest() != f['implementation']:
            c.execute('ROLLBACK')
            raise Hold('The evaluation implementation changed since the campaign was frozen; the frozen rules cannot be applied. Open a new campaign.')
        used = c.execute(f"SELECT count(*) FROM operations WHERE campaign_id=? AND state IN ({','.join('?' * len(OP_LIVE))},'completed')",
                         (cid, *OP_LIVE)).fetchone()[0]
        if used >= f['budgets']['max_final_evaluations']:
            c.execute('ROLLBACK'); raise Hold('Final-evaluation budget is spent')
        members = [dict(m) for m in c.execute('SELECT * FROM members WHERE campaign_id=?', (cid,))]
        ready, counts, _ = _pairs_ready(f, members, now)
        if not ready:
            c.execute('ROLLBACK')
            raise Hold(f'Stopping rule not met: matured, eligible paired months per member {counts}; nothing was read and no budget was used')
        index = c.execute('SELECT coalesce(max(eval_index),0)+1 FROM operations WHERE campaign_id=?', (cid,)).fetchone()[0]
        stamp = _stamp(now)
        c.execute('INSERT INTO operations(op_key,campaign_id,eval_index,state,requested_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',
                  (op_key, cid, index, 'reserved', by, stamp, stamp))
        c.execute("UPDATE campaigns SET state='evaluating', version=version+1 WHERE id=?", (cid,))
        c.execute('COMMIT')
    out = jobs.submit('campaign_evaluation', by, {'campaign_id': cid, 'op_key': op_key}, idempotency_key='campaign_eval:' + op_key, source='manual')
    with connect() as c:
        c.execute('UPDATE operations SET job_id=? WHERE op_key=?', (out['job']['id'], op_key))
    _audit('campaign_reservation', op_key, {'campaign_id': cid, 'eval_index': index, 'by': by, 'job': out['job']['id']})
    with connect() as c:
        op = dict(c.execute('SELECT * FROM operations WHERE op_key=?', (op_key,)).fetchone())
    return {'operation': op, 'created': True, 'campaign': view(cid)}


def _transition(op_key, actor, allowed, new, **fields):
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        op = c.execute('SELECT * FROM operations WHERE op_key=?', (op_key,)).fetchone()
        if op is None or op['state'] not in allowed or (actor is not None and op['owner'] not in (actor, None) and 'claim' not in fields):
            c.execute('ROLLBACK')
            raise Stale(f"Operation {op_key} is {op['state'] if op else 'missing'} or owned by another worker")
        sets = ['state=?', 'updated_at=?'] + [f'{k}=?' for k in fields if k != 'claim']
        vals = [new, _stamp()] + [v for k, v in fields.items() if k != 'claim']
        c.execute(f"UPDATE operations SET {','.join(sets)} WHERE op_key=?", (*vals, op_key))
        c.execute('COMMIT')
        return dict(op)


def run_evaluation(op_key, owner, progress=None, now=None):
    """Worker side. Claims the operation, marks the budget consumed *before* reading restricted outcomes, computes
    with the frozen definitions outside any write lock, and publishes only while it still owns the operation."""
    from api.ml import forecast_contract as FC, lifecycle, promotion_gate
    op = _transition(op_key, owner, ('reserved', 'running', 'read'), 'running', owner=owner, claim=True)
    cid = op['campaign_id']
    with connect() as c:
        r = _row(c, cid)
        members = [dict(m) for m in c.execute('SELECT * FROM members WHERE campaign_id=? ORDER BY slot', (cid,))]
    f = json.loads(r['frozen'])
    if implementation_digest() != f['implementation']:
        fail_evaluation(op_key, owner, 'Evaluation implementation changed after reservation')
        raise Hold('Evaluation implementation changed after reservation')
    for m in members:
        rec = next((x for x in L.events('candidate', 100000) if x['identity'] == m['candidate_id']), None)
        if rec is None or rec['model_digest'] != m['model_digest']:
            fail_evaluation(op_key, owner, f"Registered artifact {m['candidate_id']} no longer matches its sealed digest")
            raise Hold('Registered artifact changed')
    # Point of no return: from here the restricted cohort is read, so the evaluation budget is spent.
    _transition(op_key, owner, ('running', 'read'), 'read', read_at=_stamp(now))
    _audit('campaign_access', op_key, {'campaign_id': cid, 'owner': owner, 'scope': 'restricted outcomes of sealed members',
                                       'at': _stamp(now)})
    if progress:
        progress('evaluating', .5, 'Evaluating sealed members on the restricted cohort with frozen rules')
    with connect() as c:
        vault = [json.loads(v['payload']) for v in c.execute('SELECT payload FROM vault WHERE candidate_id IN (%s)'
                 % ','.join('?' * len(members)), [m['candidate_id'] for m in members])]
        alpha_rows = {(a['candidate_id'], a['attempt']): a for a in c.execute(
            "SELECT * FROM alpha WHERE family=?", ('campaign:' + cid,))}
    results = []
    for m in members:
        rec = next(x for x in L.events('candidate', 100000) if x['identity'] == m['candidate_id'])
        task = m['task']
        incumbent = (f.get('sealed_incumbents') or {}).get(task) or 'native:' + task + ':champion'
        model = incumbent.split(':', 2)[2] if incumbent.startswith('native:') else incumbent
        inc_rows = lifecycle.incumbent_log(task, model)
        forecasts = [x for x in L.events('forecast', 100000) if x['candidate_id'] == m['candidate_id']]
        outcomes = {o['origin']: o['target'] for o in vault + L.events('outcome', 100000) if o.get('candidate_id') == m['candidate_id']}
        paired = FC.pair([FC.factor_forecast(x, rec['model_digest']) for x in forecasts], inc_rows, outcomes, now=now,
                         window_days=f['pairing']['issue_window_days'], known_after=f['targets'][task]['known_after_months'])
        pairs = [p for p in paired['pairs'] if f['final_start'] <= p['origin'] <= f['final_end']]
        a = alpha_rows.get((m['candidate_id'], op['eval_index']))
        test = promotion_gate.core_test(pairs, horizon=f['targets'][task]['horizon_months'], stats=f['policy']['statistics'],
                                        alpha=a['alpha'] if a else None)
        results.append({'candidate_id': m['candidate_id'], 'task': task, 'incumbent': incumbent, 'final_pairs': len(pairs),
                        'exclusions': paired['exclusions'], 'test': test, 'alpha_attempt': op['eval_index']})
    result = {'campaign_id': cid, 'eval_index': op['eval_index'], 'frozen_digest': r['frozen_digest'],
              'policy_version': f['policy']['version'], 'results': results, 'at': _stamp(now),
              'note': 'Confirmatory evaluation under the campaign’s frozen definitions. Bootstrap bounds are approximate under dependence.'}
    publish(op_key, owner, result, now)
    return result


def publish(op_key, owner, result, now=None):
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        op = c.execute('SELECT * FROM operations WHERE op_key=?', (op_key,)).fetchone()
        if op is None or op['state'] != 'read' or op['owner'] != owner:
            c.execute('ROLLBACK')
            raise Stale('This worker no longer owns the evaluation; result not published')
        cid = op['campaign_id']
        f = json.loads(_row(c, cid)['frozen'])
        c.execute("UPDATE operations SET state='completed', result=?, updated_at=? WHERE op_key=?", (json.dumps(result, default=str), _stamp(now), op_key))
        for res in result['results']:
            c.execute("UPDATE alpha SET purpose='used', evidence_digest=?, result=? WHERE family=? AND candidate_id=? AND attempt=?",
                      (L.digest(res['test']), res['test'].get('status'), 'campaign:' + cid, res['candidate_id'], op['eval_index']))
        c.execute('INSERT INTO disclosures(campaign_id,op_key,scope,by,at) VALUES(?,?,?,?,?)',
                  (cid, op_key, json.dumps({'members': [x['candidate_id'] for x in result['results']], 'eval_index': op['eval_index'],
                                            'months': [f['final_start'], f['final_end']]}), op['requested_by'], _stamp(now)))
        done = c.execute("SELECT count(*) FROM operations WHERE campaign_id=? AND state='completed'", (cid,)).fetchone()[0]
        final = done >= f['budgets']['max_final_evaluations']
        c.execute('UPDATE campaigns SET state=?, version=version+1, ended_at=?, end_reason=? WHERE id=?',
                  ('disclosed' if final else 'sealed', _stamp(now) if final else None, 'Final-evaluation budget spent' if final else None, cid))
        c.execute('COMMIT')
    _audit('campaign_disclosure', op_key, {'campaign_id': cid, 'result_digest': L.digest(result), 'final': final})
    if final:
        release(f'campaign {cid} disclosed')


def fail_evaluation(op_key, owner, error):
    """Before the read: the reservation is released and the budget refunded (nothing was seen). After the read: the
    operation stays `read` (budget spent) and can be resumed by a new attempt; it is never refunded."""
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        op = c.execute('SELECT * FROM operations WHERE op_key=?', (op_key,)).fetchone()
        if op is None or (owner is not None and op['owner'] not in (owner, None)):
            c.execute('ROLLBACK'); return None
        if op['state'] in ('reserved', 'running'):
            c.execute("UPDATE operations SET state='released', error=?, updated_at=? WHERE op_key=?", (str(error)[:300], _stamp(), op_key))
            c.execute("UPDATE campaigns SET state='sealed', version=version+1 WHERE id=? AND state='evaluating'", (op['campaign_id'],))
            refunded = True
        else:
            c.execute('UPDATE operations SET error=?, updated_at=? WHERE op_key=?', (str(error)[:300], _stamp(), op_key))
            refunded = False
        c.execute('COMMIT')
    _audit('campaign_operation_failed', f'{op_key}:{_stamp()}', {'op_key': op_key, 'error': str(error)[:300], 'refunded': refunded})
    return refunded


def reconcile():
    """Settle operations whose job ended without settling them (restart, crash, cancellation)."""
    from api.ml import jobs
    with connect() as c:
        live = [dict(o) for o in c.execute(f"SELECT * FROM operations WHERE state IN ({','.join('?' * len(OP_LIVE))})", OP_LIVE)]
    out = []
    for op in live:
        try:
            job = jobs.get(op['job_id'], with_events=False) if op['job_id'] else None
        except LookupError:
            job = None
        if job and job['state'] in ('queued', 'running'):
            continue
        if op['state'] == 'read':
            out.append({'op_key': op['op_key'], 'state': 'read', 'action': 'resume required; budget remains spent'})
            continue
        if job is None and op['state'] == 'reserved':
            continue  # job not yet attached
        fail_evaluation(op['op_key'], None, f"Job {op['job_id']} ended {job['state'] if job else 'missing'} before reading the cohort")
        out.append({'op_key': op['op_key'], 'state': 'released'})
    return out


def resume_evaluation(op_key, by):
    """Resume an evaluation that read the cohort but did not publish (same budget, same frozen rules)."""
    from api.ml import jobs
    with connect() as c:
        op = c.execute('SELECT * FROM operations WHERE op_key=?', (op_key,)).fetchone()
    if op is None or op['state'] != 'read':
        raise Hold('Only an evaluation that already read the cohort and did not publish can be resumed')
    if op['job_id']:
        try:
            current = jobs.get(op['job_id'], with_events=False)
        except LookupError:
            current = None
        if current and current['state'] in ('queued', 'running'):
            raise Hold('The evaluation job is still queued or running; resume only after it has stopped')
    tries = len([j for j in jobs.list_jobs(200, kind='campaign_evaluation') if j['config'].get('op_key') == op_key])
    if tries >= 3:
        raise Hold('Resume limit reached; investigate the failure')
    out = jobs.submit('campaign_evaluation', by, {'campaign_id': op['campaign_id'], 'op_key': op_key},
                      idempotency_key=f'campaign_eval:{op_key}:resume{tries}', source='manual')
    with connect() as c:
        c.execute('UPDATE operations SET job_id=? WHERE op_key=?', (out['job']['id'], op_key))
    return out


def _end(cid, by, state, reason, expected_version=None):
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        r = _row(c, cid)
        if r['state'] in ('disclosed', 'closed', 'invalidated'):
            c.execute('ROLLBACK'); raise Hold(f"Campaign is already {r['state']}")
        if expected_version is not None and int(expected_version) != r['version']:
            c.execute('ROLLBACK'); raise Stale('Campaign changed since this view was loaded')
        if state == 'closed' and c.execute("SELECT 1 FROM operations WHERE campaign_id=? AND state IN ('reserved','running','read')", (cid,)).fetchone():
            c.execute('ROLLBACK'); raise Hold('An evaluation is in progress; wait for it or invalidate the campaign')
        c.execute('UPDATE campaigns SET state=?, ended_at=?, end_reason=?, exposure=CASE WHEN ?=\'invalidated\' THEN ? ELSE exposure END, version=version+1 WHERE id=?',
                  (state, _stamp(), str(reason)[:300], state, str(reason)[:300], cid))
        c.execute("UPDATE alpha SET purpose='forfeited' WHERE family=? AND purpose='reserved'", ('campaign:' + cid,))
        c.execute('COMMIT')
    _audit('campaign_' + state, cid, {'by': by, 'at': _stamp(), 'reason': str(reason)[:300]})
    release(f'campaign {cid} {state}')
    return view(cid)


def close(cid, by, reason, expected_version=None):
    return _end(cid, by, 'closed', reason, expected_version)


def invalidate(cid, by, reason, expected_version=None):
    return _end(cid, by, 'invalidated', reason, expected_version)


def final_evaluate(cid, by, now=None):
    """Back-compatible single call: reserve with a key derived from the campaign's next evaluation slot."""
    c = view(cid)
    index = len([o for o in c['operations'] if o['state'] in OP_LIVE + ('completed',)]) + 1
    return reserve_evaluation(cid, f'{cid}:eval{index}', by, now)


def job_evaluate(config, progress, job):
    owner = f"{job['id']}:{job['attempts']}"
    return run_evaluation(config['op_key'], owner, progress)


def candidate_stage(evaluation=None, candidate=None, gate=None):
    """Exploratory → historically validated → awaiting prospective outcomes → finally evaluated → eligible / held."""
    if candidate is None:
        status = (evaluation or {}).get('status')
        return 'historically_validated' if status == 'needs prospective validation' else 'exploratory'
    if gate is not None and gate.get('eligible'):
        return 'eligible'
    with connect() as c:
        done = c.execute("SELECT 1 FROM operations o JOIN members m ON m.campaign_id=o.campaign_id WHERE m.candidate_id=? AND o.state='completed'",
                         (candidate['identity'],)).fetchone()
    if done:
        return 'finally_evaluated'
    reqs = {r['key']: r['status'] for r in (gate or {}).get('requirements', [])}
    if reqs.get('incumbent_cohort') != 'passed' or reqs.get('statistical_policy') == 'missing':
        return 'awaiting_prospective_outcomes'
    return 'held'


# ── sequential allocation for the non-campaign promotion path ──────────────────
SUMMABLE = 6 / math.pi ** 2  # Σ_{k≥1} 1/k² = π²/6, so Σ_k Σ_j (6/π²)² / (k² j²) = 1


def family_rank(family, candidate_id, now=None):
    """Persist a candidate's arrival order in a hypothesis family (assigned once, before outcomes are inspected)."""
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        r = c.execute('SELECT rank FROM ranks WHERE family=? AND candidate_id=?', (family, candidate_id)).fetchone()
        if r:
            c.execute('COMMIT'); return r['rank']
        k = c.execute('SELECT coalesce(max(rank),0)+1 FROM ranks WHERE family=?', (family,)).fetchone()[0]
        c.execute('INSERT INTO ranks VALUES(?,?,?,?)', (family, candidate_id, k, _stamp(now)))
        c.execute('COMMIT')
        return k


def claim_alpha(family, candidate_id, evidence_digest, family_alpha, compute):
    """Claim the next sequential allocation α·(6/π²)²/(k²·j²) for this candidate, or reuse the claim already made for
    identical evidence. `compute(alpha)` runs outside the lock; the claim row is written first, so concurrent
    requests cannot take the same attempt, and the sum over all candidates and attempts never exceeds family_alpha."""
    k = family_rank(family, candidate_id)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old = c.execute('SELECT * FROM alpha WHERE family=? AND candidate_id=? AND evidence_digest=?',
                        (family, candidate_id, evidence_digest)).fetchone()
        if old:
            c.execute('COMMIT')
            if old['result']:
                return {**json.loads(old['result']), 'reused': True}
            raise Stale('An identical test is in progress')
        j = c.execute('SELECT coalesce(max(attempt),0)+1 FROM alpha WHERE family=? AND candidate_id=?', (family, candidate_id)).fetchone()[0]
        alpha = family_alpha * SUMMABLE ** 2 / (k * k * j * j)
        c.execute('INSERT INTO alpha(family,candidate_id,rank,attempt,alpha,evidence_digest,purpose,claimed_at) VALUES(?,?,?,?,?,?,?,?)',
                  (family, candidate_id, k, j, alpha, evidence_digest, 'confirmatory', _stamp()))
        c.execute('COMMIT')
    try:
        result = {**compute(alpha), 'rank': k, 'attempt': j, 'alpha': alpha, 'family': family}
    except Exception:
        with connect() as c:  # a computation that failed before producing a result does not keep the slot hostage
            c.execute("UPDATE alpha SET result=? WHERE family=? AND candidate_id=? AND attempt=?",
                      (json.dumps({'status': 'error', 'reason': 'test computation failed'}), family, candidate_id, j))
        raise
    with connect() as c:
        c.execute('UPDATE alpha SET result=? WHERE family=? AND candidate_id=? AND attempt=?', (json.dumps(result, default=str), family, candidate_id, j))
    return result


def preview_alpha(family, candidate_id, family_alpha):
    """The allocation the next confirmatory attempt would receive (nothing is claimed)."""
    with connect() as c:
        r = c.execute('SELECT rank FROM ranks WHERE family=? AND candidate_id=?', (family, candidate_id)).fetchone()
        k = r['rank'] if r else c.execute('SELECT coalesce(max(rank),0)+1 FROM ranks WHERE family=?', (family,)).fetchone()[0]
        j = c.execute('SELECT coalesce(max(attempt),0)+1 FROM alpha WHERE family=? AND candidate_id=?', (family, candidate_id)).fetchone()[0]
    return {'rank': k, 'attempt': j, 'alpha': family_alpha * SUMMABLE ** 2 / (k * k * j * j)}


def family_budget(family):
    with connect() as c:
        rows = [dict(r) for r in c.execute('SELECT * FROM alpha WHERE family=?', (family,))]
    return {'family': family, 'claimed': sum(r['alpha'] for r in rows), 'claims': len(rows)}
