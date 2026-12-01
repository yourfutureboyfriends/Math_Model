"""Serving adapter, identity-bound transitions, artifacts, data contracts, task suggestions and resumable runs.

Every test isolates `research_ledger.ROOT` into tmp_path and uses clearly synthetic fixtures (task 'synthetic_t',
series 'synthetic/x'), so nothing here can mix with real evidence or the live serving pointer.
"""
import json
import os
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from api.ml import research_ledger as L


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    from api.ml import factor_serving
    factor_serving._cache.update(at=0.0, pointers={})
    yield tmp_path
    factor_serving._cache.update(at=0.0, pointers={})


def _months(n, start=(2023, 1)):
    y, m = start
    out = []
    for _ in range(n):
        out.append(f'{y:04d}-{m:02d}')
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


TASK = SimpleNamespace(name='synthetic_t', title='Synthetic', question='q', features=['x'], known_after=1)
NOW = datetime.now(timezone.utc)


def _recent_values():
    """A synthetic monthly series ending last month, long enough to pass its data contract."""
    months = []
    y, m = NOW.year, NOW.month
    for _ in range(300):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        months.append(f'{y:04d}-{m:02d}')
    return {mo: float(i % 7) for i, mo in enumerate(sorted(months))}


def _candidate(identity='cand', coef=1.0, screening='scr', snapshot=None):
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.},
              {'mean': [0., 0.], 'scale': [1., 1.], 'coef': [0., coef], 'intercept': 0.}]
    L.append('candidate', identity, {'specification': {'features': ['x'], 'task': 'synthetic_t', 'factor': 'f',
                                                       'known_after': 1, 'sources': ['synthetic/x'], 'screening_id': screening},
                                     'models': models, 'model_digest': L.digest(models), 'enrolled_month': '2026-01',
                                     'stage': 'shadow', 'horizon': 2, 'input_snapshot': snapshot,
                                     'uncertainty': {'count': 64, 'quantile': .4, 'calibrated_through': NOW.strftime('%Y-%m'), 'alpha': .1}})
    return models


def _evidence(identity, origins, sharp=.9):
    """On-time, metadata-complete synthetic forecasts and outcomes (alternating outcomes, informative candidate)."""
    from api.ml.forecast_contract import target_version, _shift
    digest = next(c for c in L.events('candidate', 1000) if c['identity'] == identity)['model_digest']
    for i, m in enumerate(origins):
        y = i % 2
        L.append('forecast', identity + ':' + m, {'candidate_id': identity, 'origin': m, 'task': 'synthetic_t',
                 'challenger': sharp if y else 1 - sharp, 'issued_at': _shift(m, -1) + '-20T08:30:00+00:00',
                 'as_of': _shift(m, -2), 'target_schema': target_version(), 'model_digest': digest})
        L.append('outcome', identity + ':' + m, {'candidate_id': identity, 'origin': m, 'target': y})
    L.append('shadow_score', identity + ':' + str(len(origins)), {'candidate_id': identity, 'origins': len(origins),
             'brier_gain': .1, 'realized_coverage': .9, 'nominal_coverage': .9})


def _native_rows(origins, p=.5, day='02'):
    from api.ml.forecast_contract import target_version
    return [{'model': 'champion', 'artifact': 'native:synthetic_t:champion:' + m, 'task': 'synthetic_t', 'origin': m,
             'probability': p, 'issued_at': f'{m}-{day}T07:00:00+00:00', 'info_cutoff': m,
             'target_version': target_version(), 'horizon_months': 1} for m in origins]


