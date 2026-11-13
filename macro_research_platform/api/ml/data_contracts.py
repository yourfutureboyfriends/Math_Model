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
    if gap > MAX_INTERIOR_GAP:
        failures.append(f'interior gaps {gap:.1%} of span')
    if behind > STALE_MONTHS:
        failures.append(f'stale: newest value {behind} months old')
    if checks['non_finite']:
        failures.append(f"{checks['non_finite']} non-finite values")
    return {**checks, 'from': finite[0], 'to': finite[-1], 'interior_gap_share': round(gap, 4), 'months_behind': behind,
            'passed': not failures, 'failures': failures}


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
            'transform': 'level, shifted by the applied publication lag', 'title': r.get('title'), 'licence': r.get('usage') or FRED_TERMS}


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


@contextmanager
def receipts_db():
    L.ROOT.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(L.ROOT / 'receipts.sqlite', timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS receipts (series TEXT, period TEXT, value REAL, first_seen TEXT, version TEXT, PRIMARY KEY(series, period))')
    c.execute('CREATE TABLE IF NOT EXISTS revisions (series TEXT, period TEXT, previous REAL, revised REAL, seen TEXT, version TEXT, PRIMARY KEY(series, period, revised))')
    c.execute("CREATE TRIGGER IF NOT EXISTS receipts_immutable BEFORE UPDATE ON receipts BEGIN SELECT RAISE(ABORT,'Receipts are immutable'); END")
    c.execute("CREATE TRIGGER IF NOT EXISTS receipts_no_delete BEFORE DELETE ON receipts BEGIN SELECT RAISE(ABORT,'Receipts are immutable'); END")
    try:
        yield c
    finally:
        c.close()


def receive(key, values, seen, version):
    """Record first receipts and later revisions. Returns (new receipts, new revisions)."""
    new = revised = 0
    with receipts_db() as c:
        c.execute('BEGIN IMMEDIATE')
        known = {r['period']: r['value'] for r in c.execute('SELECT period,value FROM receipts WHERE series=?', (key,))}
        for period, value in values.items():
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                continue
            if period not in known:
                c.execute('INSERT INTO receipts VALUES(?,?,?,?,?)', (key, period, float(value), seen, version)); new += 1
            elif abs(known[period] - value) > 1e-9 * max(1.0, abs(known[period])):
                revised += c.execute('INSERT OR IGNORE INTO revisions VALUES(?,?,?,?,?,?)',
                                     (key, period, known[period], float(value), seen, version)).rowcount
        c.execute('COMMIT')
    return new, revised


def as_received(key, cutoff):
    """True point-in-time values: each period as first received at or before `cutoff` (ISO time).
    Only covers periods received since the archive started; earlier history is not reconstructed."""
    with receipts_db() as c:
        return {r['period']: r['value'] for r in c.execute(
            'SELECT period,value FROM receipts WHERE series=? AND first_seen<=? ORDER BY period', (key, cutoff))}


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
        new, revised = receive(key, values, seen, c['version'])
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
               'oil_up_3m': 3, 'unemployment_up_6m': 6}.get(task.name)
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
        counts = {r['series']: (r['n'], r['first']) for r in c.execute('SELECT series,count(*) n,min(first_seen) first FROM receipts GROUP BY series')}
        revs = {r['series']: r['n'] for r in c.execute('SELECT series,count(*) n FROM revisions GROUP BY series')}
    items = []
    for key, r in sorted(latest.items()):
        n, first = counts.get(key, (0, None))
        q = (judged.get(key) or {}).get('quality') or r.get('quality') or {'passed': None, 'failures': ['not judged by the latest run']}
        items.append({**{k: v for k, v in r.items() if k != 'identity'}, 'quality': q, 'quality_judged_at': run.get('recorded_at'),
                      'first_version_seen': r['recorded_at'],
                      'received_periods': n, 'archive_started': first, 'revisions_recorded': revs.get(key, 0)})
    runs = L.events('data_contract', 5)
    return {'series': items[:limit], 'runs': runs, 'schema_version': SCHEMA_VERSION, 'classes': CLASS_NOTE,
            'note': 'Receipts start when this archive first saw a value; earlier history is revised data and is labelled as such.'}
