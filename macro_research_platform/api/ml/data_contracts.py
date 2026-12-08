"""Versioned data and target contracts for the research workflow.

Every series that enters factor research gets a contract: provider and series id, units, frequency,
seasonal adjustment, transform, applied lag, observation period, availability class, licensing, a
content-addressed version, and quality checks (missingness, freshness, non-finite values).

Availability classes are stated, never implied:

* ``point_in_time_vintage``  first-published values (ALFRED payroll vintages): what was known then.
* ``market_unrevised``       market prices that are not revised after the fact (index closes, yields).
* ``revised_lagged``         today's revised history shifted by a publication lag. A research
                             approximation; it does **not** reconstruct what was available historically.
* ``synthetic_fixture``      generated test data; never mixed with real evidence.

The receipt log turns the platform into its own point-in-time archive from now on: the first time a
value for (series, period) is seen it is recorded with the receipt time, and any later different value
is recorded separately as a revision. History before the first receipt remains revised history.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from api.ml import research_ledger as L

SCHEMA_VERSION = 'data-contract-v1'
FRED_TERMS = 'FRED terms of use (https://fred.stlouisfed.org/docs/api/terms_of_use.html): attribution; no raw redistribution'
FED_PUBLIC = 'Federal Reserve Board public data'
YAHOO_TERMS = 'Yahoo Finance: personal/research use; no redistribution'
STALE_MONTHS = 4
MAX_INTERIOR_GAP = 0.05
# Documented source facts that explain missing months. They never change a quality verdict; they say why it failed.
SOURCE_NOTES = {
    'sent_d6': ('FRED UMCSENT: the Michigan survey was published quarterly (with early irregular gaps) before January 1978, '
                'and FRED marks every other month of those years as missing. No monthly source exists for that period '
                '(FRED UMCSENT1 holds the same 92 quarterly values). The 6-month change also needs 6 months of monthly '
                'history, so it is continuous from 1978-08.'),
}

# key -> (provider, series id, units, frequency, seasonal adjustment, transform, lag months, class, licence,
#          typical release delay in months after the period ends)
_C = {
    'ts': ('Federal Reserve Board', 'GSW zero-coupon curve', 'pp', 'M (monthly mean of daily)', 'not applicable', '10Y-3M spread', 0, 'market_unrevised', FED_PUBLIC, 0),
    'ntfs': ('Federal Reserve Board', 'GSW zero-coupon curve', 'pp', 'M', 'not applicable', 'near-term forward spread (Engstrom-Sharpe)', 0, 'market_unrevised', FED_PUBLIC, 0),
    'ebp': ('Federal Reserve Board', 'Gilchrist-Zakrajsek EBP', 'pp', 'M', 'not applicable', 'level', 1, 'revised_lagged', FED_PUBLIC, 1),
    'pay6': ('ALFRED', 'PAYEMS (first release)', '% ann.', 'M', 'SA', '6-month annualised growth of first-published payrolls', 1, 'point_in_time_vintage', FRED_TERMS, 1),
    'baa': ('FRED', 'BAA minus GS10', 'pp', 'M', 'not applicable', 'spread', 1, 'market_unrevised', FRED_TERMS, 0),
    'spx6': ('Yahoo Finance', '^GSPC', '%', 'M (monthly mean of daily)', 'not applicable', '6-month log change', 1, 'market_unrevised', YAHOO_TERMS, 0),
    'spx_vol3': ('Yahoo Finance', '^GSPC', '% ann.', 'M (month-end)', 'not applicable', '63-day realised volatility', 1, 'market_unrevised', YAHOO_TERMS, 0),
    'usd6': ('Yahoo Finance', 'DX-Y.NYB', '%', 'M', 'not applicable', '6-month log change', 1, 'market_unrevised', YAHOO_TERMS, 0),
    'y10': ('FRED', 'GS10', '%', 'M', 'not applicable', 'level', 1, 'market_unrevised', FRED_TERMS, 0),
    'y10_d3': ('FRED', 'GS10', 'pp', 'M', 'not applicable', '3-month change', 1, 'market_unrevised', FRED_TERMS, 0),
    'ff': ('FRED', 'FEDFUNDS', '%', 'M', 'not applicable', 'level', 1, 'market_unrevised', FRED_TERMS, 0),
    'cpi_yoy': ('FRED', 'CPIAUCSL', '%', 'M', 'SA', 'year-on-year change', 1, 'revised_lagged', FRED_TERMS, 1),
    'cpi_d3': ('FRED', 'CPIAUCSL', 'pp', 'M', 'SA', '3-month change of y/y', 1, 'revised_lagged', FRED_TERMS, 1),
    'unemp_d6': ('FRED', 'UNRATE', 'pp', 'M', 'SA', '6-month change', 1, 'revised_lagged', FRED_TERMS, 1),
    'oil6': ('FRED', 'WTISPLC', '%', 'M', 'NSA', '6-month log change', 1, 'revised_lagged', FRED_TERMS, 1),
    'sent_d6': ('FRED', 'UMCSENT', 'pts', 'M', 'NSA', '6-month change', 1, 'revised_lagged', FRED_TERMS, 1),
}
_PREFIX = {
    'ri_ml_context/': ('FRED / Federal Reserve (context cache)', 'revised_lagged', FRED_TERMS),
    'ri_ml_extended/': ('FRED (extended cache)', 'revised_lagged', FRED_TERMS),
    'ri_ml_text/': ('FRED / SF Fed text indices', 'revised_lagged', 'FRED terms; SF Fed public data'),
    'discovered/': ('FRED (admitted by source discovery)', 'revised_lagged', FRED_TERMS),
    'synthetic/': ('Synthetic fixture', 'synthetic_fixture', 'Generated test data'),
}
CLASS_NOTE = {
    'point_in_time_vintage': 'First-published values; matches what was known at the time.',
    'market_unrevised': 'Market prices are not revised; timing follows the stated lag.',
    'revised_lagged': 'Revised history shifted by a publication lag. A research approximation, not historical availability.',
    'synthetic_fixture': 'Synthetic test data. Never real evidence.',
}


def _number(month):
    return int(month[:4]) * 12 + int(month[5:7])


def describe(key):
    if key in _C:
        p, sid, units, freq, sa, transform, lag, klass, licence, delay = _C[key]
        return {'provider': p, 'series_id': sid, 'units': units, 'frequency': freq, 'seasonal_adjustment': sa,
                'transform': transform, 'lag_months': lag, 'availability': klass, 'licence': licence,
                'typical_release_delay_months': delay}
    for prefix, (p, klass, licence) in _PREFIX.items():
        if key.startswith(prefix):
            sid = key[len(prefix):]
            return {'provider': p, 'series_id': sid[2:] if sid.startswith('x_') else sid, 'units': None, 'frequency': 'M',
                    'seasonal_adjustment': None, 'transform': 'as cached', 'lag_months': None, 'availability': klass,
                    'licence': licence, 'typical_release_delay_months': None}
    return {'provider': 'unknown', 'series_id': key, 'units': None, 'frequency': 'M', 'seasonal_adjustment': None,
            'transform': None, 'lag_months': None, 'availability': 'revised_lagged', 'licence': 'unrecorded',
            'typical_release_delay_months': None}


def quality(values, today):
    months = sorted(m for m, v in values.items() if isinstance(v, (int, float)))
    finite = [m for m in months if math.isfinite(values[m])]
    checks = {'observations': len(finite), 'non_finite': len(months) - len(finite)}
    if not finite:
        return {**checks, 'from': None, 'to': None, 'interior_gap_share': None, 'months_behind': None,
                'passed': False, 'failures': ['no finite observations']}
    span = _number(finite[-1]) - _number(finite[0]) + 1
    gap = 1 - len(finite) / span
    behind = _number(today.strftime('%Y-%m')) - _number(finite[-1])
    failures = []
    profile = gap_profile(finite)
    if gap > MAX_INTERIOR_GAP:
        failures.append(f'interior gaps {gap:.1%} of span')
    if behind > STALE_MONTHS:
        failures.append(f'stale: newest value {behind} months old')
    if checks['non_finite']:
        failures.append(f"{checks['non_finite']} non-finite values")
    return {**checks, 'from': finite[0], 'to': finite[-1], 'interior_gap_share': round(gap, 4), 'months_behind': behind,
            'gap_profile': profile, 'passed': not failures, 'failures': failures}


def gap_profile(months):
    """Where the missing months are: counts by decade, the first month of the final unbroken monthly run, and how
    many months are missing since then. Descriptive only; the verdict still uses the whole span."""
    nums = [_number(m) for m in months]
    missing = [k for a, b in zip(nums, nums[1:]) for k in range(a + 1, b)]
    month_of = lambda k: f'{(k - 1) // 12:04d}-{(k - 1) % 12 + 1:02d}'
    run_start = nums[-1]
    for a, b in zip(reversed(nums[:-1]), reversed(nums[1:])):
        if b - a != 1:
            break
        run_start = a
    decades = {}
    for k in missing:
        d = month_of(k)[:3] + '0s'
        decades[d] = decades.get(d, 0) + 1
    return {'missing_months': len(missing), 'first_missing': month_of(missing[0]) if missing else None,
            'last_missing': month_of(missing[-1]) if missing else None, 'missing_by_decade': decades,
            'contiguous_since': month_of(run_start), 'contiguous_months': nums[-1] - run_start + 1}


def _admitted(key):
    """Source discovery records units, adjustment and its applied lag when it admits a series; use them."""
    if not key.startswith('discovered/'):
        return {}
    sid = key.split('/', 1)[1]
    r = next((r for r in L.events('source_version', 10000) if r.get('series') == sid), None)
    if not r:
        return {}
    return {'units': r.get('units') or None, 'seasonal_adjustment': r.get('seasonal_adjustment') or None,
            'lag_months': r.get('lag_months'), 'typical_release_delay_months': r.get('release_delay_months'),
            'transform': 'level, shifted by the applied publication lag', 'title': r.get('title'), 'licence': r.get('usage') or FRED_TERMS,
            # FRED's last_updated is the provider's own statement of when this series was last released.
            'provider_release_time': _release(r.get('last_updated'))}


def _release(text):
    if not text:
        return None
    try:
        t = datetime.fromisoformat(str(text).strip().replace(' ', 'T', 1))
    except ValueError:
        return None
    if t.tzinfo is None:
        return None  # a provider time without a zone is not converted by guesswork
    return t.astimezone(timezone.utc).isoformat()


def contract(key, values, today=None):
    today = today or datetime.now(timezone.utc)
    d = {**describe(key), **{k: v for k, v in _admitted(key).items() if v is not None}}
    out = {'key': key, 'schema_version': SCHEMA_VERSION, **d, 'availability_note': CLASS_NOTE[d['availability']],
           'version': L.digest(values), 'quality': quality(values, today)}
    delay, lag = d.get('typical_release_delay_months'), d.get('lag_months')
    if delay is not None and lag is not None and lag <= delay and d['availability'] == 'revised_lagged':
        # A value labelled month M is the previous period's value released during M; a forecast issued at the
        # start of M could not yet have seen it. Flag rather than hide.
        out['timing_limitation'] = (f'Lag of {lag} month(s) does not exceed the typical release delay ({delay}); a forecast '
                                    'issued at the start of the labelled month may precede the release.')
    return out


RECEIPTS_SCHEMA = 2
MIGRATION_NOTE = ('Migrated from receipts schema v1. v1 stored the first receipt and compared later values only with that '
                  'first receipt, keyed by the revised value: intermediate states, returns to an earlier value and repeated '
                  'values were not recorded. Migrated revision rows are therefore incomplete history, not reconstructed vintages.')


def _utc(value):
    """Normalize a receipt/release time to a sortable UTC ISO string. Naive times are refused, not assumed."""
    t = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if t.tzinfo is None:
        raise ValueError('Receipt and release times must be timezone-aware')
    return t.astimezone(timezone.utc).isoformat(timespec='microseconds')


def _same(a, b):
    return a is not None and b is not None and abs(a - b) <= 1e-9 * max(1.0, abs(a))


@contextmanager
def receipts_db():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    c = connect_db(L.ROOT / 'receipts.sqlite', timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    # v1 tables are kept read-only as evidence; `receipts` is the immutable first-ingestion record.
    c.execute('CREATE TABLE IF NOT EXISTS receipts (series TEXT, period TEXT, value REAL, first_seen TEXT, version TEXT, PRIMARY KEY(series, period))')
    c.execute('CREATE TABLE IF NOT EXISTS revisions (series TEXT, period TEXT, previous REAL, revised REAL, seen TEXT, version TEXT, PRIMARY KEY(series, period, revised))')
    c.execute("CREATE TRIGGER IF NOT EXISTS receipts_immutable BEFORE UPDATE ON receipts BEGIN SELECT RAISE(ABORT,'Receipts are immutable'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS receipts_no_delete BEFORE DELETE ON receipts BEGIN SELECT RAISE(ABORT,'Receipts are immutable'); END")
    # v2: one append-only event per observed state change. `seq` orders ties deterministically (ingestion order).
    c.execute('''CREATE TABLE IF NOT EXISTS observations (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE,
                 series TEXT NOT NULL, period TEXT NOT NULL, value REAL NOT NULL, received_at TEXT NOT NULL, released_at TEXT,
                 release_basis TEXT NOT NULL, kind TEXT NOT NULL, out_of_order INTEGER NOT NULL DEFAULT 0, tie INTEGER NOT NULL DEFAULT 0,
                 version TEXT, provenance TEXT NOT NULL, recorded_at TEXT NOT NULL)''')
    c.execute('CREATE INDEX IF NOT EXISTS observations_series ON observations(series, period, received_at, seq)')
    c.execute("CREATE TRIGGER IF NOT EXISTS observations_no_update BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'Observations are append-only'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS observations_no_delete BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT,'Observations are append-only'); END")
    c.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    _migrate(c)
    try:
        yield c
    finally:
        c.close()


def _event_id(series, period, value, received_at):
    return L.digest({'series': series, 'period': period, 'value': repr(float(value)), 'received_at': received_at})


def _migrate(c):
    """v1 → v2, once and idempotently. Old rows are copied with provenance; nothing is deleted or rewritten."""
    if c.execute("SELECT value FROM meta WHERE key='schema'").fetchone():
        return
    c.execute('BEGIN IMMEDIATE')
    if c.execute("SELECT value FROM meta WHERE key='schema'").fetchone():
        c.execute('COMMIT'); return
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    first = rev = 0
    for r in c.execute('SELECT * FROM receipts ORDER BY first_seen, series, period').fetchall():
        t = _utc(r['first_seen'])
        first += c.execute('INSERT OR IGNORE INTO observations(event_id,series,period,value,received_at,released_at,release_basis,kind,version,provenance,recorded_at)'
                           " VALUES(?,?,?,?,?,NULL,'unknown','first',?,'migrated_v1_first_receipt',?)",
                           (_event_id(r['series'], r['period'], r['value'], t), r['series'], r['period'], r['value'], t, r['version'], now)).rowcount
    for r in c.execute('SELECT * FROM revisions ORDER BY seen, series, period').fetchall():
        t = _utc(r['seen'])
        rev += c.execute('INSERT OR IGNORE INTO observations(event_id,series,period,value,received_at,released_at,release_basis,kind,version,provenance,recorded_at)'
                         " VALUES(?,?,?,?,?,NULL,'unknown','revision',?,'migrated_v1_revision_incomplete',?)",
                         (_event_id(r['series'], r['period'], r['revised'], t), r['series'], r['period'], r['revised'], t, r['version'], now)).rowcount
    c.execute('INSERT INTO meta VALUES(?,?)', ('schema', str(RECEIPTS_SCHEMA)))
    c.execute('INSERT INTO meta VALUES(?,?)', ('migration', json.dumps({'at': now, 'from': 1, 'first_receipts': first,
                                                                         'revision_rows': rev, 'note': MIGRATION_NOTE})))
    c.execute('COMMIT')


def _history(c, series, period=None):
    q, args = 'SELECT * FROM observations WHERE series=?', [series]
    if period:
        q += ' AND period=?'; args.append(period)
    out = {}
    for r in c.execute(q + ' ORDER BY period, received_at, seq', args):
        out.setdefault(r['period'], []).append(dict(r))
    return out


def _state(events, at):
    """The value known at `at`: the last event received at or before it (ties: later ingestion wins)."""
    known = [e for e in events if e['received_at'] <= at]
    return known[-1] if known else None


def receive(key, values, seen, version, released_at=None):
    """Record observed state changes for one series. Returns (new first observations, new revision events).

    * The first observation of a period is kept forever (also in the legacy `receipts` table).
    * Each later value is compared with the state known at its own receipt time — not with the first
      receipt — so 100 → 105 → 100 → 105 is four events, and a return to an earlier value is a `reversion`.
    * Re-ingesting the same value at the same receipt time is a no-op (event identity is content + time).
    * A receipt older than one already recorded is accepted, flagged `out_of_order`, and compared with the
      state at its own time; a receipt with the same time as another but a different value is flagged `tie`
      and ordered after it by ingestion sequence.
    * `released_at` is the provider's release time when the provider states one; otherwise `unknown`.
      It is never inferred from the receipt time.
    """
    t = _utc(seen)
    rel = _utc(released_at) if released_at else None
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    new = revised = 0
    with receipts_db() as c:
        c.execute('BEGIN IMMEDIATE')
        history = _history(c, key)
        # A provider's "last released" time describes its latest release. On a series' first ingestion it is
        # attached only to the newest period; older history keeps an unknown release time.
        newest = max((p for p, v in values.items() if isinstance(v, (int, float))), default=None) if not history else None
        first_rows = {r['period'] for r in c.execute('SELECT period FROM receipts WHERE series=?', (key,))}
        for period, value in values.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                continue
            value = float(value)
            events = history.get(period, [])
            prior = _state(events, t)
            if prior is not None and _same(prior['value'], value):
                continue  # no change (covers duplicate ingestion)
            later = any(e['received_at'] > t for e in events)
            tie = any(e['received_at'] == t and not _same(e['value'], value) for e in events)
            if prior is None and not events:
                kind = 'first'
            elif prior is None:
                kind = 'first'  # an older receipt than anything recorded: still flagged out of order
            else:
                kind = 'reversion' if any(_same(e['value'], value) for e in events if e['received_at'] <= t) else 'revision'
            r_at = rel if (newest is None or period == newest) else None
            row = {'event_id': _event_id(key, period, value, t), 'series': key, 'period': period, 'value': value,
                   'received_at': t, 'released_at': r_at, 'release_basis': 'provider' if r_at else 'unknown', 'kind': kind,
                   'out_of_order': int(later), 'tie': int(tie), 'version': version, 'provenance': 'ingested_v2', 'recorded_at': stamp}
            n = c.execute('INSERT OR IGNORE INTO observations(event_id,series,period,value,received_at,released_at,release_basis,kind,'
                          'out_of_order,tie,version,provenance,recorded_at) VALUES(:event_id,:series,:period,:value,:received_at,:released_at,'
                          ':release_basis,:kind,:out_of_order,:tie,:version,:provenance,:recorded_at)', row).rowcount
            if not n:
                continue
            events.append({**row, 'seq': None})
            events.sort(key=lambda e: (e['received_at'], e['seq'] if e['seq'] is not None else 1 << 62))
            history[period] = events
            if period not in first_rows:
                c.execute('INSERT INTO receipts VALUES(?,?,?,?,?)', (key, period, value, t, version))
                first_rows.add(period)
            if kind == 'first':
                new += 1
            else:
                revised += 1
        c.execute('COMMIT')
    return new, revised


def first_observed(key, period=None):
    """The earliest recorded observation per period (by receipt time, then ingestion order)."""
    with receipts_db() as c:
        return {p: _public(ev[0]) for p, ev in _history(c, key, period).items()}


def as_known_at(key, cutoff, period=None):
    """Latest value per period known at the receipt cutoff. Periods first received after the cutoff are absent:
    earlier vintages are never invented."""
    t = _utc(cutoff)
    with receipts_db() as c:
        out = {}
        for p, ev in _history(c, key, period).items():
            s = _state(ev, t)
            if s is not None:
                out[p] = _public(s)
        return out


def latest(key, period=None):
    with receipts_db() as c:
        return {p: _public(ev[-1]) for p, ev in _history(c, key, period).items()}


def history(key, period):
    """Every recorded state change for one period, with the value it replaced (computed from the ordering)."""
    with receipts_db() as c:
        events = _history(c, key, period).get(period, [])
    out, previous = [], None
    for e in events:
        out.append({**_public(e), 'previous_value': previous})
        previous = e['value']
    return out


def _public(e):
    keep = ('seq', 'value', 'received_at', 'released_at', 'release_basis', 'kind', 'out_of_order', 'tie', 'version', 'provenance')
    out = {k: e.get(k) for k in keep}
    out['out_of_order'], out['tie'] = bool(out['out_of_order']), bool(out['tie'])
    return out


def as_received(key, cutoff):
    """Back-compatible: values known at `cutoff` (see `as_known_at`)."""
    return {p: e['value'] for p, e in as_known_at(key, cutoff).items()}


def migration_status():
    with receipts_db() as c:
        rows = dict(c.execute('SELECT key,value FROM meta').fetchall())
    return {'schema': int(rows.get('schema', 0)), 'migration': json.loads(rows['migration']) if 'migration' in rows else None}


def record(series, run_id, today=None):
    """Contract every input series for one run: dataset versions in the ledger and receipts in the archive."""
    today = today or datetime.now(timezone.utc)
    existing = next((r for r in L.events('data_contract', 100000) if r['identity'] == run_id), None)
    if existing:
        # A retried attempt of the same run reuses the contract it already recorded instead of re-judging the
        # data at a different time (which would contradict immutable evidence).
        return {'digest': existing['digest'], 'classes': existing['classes'], 'quality_failures': existing['quality_failures'],
                'contracts': {}, 'reused': True}
    seen = today.isoformat(timespec='seconds')
    contracts, classes, failures = {}, {}, []
    for key in sorted(series):
        values = series[key]
        if not isinstance(values, dict):
            continue
        c = contract(key, values, today)
        new, revised = receive(key, values, seen, c['version'], c.get('provider_release_time'))
        c['receipts'] = {'new': new, 'revisions': revised}
        contracts[key] = c
        classes[c['availability']] = classes.get(c['availability'], 0) + 1
        if not c['quality']['passed']:
            failures.append({'key': key, 'failures': c['quality']['failures']})
        # Immutable part only: the descriptor and content version. Quality depends on the date it is judged,
        # so it is recorded per run in the data_contract event, never inside the immutable version record.
        # The ledger keeps the first time each exact version was seen: its recorded_at is the first receipt time.
        descriptor = {k: v for k, v in c.items() if k not in ('receipts', 'quality')}
        L.append('dataset_version', key + ':' + c['version'] + ':' + L.digest(descriptor)[:12], descriptor)
    digest = L.digest({k: v['version'] for k, v in contracts.items()})
    L.append('data_contract', run_id, {'digest': digest, 'schema_version': SCHEMA_VERSION, 'classes': classes,
                                       'series': {k: {'version': v['version'], 'quality': v['quality'], 'receipts': v['receipts']}
                                                  for k, v in contracts.items()},
                                       'quality_failures': failures, 'recorded_at': seen})
    return {'digest': digest, 'classes': classes, 'quality_failures': failures, 'contracts': contracts}


def target_contract(task):
    """Label definition: origin, horizon, outcome interval, earliest maturity and revision policy."""
    horizon = {'recession_12m': 12, 'spx_drawdown_6m': 6, 'yields_up_3m': 3, 'inflation_up_3m': 3,
               'oil_up_3m': 3, 'unemployment_up_6m': 6, 'fed_cut_6m': 6, 'indpro_down_6m': 6, 'housing_down_6m': 6}.get(task.name)
    return {'task': task.name, 'question': getattr(task, 'question', None),
            'origin': 'calendar month M (the forecast month); inputs are those labelled at or before the forecast cutoff',
            'horizon_months': horizon,
            'outcome_interval': f'months M+1 .. M+{horizon}' if horizon else 'task-defined',
            'earliest_maturity': f'M + {task.known_after} months (known_after)',
            'known_after_months': task.known_after,
            'observation_policy': 'Label is final only after known_after months; immature origins are never scored or trained on.',
            'revision_policy': 'The first eligible observed label is kept for scoring; later differences are recorded as label revisions, never applied retroactively.',
            'schema_version': SCHEMA_VERSION}


def check_point_in_time(rows, cutoff_month, known_after=None):
    """Validate a training/serving join: every input label month must be at or before the forecast cutoff, and
    every training label must have matured by it. Returns the list of violations (empty when clean)."""
    out = []
    for row in rows:
        inputs_month, origin = row.get('inputs_month'), row.get('origin')
        if inputs_month and _number(inputs_month) > _number(cutoff_month):
            out.append({'origin': origin, 'problem': f'input month {inputs_month} after cutoff {cutoff_month}'})
        if known_after is not None and origin and row.get('role') == 'train' and _number(origin) + known_after >= _number(cutoff_month):
            out.append({'origin': origin, 'problem': f'label not mature by {cutoff_month} (known_after {known_after})'})
    return out


def catalogue(limit=400):
    """Latest contract per series with receipt and revision counts, for the data catalogue view."""
    latest = {}
    for r in L.events('dataset_version', 100000):
        latest.setdefault(r['key'], r)
    run = (L.events('data_contract', 1) or [{}])[0]
    judged = {k: v for k, v in (run.get('series') or {}).items() if isinstance(v, dict)}
    with receipts_db() as c:
        counts = {r['series']: (r['n'], r['first']) for r in c.execute(
            "SELECT series,count(DISTINCT period) n,min(received_at) first FROM observations GROUP BY series")}
        revs = {r['series']: r['n'] for r in c.execute(
            "SELECT series,count(*) n FROM observations WHERE kind IN ('revision','reversion') GROUP BY series")}
    items = []
    for key, r in sorted(latest.items()):
        n, first = counts.get(key, (0, None))
        q = (judged.get(key) or {}).get('quality') or r.get('quality') or {'passed': None, 'failures': ['not judged by the latest run']}
        items.append({**{k: v for k, v in r.items() if k != 'identity'}, 'quality': q, 'quality_judged_at': run.get('recorded_at'),
                      'first_version_seen': r['recorded_at'],
                      'received_periods': n, 'archive_started': first, 'revisions_recorded': revs.get(key, 0)})
    runs = L.events('data_contract', 5)
    return {'series': items[:limit], 'runs': runs, 'schema_version': SCHEMA_VERSION, 'classes': CLASS_NOTE,
            'receipts': migration_status(),
            'note': 'Receipts start when this archive first saw a value; earlier history is revised data and is labelled as such.'}


def task_readiness(now=None):
    """Per prediction task: which uses its current data supports (development, shadow forecasting, production) and the
    concrete inputs and actions blocking each. Revised approximations are never counted as recorded vintages."""
    from api.ml.tasks import TASKS
    now = now or datetime.now(timezone.utc)
    run = (L.events('data_contract', 1) or [None])[0]
    judged = {k: v for k, v in ((run or {}).get('series') or {}).items() if isinstance(v, dict)}
    desc = {}
    for r in L.events('dataset_version', 100000):
        desc.setdefault(r['key'], r)
    with receipts_db() as c:
        rec = {r['series']: dict(r) for r in c.execute(
            "SELECT series, count(DISTINCT period) periods, min(received_at) first, max(received_at) last, "
            "sum(kind IN ('revision','reversion')) revisions FROM observations GROUP BY series")}
    out = []
    for name, task in TASKS.items():
        inputs, dev_block, shadow_block, prod_block = [], [], [], []
        for key in task.features:
            q = (judged.get(key) or {}).get('quality')
            d = desc.get(key) or {}
            r = rec.get(key) or {}
            cls = d.get('availability', 'unknown')
            archive_months = 0
            if r.get('first'):
                f = datetime.fromisoformat(r['first'])
                archive_months = (now.year - f.year) * 12 + now.month - f.month
            item = {'key': key, 'provider': d.get('provider'), 'series_id': d.get('series_id'), 'availability': cls,
                    'lag_months': d.get('lag_months'), 'timing_limitation': d.get('timing_limitation'),
                    'coverage': {k: (q or {}).get(k) for k in ('from', 'to', 'observations', 'interior_gap_share', 'months_behind')},
                    'quality_passed': (q or {}).get('passed'), 'failures': (q or {}).get('failures', []),
                    'receipts': {'periods': r.get('periods', 0), 'since': r.get('first'), 'last': r.get('last'),
                                 'revisions': r.get('revisions', 0), 'months_of_recorded_vintages': archive_months}}
            inputs.append(item)
            if q is None:
                dev_block.append({'input': key, 'reason': 'No data contract judges this input', 'action': 'Run the daily receipt collection job.'})
            elif not q.get('passed'):
                gp = q.get('gap_profile') or {}
                note = SOURCE_NOTES.get(key)
                if note and gp.get('missing_months') and gp.get('last_missing', '9999') < gp.get('contiguous_since', '0000'):
                    action = (f"{note} The {gp['missing_months']} missing months ({gp['first_missing']} to {gp['last_missing']}) are "
                              f"genuine source gaps, not a fetch or alignment fault; the series is complete since {gp['contiguous_since']} "
                              f"({gp['contiguous_months']} months). Options: keep this task blocked; or evaluate a separately versioned "
                              f"specification that uses {key} only from {gp['contiguous_since']} (a new candidate, never substituted "
                              'into production); or use a different sentiment input. Values are never filled in.')
                else:
                    action = f'Repair or replace {key}: its history fails the contract checks.'
                dev_block.append({'input': key, 'reason': '; '.join(q.get('failures', [])), 'action': action,
                                  'gap_profile': gp or None})
            if q and (q.get('months_behind') or 0) > max(2, (d.get('lag_months') or 1) + 1):
                shadow_block.append({'input': key, 'reason': f"Newest value is {q['months_behind']} months old",
                                     'action': f'Refresh {key}; a shadow forecast would read stale inputs and abstain.'})
            if cls == 'revised_lagged' and archive_months < 24:
                prod_block.append({'input': key, 'reason': f'Revised history with an assumed lag; {archive_months} months of recorded vintages',
                                   'action': 'Keep the daily receipt collection running; production evidence needs genuine first-release values '
                                             '(24 months recorded) or a verified vintage source.'})
        out.append({'task': name, 'title': task.title, 'known_after_months': task.known_after, 'inputs': inputs,
                    'supports': {'development': not dev_block, 'shadow': not dev_block and not shadow_block,
                                 'production': not dev_block and not shadow_block and not prod_block},
                    'blocking': {'development': dev_block, 'shadow': shadow_block, 'production': prod_block},
                    'contract': {'run': (run or {}).get('identity'), 'judged_at': (run or {}).get('recorded_at')}})
    return {'tasks': out, 'judged_at': (run or {}).get('recorded_at'),
            'note': 'Recorded vintages start when this archive first received a value; earlier history is revised data and is labelled as such.'}