@pytest.fixture
def serving_world(ledger, monkeypatch):
    """Synthetic but complete evidence: screening bound to a data-contracted run, a recent integrity check,
    current calibration, adequate coverage, and an on-time incumbent cohort. Lives only under tmp_path."""
    from api.ml import artifacts, data_contracts, forecast_contract as FC, lifecycle, tasks
    monkeypatch.setitem(tasks.TASKS, 'synthetic_t', TASK)
    monkeypatch.setitem(FC.HORIZON, 'synthetic_t', 1)
    origins = _months(30)
    values = _recent_values()
    data_contracts.record({'x': values, 'synthetic/x': values}, 'run1', NOW)
    snap = L.snapshot({'x': values})
    for sid in ('scr', 'scr2'):
        L.append('evaluation', 'run1:' + sid, {'candidate_id': sid, 'run_id': 'run1', 'task': 'synthetic_t',
                                               'status': 'needs prospective validation', 'adjusted_p': .01})
    real_log = lifecycle.incumbent_log
    monkeypatch.setattr(lifecycle, 'incumbent_log', lambda task, model: real_log(task, model) if model.startswith('factor:') else _native_rows(origins))

    def incumbent(task):
        from api.ml import factor_serving
        p = factor_serving.pointers().get(task)
        if p:
            return {'model': 'factor:' + p['candidate_id'], 'identity': 'factor:' + p['candidate_id'], 'version': p['version']}
        return {'model': 'champion', 'identity': 'native:synthetic_t:champion', 'version': 0}
    monkeypatch.setattr(lifecycle, 'incumbent', incumbent)
    _candidate('cand', snapshot=snap)
    _evidence('cand', origins)
    artifacts.verify()
    return {'origins': origins, 'snapshot': snap}


def _requirements(decision):
    return {r['key']: r['status'] for r in decision['requirements']}


# ── authoritative gate, serving adapter and transitions ───────────────────────
def test_complete_evidence_passes_every_requirement_and_is_recorded_once(serving_world):
    from api.ml import promotion_gate
    d = promotion_gate.evaluate('cand', record=True)
    assert d['eligible'], d['holds']
    assert d['test']['n'] == 30 and d['test']['attempt'] == 1 and d['test']['interval'][0] > 0
    again = promotion_gate.evaluate('cand', record=True)
    assert again['evidence_digest'] == d['evidence_digest'] and again['test']['attempt'] == 1 and again['test'].get('reused')
    assert len(L.events('promotion_test')) == 1  # identical request: no fresh evidence, no new attempt


def test_missing_input_contract_fails_closed(serving_world):
    from api.ml import promotion_gate
    rec = next(c for c in L.events('candidate', 10) if c['identity'] == 'cand')
    spec = {**rec['specification'], 'sources': ['synthetic/x', 'never_contracted'], 'screening_id': 'scr2'}
    body = {k: v for k, v in rec.items() if k not in ('identity', 'recorded_at')}
    L.append('candidate', 'cand_missing', {**body, 'specification': spec})
    d = promotion_gate.evaluate('cand_missing')
    assert not d['eligible'] and _requirements(d)['input_contracts'] == 'missing'
    assert 'never_contracted: no data contract records it' in next(r['reason'] for r in d['requirements'] if r['key'] == 'input_contracts')


def test_stale_integrity_and_calibration_are_holds(serving_world, monkeypatch):
    from api.ml import promotion_gate
    later = NOW + __import__('datetime').timedelta(days=60)
    d = promotion_gate.evaluate('cand', now=later)
    req = _requirements(d)
    assert req['artifact_integrity'] == 'stale' and req['input_contracts'] == 'stale'


def test_insufficient_pairs_are_insufficient_not_failed_and_use_no_allocation(serving_world):
    from api.ml import promotion_gate
    from api.ml.forecast_contract import policy
    pairs = [{'y': i % 2, 'candidate': .9 if i % 2 else .1, 'incumbent': .5} for i in range(10)]
    t = promotion_gate.statistical_test(pairs, horizon=1, candidate_id='cand', task='synthetic_t', policy=policy(), record=True, evidence_digest='e')
    assert t['status'] == 'insufficient' and not L.events('promotion_test')


