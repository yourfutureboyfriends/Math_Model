"""Campaign restriction, evidence-driven retraining, matched comparison and candidate reports (isolated fixtures)."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest

from api.ml import research_ledger as L

NOW = datetime(2026, 11, 13, tzinfo=timezone.utc)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    return tmp_path


def months(n, start=(1990, 1)):
    y, m, out = start[0], start[1], []
    for _ in range(n):
        out.append(f'{y:04d}-{m:02d}')
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


# ── campaigns ─────────────────────────────────────────────────────────────────
def test_campaign_hides_its_final_cohort_from_development_and_logs_access(ledger, monkeypatch):
    from api.ml import campaigns, research_inputs
    monkeypatch.setattr(research_inputs, '_labels', lambda task: {'2026-10': 1, '2026-11': 0, '2026-12': 1, '2027-01': 0})
    task = SimpleNamespace(name='oil_up_3m')
    assert set(research_inputs.targets(task)) == {'2026-10', '2026-11', '2026-12', '2027-01'}
    c = campaigns.open_campaign('oil test', ['oil_up_3m'], 'alice', now=NOW)
    assert c['final_start'] == '2026-12' and c['development_through'] == '2026-10' and c['untouched']
    assert set(research_inputs.targets(task)) == {'2026-10', '2026-11'}  # development path cannot see the final cohort
    assert set(research_inputs.targets(task, 'scoring')) == {'2026-10', '2026-11'}  # round 3: scoring is restricted too
    assert set(research_inputs.targets(task, 'collection')) == {'2026-10', '2026-11', '2026-12', '2027-01'}
    with pytest.raises(campaigns.Hold):  # an open (unsealed) campaign cannot be evaluated; nothing is read
        campaigns.final_evaluate(c['campaign_id'], 'bob', now=NOW)
    inv = campaigns.invalidate(c['campaign_id'], 'bob', 'final outcomes were used to choose a recipe')
    assert inv['state'] == 'invalidated' and not inv['untouched']
    assert set(research_inputs.targets(task)) == {'2026-10', '2026-11', '2026-12', '2027-01'}
    with pytest.raises(campaigns.Hold):
        campaigns.final_evaluate(c['campaign_id'], 'bob')


def test_campaign_unknown_tasks_are_rejected(ledger):
    from api.ml import campaigns
    with pytest.raises(ValueError):
        campaigns.open_campaign('bad', ['nope'], 'alice')
    # Budget races are covered by test_ml_round3.test_concurrent_registration_cannot_exceed_the_candidate_budget.


def test_candidate_stages(ledger):
    from api.ml import campaigns
    assert campaigns.candidate_stage(evaluation={'status': 'not supported'}) == 'exploratory'
    assert campaigns.candidate_stage(evaluation={'status': 'needs prospective validation'}) == 'historically_validated'
    gate = {'eligible': False, 'requirements': [{'key': 'incumbent_cohort', 'status': 'missing'}]}
    assert campaigns.candidate_stage(candidate={'identity': 'x'}, gate=gate) == 'awaiting_prospective_outcomes'
    assert campaigns.candidate_stage(candidate={'identity': 'x'}, gate={'eligible': True}) == 'eligible'


# ── retraining ────────────────────────────────────────────────────────────────
def _retrain_world(monkeypatch, quality=True, drift=0.0):
    from api.ml import jobs, tasks
    monkeypatch.setitem(tasks.TASKS, 'synthetic_t', SimpleNamespace(name='synthetic_t', features=['x'], known_after=1))
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.},
              {'mean': [0., 0.], 'scale': [1., 1.], 'coef': [0., 1.], 'intercept': 0.}]
    L.append('candidate', 'c1', {'specification': {'features': ['x'], 'task': 'synthetic_t', 'factor': 'f', 'known_after': 1,
                                                   'screening_id': 's1'}, 'models': models, 'model_digest': L.digest(models),
                                 'trained_through': '2025-06', 'enrolled_month': '2025-07', 'uncertainty': {'alpha': .1}})
    ms = months(24, (2024, 11))
    base = {'x': {m: drift for m in ms}}
    contracts = {'x': {'quality': {'passed': quality, 'failures': [] if quality else ['interior gaps 30% of span']}}}
    L.append('data_contract', 'run1', {'series': contracts, 'recorded_at': NOW.isoformat()})
    monkeypatch.setattr(jobs, 'submit', lambda *a, **k: (_submitted.append((a, k)), {'created': True, 'job': {'id': 'job' + str(len(_submitted))}})[1])
    global _recipes
    _recipes = {'f': {'values': {m: drift for m in ms}}}
    return base, {'synthetic_t': {m: 1 for m in ms}}


_submitted = []
_recipes = None


def test_new_labels_trigger_one_idempotent_retrain_then_cooldown(ledger, monkeypatch):
    from api.ml import retraining
    _submitted.clear()
    base, labels = _retrain_world(monkeypatch)
    out = retraining.check(base, labels, NOW, recipes=_recipes)
    r = out['results'][0]
    assert r['decision'] == 'retrain' and 'labels matured since training' in r['reasons'][0]
    assert _submitted[0][1]['idempotency_key'] == 'retrain:c1:1:try1'  # bounded retry identity
    again = retraining.check(base, labels, NOW, recipes=_recipes)
    assert again['results'][0]['decision'] == 'cooldown' and len(_submitted) == 1


def test_broken_inputs_are_an_incident_not_a_retrain(ledger, monkeypatch):
    from api.ml import retraining
    _submitted.clear()
    base, labels = _retrain_world(monkeypatch, quality=False, drift=5.0)
    r = retraining.check(base, labels, NOW, recipes=_recipes)['results'][0]
    assert r['decision'] == 'investigate' and r['drift_streak'] == 0 and not _submitted
    assert L.events('retrain_trigger')[0]['decision'] == 'investigate'


# Drift streak behaviour over distinct evidence windows: test_ml_round3.test_repeated_unchanged_checks_do_not_advance_streaks.


def test_pause_blocks_retraining_and_survives_restart(ledger, monkeypatch):
    from api.ml import retraining
    _submitted.clear()
    base, labels = _retrain_world(monkeypatch)
    retraining.set_paused(True, 'risk', 'investigating a data incident')
    assert retraining.check(base, labels, NOW, recipes=_recipes)['results'][0]['decision'] == 'paused' and not _submitted
    assert retraining.status()['paused']['by'] == 'risk'  # read back from the persisted control table
    retraining.set_paused(False, 'risk')
    assert retraining.check(base, labels, NOW, recipes=_recipes)['results'][0]['decision'] == 'retrain'


def test_retrain_creates_a_new_shadow_generation_without_touching_production(ledger, monkeypatch):
    from api.ml import factor_discovery, factor_serving, retraining, research_inputs, tasks
    task = SimpleNamespace(name='synthetic_t', features=['x'], known_after=1)
    monkeypatch.setitem(tasks.TASKS, 'synthetic_t', task)
    rng = np.random.default_rng(1)
    ms = months(260, (2004, 1))
    x = {m: float(v) for m, v in zip(ms, rng.normal(size=260))}
    f = {m: float(v) for m, v in zip(ms, rng.normal(size=260))}
    y = {m: int(v) for m, v in zip(ms, rng.integers(0, 2, 260))}
    monkeypatch.setattr(factor_discovery, 'load_series', lambda: ({'x': x}, {'x': x}))
    monkeypatch.setattr(factor_discovery, 'generate', lambda s: {'f': {'values': f}})
    monkeypatch.setattr(research_inputs, 'targets', lambda t, purpose='development': y)
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.}] * 2
    L.append('candidate', 'c1', {'specification': {'features': ['x'], 'task': 'synthetic_t', 'factor': 'f', 'known_after': 1,
                                                   'screening_id': 's1', 'recipe': 'mean6', 'sources': ['x']},
                                 'models': models, 'model_digest': L.digest(models), 'enrolled_month': '2025-01'})
    # The job rechecks its trigger at execution time, so a valid recorded trigger and passing contracts must exist.
    L.append('data_contract', 'r1', {'series': {'x': {'quality': {'passed': True}}}, 'recorded_at': NOW.isoformat()})
    with retraining.connect() as c:
        c.execute('INSERT INTO state(candidate,drift_streak,perf_streak,last) VALUES(?,?,?,?)',
                  ('c1', 0, 0, json.dumps({'decision': 'retrain', 'generation_next': 1})))
    out = retraining.retrain('c1', now=NOW)
    assert out['created'] and out['generation'] == 1 and out['production_changed'] is False
    new = next(c for c in L.events('candidate', 10) if c['identity'] == out['candidate_id'])
    assert new['specification']['retrain_of'] == 'c1' and new['stage'] == 'shadow'
    assert retraining.retrain('c1', now=NOW)['created'] is False  # same generation is not duplicated
    assert factor_serving.pointers(fresh=True) == {}


# ── matched comparison ────────────────────────────────────────────────────────
def test_matched_comparison_is_deterministic_records_cost_and_marks_exclusions(ledger):
    from api.ml import comparison
    rng = np.random.default_rng(2)
    ms = months(300)
    x = rng.normal(size=300)
    f = rng.normal(size=300)
    y = (x + f + rng.normal(scale=.5, size=300) > 0).astype(int)
    payload = {'features': ['x'], 'known_after': 3, 'base': {'x': dict(zip(ms, x.tolist()))}, 'targets': dict(zip(ms, y.tolist())),
               'origin': '2020-01', 'factor_values': dict(zip(ms, f.tolist()))}
    a = comparison.run_payload(payload)
    assert a['available'] and set(a['models']) == {'base_rate', 'logistic', 'boosting', 'neural_bagged',
                                                    'base_rate+factor', 'logistic+factor', 'boosting+factor', 'neural_bagged+factor'}
    assert a['models']['logistic+factor']['brier'] < a['models']['logistic']['brier']  # the informative factor helps here
    assert a['models']['base_rate']['auc'] is None and a['models']['neural_bagged']['cost']['fits'] > 0
    assert 'deep_sequence' in a['excluded']
    b = comparison.run_payload(payload)
    assert {k: v['brier'] for k, v in a['models'].items()} == {k: v['brier'] for k, v in b['models'].items()}


# ── candidate report ──────────────────────────────────────────────────────────
def test_screened_candidate_report_is_built_from_recorded_evidence(ledger):
    from api.ml import candidate_report
    L.append('evaluation', 'runA:c9', {'candidate_id': 'c9', 'run_id': 'runA', 'factor': 'x:mean6', 'task': 'oil_up_3m',
                                       'status': 'not supported after multiplicity control', 'adjusted_p': .4, 'trials_searched': 48,
                                       'p_value': .01, 'recipe': 'mean6', 'sources': ['x']})
    listing = candidate_report.listing()
    assert listing['candidates'][0]['stage'] == 'exploratory'
    r = candidate_report.report('c9')
    assert r['decision'] == 'hold' and r['requirements'][0]['status'] == 'failed'
    assert all(q['status'] == 'not_reached' for q in r['requirements'][1:])
    assert 'adjusted p 0.400 after 48 trials' in r['requirements'][0]['reason']
    assert r['next_action'].startswith('Not promotable') and r['earliest_maturity'] is None
    with pytest.raises(LookupError):
        candidate_report.report('missing')