def test_small_improvement_fails_the_predeclared_minimum(serving_world):
    from api.ml import promotion_gate
    from api.ml.forecast_contract import policy
    pairs = [{'y': i % 2, 'candidate': (.505 if i % 2 else .495), 'incumbent': .5} for i in range(40)]
    t = promotion_gate.statistical_test(pairs, horizon=1, candidate_id='cand', task='synthetic_t', policy=policy())
    assert t['status'] == 'failed' and 'below the predeclared minimum' in t['reason']


def test_promotion_requires_the_view_the_caller_reviewed(serving_world):
    from api.ml import factor_serving, promotion_gate
    digest = promotion_gate.evaluate('cand')['evidence_digest']
    with pytest.raises(factor_serving.StaleTransition):
        factor_serving.promote('cand', 'alice', 'native:synthetic_t:champion', expected_version=3)
    with pytest.raises(factor_serving.StaleTransition):
        factor_serving.promote('cand', 'alice', 'native:synthetic_t:network', expected_version=0)
    with pytest.raises(factor_serving.StaleTransition):
        factor_serving.promote('cand', 'alice', 'native:synthetic_t:champion', 0, expected_evidence='0' * 64)
    out = factor_serving.promote('cand', 'alice', 'native:synthetic_t:champion', expected_version=0, note='reviewed',
                                 expected_evidence=digest)
    assert out['decision'] == 'applied' and out['version'] == 1 and out['policy_version'] == 'factor-promotion-v2'
    assert factor_serving.pointer('synthetic_t')['candidate_id'] == 'cand'
    assert factor_serving.history()[0]['evidence']['evidence_digest'] == digest
    assert L.events('gate_decision')


def test_serving_adapter_predicts_through_the_frozen_bundle_and_falls_back(serving_world):
    from api.ml import factor_serving
    factor_serving.promote('cand', 'alice', 'native:synthetic_t:champion', 0)
    now = datetime(2026, 11, 13, tzinfo=timezone.utc)
    out = factor_serving.serve('synthetic_t', now, ({'x': {'2026-10': 0.5}}, {'f': {'values': {'2026-10': 1.0}}}))
    assert out['served'] and out['identity'] == 'factor:cand'
    assert out['probability'] == pytest.approx(1 / (1 + np.exp(-1.0)), abs=1e-4)
    assert out['origin'] == '2026-12'
    stale = factor_serving.serve('synthetic_t', now, ({'x': {'2026-08': .5}}, {'f': {'values': {'2026-08': 1.}}}))
    assert not stale['served'] and 'stale' in stale['fallback']
    missing = factor_serving.serve('synthetic_t', now, ({}, {}))
    assert not missing['served'] and 'unavailable' in missing['fallback']
    logged = factor_serving.inference_log()
    assert any(r['fallback'] for r in logged) and any(r['probability'] for r in logged)


def test_overlay_replaces_the_served_signal_only_when_the_bundle_serves(serving_world, monkeypatch):
    from api.ml import factor_serving
    data = {'available': True, 'task': 'synthetic_t', 'signal': {'probability': .3, 'model': 'champion'}}
    assert factor_serving.overlay(data) is data
    factor_serving.promote('cand', 'alice', 'native:synthetic_t:champion', 0)
    monkeypatch.setattr(factor_serving, '_serving_inputs', lambda month: ({'x': {'2026-10': .5}}, {'f': {'values': {'2026-10': 1.}}}))
    monkeypatch.setattr(factor_serving, 'datetime', SimpleNamespace(now=lambda tz=None: datetime(2026, 11, 13, tzinfo=timezone.utc)))
    served = factor_serving.overlay(data)
    assert served['signal']['model'] == 'factor:cand' and served['native_signal']['probability'] == .3
    monkeypatch.setattr(factor_serving, '_serving_inputs', lambda month: ({}, {}))
    fallback = factor_serving.overlay(data)
    assert fallback['signal']['model'] == 'champion' and 'fallback' in fallback['serving']


def test_corrupt_bundle_cannot_be_promoted_or_served(serving_world):
    from api.ml import factor_serving, promotion_gate
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.}] * 2
    L.append('candidate', 'bad', {'specification': {'features': ['x'], 'task': 'synthetic_t', 'factor': 'f', 'known_after': 1},
                                  'models': models, 'model_digest': '0' * 64, 'enrolled_month': '2026-01', 'horizon': 2})
    assert _requirements(promotion_gate.evaluate('bad'))['bundle'] == 'failed'
    with pytest.raises(ValueError, match='integrity'):
        factor_serving.bundle('bad')


def test_rollback_restores_the_previous_verified_artifact_then_native(serving_world):
    from api.ml import factor_serving
    _candidate('cand2', coef=2.0, screening='scr2', snapshot=serving_world['snapshot'])
    _evidence('cand2', serving_world['origins'], sharp=.99)
    factor_serving.promote('cand', 'alice', 'native:synthetic_t:champion', 0)
    # Replacing a factor champion is compared with that champion's own on-time forecasts.
    out = factor_serving.promote('cand2', 'alice', 'factor:cand', 1)
    assert out['decision'] == 'applied', out
    assert factor_serving.pointer('synthetic_t')['candidate_id'] == 'cand2'
    with pytest.raises(factor_serving.StaleTransition):
        factor_serving.rollback('synthetic_t', 'bob', expected_version=1)
    back = factor_serving.rollback('synthetic_t', 'bob', expected_version=2)
    assert back['now_serving'] == 'factor:cand'
    native = factor_serving.rollback('synthetic_t', 'bob', expected_version=3)
    assert native['now_serving'] == 'native incumbent'
    assert factor_serving.pointer('synthetic_t')['candidate_id'] is None
    assert [h['action'] for h in factor_serving.history()] == ['rollback', 'rollback', 'promote', 'promote']


def test_lifecycle_transitions_are_identity_bound_and_hold_unsafe_requests(serving_world):
    from api.ml import lifecycle
    with pytest.raises(lifecycle.StaleTransition):
        lifecycle.transition('factor:cand', 'promote', 'alice', ['pm'], '', expected={'incumbent': 'native:synthetic_t:champion', 'version': 5})
    applied = lifecycle.transition('factor:cand', 'promote', 'alice', ['pm'], 'ok',
                                   expected={'incumbent': 'native:synthetic_t:champion', 'version': 0})
    assert applied['result']['decision'] == 'applied'
    held = lifecycle.transition('factor:cand', 'retire', 'bob', ['risk'], '')
    assert held['result']['decision'] == 'hold' and 'roll it back first' in held['result']['reason']
    rolled = lifecycle.transition('factor:cand', 'rollback', 'bob', ['risk'], '', expected={'version': 1})
    assert rolled['result']['decision'] == 'applied'


def test_registry_report_and_transition_share_one_decision(serving_world, monkeypatch):
    from api.ml import autonomous, engine, lifecycle, promotion_gate
    monkeypatch.setattr(engine, 'registry', lambda: {'stages': [], 'promotions': []})
    monkeypatch.setattr(autonomous, 'runtime_directory', lambda: L.ROOT / 'absent')
    record = next(r for r in lifecycle.status()['records'] if r['id'] == 'factor:cand')
    gate = promotion_gate.evaluate('cand')
    assert record['expected']['evidence'] == gate['evidence_digest']
    assert record['gate']['decision'] == gate['decision'] == 'eligible' and record['stage'] == 'eligible'


def test_promotion_is_rejected_without_adequate_evidence(ledger, monkeypatch):
    from api.ml import factor_serving, forecast_contract as FC, lifecycle, tasks
    monkeypatch.setitem(tasks.TASKS, 'synthetic_t', TASK)
    monkeypatch.setitem(FC.HORIZON, 'synthetic_t', 1)
    monkeypatch.setattr(lifecycle, 'incumbent', lambda t: {'model': 'champion', 'identity': 'native:synthetic_t:champion'})
    monkeypatch.setattr(lifecycle, 'incumbent_log', lambda t, m: [])
    _candidate('thin')
    _evidence('thin', _months(5))
    out = factor_serving.promote('thin', 'alice', 'native:synthetic_t:champion', 0)
    assert out['decision'] == 'hold' and 'No matured target month' in out['reason']
    assert factor_serving.pointer('synthetic_t')['candidate_id'] is None


# ── artifacts ─────────────────────────────────────────────────────────────────
def test_retention_keeps_referenced_snapshots_and_verify_flags_corruption(ledger):
    from api.ml import artifacts
    kept = L.snapshot({'a': 1})
    loose = L.snapshot({'b': 2})
    L.append('proposal', 'r:c', {'input_snapshot': kept})
    old = time.time() - 90 * 86400
    for key in (kept, loose):
        os.utime(ledger / 'snapshots' / (key + '.json'), (old, old))
    plan = artifacts.retention(apply=False, older_than_days=30)
    assert plan['would_delete'] == [loose] and not plan['applied']
    artifacts.retention(apply=True, older_than_days=30, by='alice')
    assert (ledger / 'snapshots' / (kept + '.json')).exists()
    assert not (ledger / 'snapshots' / (loose + '.json')).exists()
    report = artifacts.verify()
    assert report['ok']
    (ledger / 'snapshots' / (kept + '.json')).write_text('{"a":2}')
    report = artifacts.verify()
    assert report['corrupt'] == [kept] and not report['ok']
    with pytest.raises(ValueError, match='integrity'):
        artifacts.load_verified(kept)
    (ledger / 'snapshots' / (kept + '.json')).unlink()
    assert artifacts.verify()['missing_count'] == 1
    with pytest.raises(LookupError):
        artifacts.load_verified(kept)


def test_replay_reproduces_recorded_evaluations_from_snapshots(ledger):
    from api.ml import artifacts, factor_discovery
    from api.ml.factor_evaluation import evaluate_batch, PROTOCOL
    rng = np.random.default_rng(3)
    months = _months(260, (1990, 1))
    payload = {'task': {'features': ['x'], 'known_after': 3}, 'base': {'x': dict(zip(months, rng.normal(size=260).tolist()))},
               'targets': dict(zip(months, rng.integers(0, 2, 260).tolist())), 'origin': '2020-01', 'prior_trials': 0,
               'candidates': [{'factor': 'synthetic/f', 'values': dict(zip(months, rng.normal(size=260).tolist()))}]}
    run = 'synthetic' + 'a' * 24
    L.append('run_started', run, {'code': factor_discovery.code_digests(), 'protocol': PROTOCOL})
    L.append('evaluation_requested', run + ':synthetic_t', {'snapshot': L.snapshot(payload), 'protocol': PROTOCOL})
    for r in evaluate_batch(payload)['results']:
        L.append('evaluation', run + ':' + r['factor'], {**r, 'task': 'synthetic_t'})
    out = artifacts.replay(run)
    assert out['matches'] and out['code_changed_since_run'] == []
    lineage = artifacts.lineage(run)
    assert lineage['batches'][0]['task'] == 'synthetic_t' and lineage['replays']


# ── data contracts ────────────────────────────────────────────────────────────
def test_contracts_record_receipts_revisions_and_quality(ledger):
    from api.ml import data_contracts as D
    today = datetime(2026, 11, 13, tzinfo=timezone.utc)
    values = {m: float(i) for i, m in enumerate(_months(300, (2001, 1)))}
    out = D.record({'synthetic/x': values, 'cpi_yoy': {'2020-01': 1.0}}, 'run1', today)
    c = out['contracts']['synthetic/x']
    assert c['availability'] == 'synthetic_fixture' and c['quality']['passed'] is False  # stale: ends 2025-12
    assert out['contracts']['cpi_yoy']['timing_limitation']
    # The same version judged on a later date is not a conflict: quality belongs to the run, not the version.
    D.record({'synthetic/x': values}, 'run1b', datetime(2027, 6, 1, tzinfo=timezone.utc))
    revised = dict(values); revised['2010-01'] = -1.0
    later = datetime(2026, 12, 1, tzinfo=timezone.utc)
    D.record({'synthetic/x': revised}, 'run2', later)
    assert D.as_received('synthetic/x', today.isoformat())['2010-01'] == values['2010-01']
    rev = [e for e in D.history('synthetic/x', '2010-01') if e['kind'] != 'first']
    assert len(rev) == 1 and rev[0]['value'] == -1.0
    cat = D.catalogue()
    assert {s['key'] for s in cat['series']} == {'synthetic/x', 'cpi_yoy'}
    assert next(s for s in cat['series'] if s['key'] == 'synthetic/x')['revisions_recorded'] == 1


def test_point_in_time_join_check_finds_leakage():
    from api.ml.data_contracts import check_point_in_time, target_contract
    rows = [{'origin': '2026-01', 'inputs_month': '2026-01', 'role': 'train'},
            {'origin': '2026-03', 'inputs_month': '2026-11', 'role': 'serve'},
            {'origin': '2026-09', 'inputs_month': '2026-08', 'role': 'train'}]
    problems = check_point_in_time(rows, '2026-10', known_after=3)
    assert len(problems) == 2
    t = target_contract(SimpleNamespace(name='recession_12m', question='q', known_after=24))
    assert t['horizon_months'] == 12 and 'revision' in t['revision_policy']


# ── bounded research agent ────────────────────────────────────────────────────
def test_task_suggestions_are_validated_and_research_only(ledger, monkeypatch):
    from api.ml import factor_research_agent as A
    series = {'ri_ml_extended/x_LONG': {m: 1.0 for m in _months(320, (1990, 1))}, 'short': {'2020-01': 1.}}
    with pytest.raises(ValueError):
        A.validate_task({'target_series': 'nope', 'direction': 'up', 'horizon_months': 6, 'question': 'x' * 20,
                         'mechanism': 'y' * 20, 'rejection_criterion': 'z' * 20}, series, set())
    with pytest.raises(ValueError):
        A.validate_task({'target_series': 'short', 'direction': 'sideways', 'horizon_months': 6}, series, set())
    import sys

    class Down:
        def __init__(self):
            raise RuntimeError('provider unavailable')
    monkeypatch.setitem(sys.modules, 'api.ml.institutional.application', SimpleNamespace(ExistingProviderExtractor=Down))
    out = A.propose_tasks(series, '2026-11')
    assert out['provider']['used'] is False and out['provider']['failure'] == 'RuntimeError'
    assert out['suggestions'] and all(s['status'] == 'research_only' for s in out['suggestions'])
    assert A.propose_tasks(series, '2026-11')['identity'] == out['identity']  # recorded once per catalogue


def test_generated_formulas_cannot_escape_the_grammar():
    from api.ml.factor_research_agent import compile_recipe
    series = {'a': {m: float(i) for i, m in enumerate(_months(40))}, 'b': {m: 1.0 for m in _months(40)}}
    for bad in ({'sources': ['a'], 'operation': '__import__("os")', 'window': 3},
                {'sources': ['a'], 'operation': 'change', 'window': 7},
                {'sources': ['a', 'b', 'a'], 'operation': 'spread', 'window': 3},
                {'sources': ['missing'], 'operation': 'mean', 'window': 3},
                {'sources': ['a'], 'operation': 'spread', 'window': 3}):
        with pytest.raises(ValueError):
            compile_recipe(bad, series)


# ── resumable, idempotent discovery runs ──────────────────────────────────────
def _discovery_world(monkeypatch, tmp_path, calls):
    from api.ml import factor_discovery as D, tasks, factor_research_agent, source_discovery, research_inputs, data_contracts
    from api.handlers import macro_inputs
    monkeypatch.setattr(source_discovery, 'discover', lambda *a: {})
    monkeypatch.setattr(factor_research_agent, 'propose', lambda *a: [])
    monkeypatch.setattr(factor_research_agent, 'invent', lambda *a: {})
    monkeypatch.setattr(factor_research_agent, 'propose_tasks', lambda *a: {'suggestions': []})
    monkeypatch.setattr(research_inputs, 'features', lambda: {'x': {'2026-01': 1.}})
    monkeypatch.setattr(research_inputs, 'targets', lambda task: {'2025-01': 1})
    monkeypatch.setattr(macro_inputs, '_disk_load', lambda key: None)
    monkeypatch.setattr(tasks, 'TASKS', {'t': SimpleNamespace(name='t', features=['x'], known_after=1, target=lambda: {'2025-01': 1})})
    monkeypatch.setattr(D, 'generate', lambda series: {'a': {'recipe': 'change3', 'sources': ['x'], 'values': {'2026-01': 1.}},
                                                        'b': {'recipe': 'mean6', 'sources': ['x'], 'values': {'2026-01': 2.}}})

    def evaluate(payload):
        calls.append([c['factor'] for c in payload['candidates']])
        return {'results': [{'factor': c['factor'], 'status': 'not supported'} for c in payload['candidates']]}
    monkeypatch.setattr(D, 'isolated_evaluate', evaluate)
    monkeypatch.setattr(D, 'REPORT', tmp_path / 'latest.json')
    return D


def test_retry_resumes_and_duplicate_trials_are_skipped(ledger, monkeypatch, tmp_path):
    calls = []
    D = _discovery_world(monkeypatch, tmp_path, calls)
    first = D.run('job1')
    # the batch order rotates by month (a hash of the month and the factor): compare as a set, not November's order
    assert len(calls) == 1 and sorted(calls[0]) == ['a', 'b'] and first['run_id'] == 'job1'
    # The job retries after the report was written but before it was acknowledged: no new evidence.
    assert D.run('job1')['run_id'] == 'job1' and len(calls) == 1
    assert len(L.events('evaluation')) == 2
    # A new month with identical recipes, inputs and labels: nothing new to learn, so trials are skipped.
    second = D.run('job2')
    assert len(calls) == 2 and calls[1] == [] and second['skipped_duplicates'] == 2
    assert len(L.events('trial_skipped')) == 2
    assert L.events('data_contract')[0]['identity'] == 'job2'


def test_a_crashed_attempt_resumes_under_the_same_run_without_conflicting_evidence(ledger, monkeypatch, tmp_path):
    """Regression for a live restart: attempt 1 recorded its data contract and one task, then the worker died.
    Attempt 2 must reuse that evidence, evaluate only what is missing, and finish the same run."""
    calls = []
    D = _discovery_world(monkeypatch, tmp_path, calls)
    from api.ml import tasks
    monkeypatch.setattr(tasks, 'TASKS', {'t': SimpleNamespace(name='t', features=['x'], known_after=1, target=lambda: {}),
                                         'u': SimpleNamespace(name='u', features=['x'], known_after=1, target=lambda: {})})
    real = D.isolated_evaluate

    def dies_on_second_task(payload):
        if len(calls) == 1:
            raise SystemExit('worker killed')
        return real(payload)
    monkeypatch.setattr(D, 'isolated_evaluate', dies_on_second_task)
    with pytest.raises(SystemExit):
        D.run('jobX')
    monkeypatch.setattr(D, 'isolated_evaluate', real)
    report = D.run('jobX')
    assert report['run_id'] == 'jobX' and len(calls) == 2
    assert len(L.events('evaluation')) == 4 and len(L.events('data_contract')) == 1
