"""Lifecycle transitions, the frozen-horizon shadow path, and the multiplicity control.

Every test here isolates `research_ledger.ROOT` into tmp_path and mocks the serving-owner boundary,
so none of them writes to `api/macro_terminal.db` or the live research ledger.
"""
from datetime import datetime, timezone
from types import SimpleNamespace
import sqlite3

import numpy as np
import pandas as pd
import pytest

from api.ml import lifecycle
from api.ml import research_ledger as L


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(L, 'ROOT', tmp_path)


def archive(end='2026-10', periods=360, seed=7):
    """A monthly archive whose newest complete month is `end`, as a publication lag produces."""
    months = pd.date_range(end=end + '-01', periods=periods, freq='MS').strftime('%Y-%m')
    rng = np.random.default_rng(seed)
    return months, dict(zip(months, rng.normal(size=periods)))


def make_task(name='hz_task', known_after=4):
    return SimpleNamespace(name=name, features=['a'], known_after=known_after,
                           target=lambda: {'2026-12': 1, '2026-06': 0})


# ── frozen horizon: the fix for a shadow arm that could never issue a forecast ────────────────────
def test_shadow_variant_freezes_a_horizon_that_clears_the_calendar(ledger):
    from api.ml.factor_shadow import cycle, enroll
    months, series = archive()
    base = {'a': series}
    factor = dict(zip(months, np.random.default_rng(3).normal(size=len(months))))
    targets = {m: int(i % 7 > 3) for i, m in enumerate(months)}
    task = make_task()
    enroll('screen-1', {'task': task.name, 'factor': 'f', 'features': ['a'], 'known_after': 4},
           task, base, factor, targets, '2026-11', 'snapshot')
    candidate = L.events('candidate')[0]
    # Features end 2026-10 while the calendar month is 2026-11, so a one-month-ahead origin would
    # already have begun. The frozen horizon is the lag plus one.
    assert candidate['horizon'] == 2
    assert '2 month(s) before the target' in candidate['protocol']

    cycle(base, {'f': {'values': factor}}, {task.name: task}, datetime(2026, 11, 5, tzinfo=timezone.utc))
    forecast = L.events('forecast')[0]
    assert forecast['origin'] == '2026-12'
    assert forecast['as_of'] == '2026-10'
    assert forecast['horizon'] == 2
    assert forecast['issued_at'] < '2026-12-01T00:00:00+00:00'
    assert not L.events('abstention')


def test_a_staller_archive_abstains_instead_of_backdating(ledger):
    from api.ml.factor_shadow import cycle, enroll
    months, series = archive()
    base = {'a': series}
    factor = dict(zip(months, np.random.default_rng(3).normal(size=len(months))))
    targets = {m: int(i % 7 > 3) for i, m in enumerate(months)}
    task = make_task()
    enroll('screen-2', {'task': task.name, 'factor': 'f', 'features': ['a'], 'known_after': 4},
           task, base, factor, targets, '2026-11', 'snapshot')
    horizon = L.events('candidate')[0]['horizon']
    # A month later the archive has not advanced: the frozen horizon no longer clears the calendar,
    # so the origin it would target has already begun and the honest answer is to withhold.
    cycle(base, {'f': {'values': factor}}, {task.name: task}, datetime(2026, 12, 5, tzinfo=timezone.utc))
    assert not L.events('forecast')
    abstention = L.events('abstention')[0]
    assert abstention['origin'] == '2026-12' and abstention['as_of'] == '2026-10'
    assert f'{horizon}-month horizon' in abstention['reason'] and 'already begun' in abstention['reason']


def test_an_expired_candidate_is_not_resurrected(ledger):
    from api.ml.factor_shadow import cycle, enroll
    months, series = archive()
    base = {'a': series}
    factor = dict(zip(months, np.random.default_rng(3).normal(size=len(months))))
    targets = {m: int(i % 7 > 3) for i, m in enumerate(months)}
    task = make_task()
    enroll('screen-9', {'task': task.name, 'factor': 'f', 'features': ['a'], 'known_after': 4},
           task, base, factor, targets, '2026-11', 'snapshot')
    # Beyond the 12-month enrollment window the frozen artifact is inert: it neither forecasts nor
    # abstains, and says nothing about a period it was never authorized to cover.
    cycle(base, {'f': {'values': factor}}, {task.name: task}, datetime(2028, 11, 5, tzinfo=timezone.utc))
    assert not L.events('forecast') and not L.events('abstention')


def test_re_enrolling_the_same_screening_recipe_does_not_spawn_a_look_alike(ledger):
    from api.ml.factor_shadow import enroll
    months, series = archive()
    base = {'a': series}
    factor = dict(zip(months, np.random.default_rng(3).normal(size=len(months))))
    targets = {m: int(i % 7 > 3) for i, m in enumerate(months)}
    task = make_task()
    spec = {'task': task.name, 'factor': 'f', 'features': ['a'], 'known_after': 4}
    enroll('screen-3', spec, task, base, factor, targets, '2026-11', 'snapshot')
    first = L.events('candidate')[0]['identity']
    enroll('screen-3', spec, task, base, factor, targets, '2026-12', 'snapshot')
    assert [c['identity'] for c in L.events('candidate')] == [first]
    assert L.events('candidate')[0]['specification']['screening_id'] == 'screen-3'


# ── calibration state ────────────────────────────────────────────────────────────────────────────
def test_calibration_states_are_derived_at_read_time():
    now = datetime(2026, 11, 1, tzinfo=timezone.utc)
    assert lifecycle.calibration_state({'count': 0, 'quantile': None}, now)['calibration'] == 'insufficient'
    assert lifecycle.calibration_state({'count': 64, 'quantile': .4}, now)['calibration'] == 'unknown'
    stale = lifecycle.calibration_state({'count': 64, 'quantile': .4, 'calibrated_through': '2019-01'}, now)
    assert stale['calibration'] == 'stale' and '94 months old' in stale['calibration_detail']
    current = lifecycle.calibration_state({'count': 64, 'quantile': .4, 'calibrated_through': '2026-01'}, now)
    assert current['calibration'] == 'current'


# ── the promotion gate must hold, not approximate ────────────────────────────────────────────────
def test_incumbent_cohort_names_what_is_missing(ledger, monkeypatch):
    from api.ml import engine
    L.append('candidate', 'cand', {'specification': {'task': 'recession_12m'}, 'uncertainty': None})
    monkeypatch.setattr(lifecycle, 'incumbent', lambda task: {'model': 'champion', 'identity': 'native:recession_12m:champion'})
    monkeypatch.setattr(engine, '_init', lambda: None)
    monkeypatch.setattr(engine, '_conn', lambda: _empty_conn())
    cohort = lifecycle.incumbent_cohort('cand')
    assert cohort['available'] is False
    assert 'No matured target month' in cohort['reason']
    assert cohort['counts']['candidate_forecasts'] == 0 and cohort['counts']['incumbent_forecasts'] == 0


def _empty_conn():
    """An in-memory stand-in for the native engine's tables, so no test touches api/macro_terminal.db."""
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.execute('CREATE TABLE ml_forecasts (task TEXT, model TEXT, month TEXT, probability REAL, logged_at TEXT,'
              ' target_version TEXT, artifact TEXT, info_cutoff TEXT)')
    c.execute('CREATE TABLE ml_promotions (task TEXT PRIMARY KEY, model TEXT, approved_by TEXT,'
              ' approved_at TEXT, note TEXT, model_version TEXT)')
    return c


def _log_incumbent(conn, task, model, months, probability, day='01', legacy=False):
    from api.ml.forecast_contract import target_version
    conn.executemany('INSERT INTO ml_forecasts VALUES(?,?,?,?,?,?,?,?)',
                     [(task, model, m, probability, f'{m}-{day}T07:00:00+00:00',
                       None if legacy else target_version(), None if legacy else f'native:{task}:{model}:{m}-abc',
                       None if legacy else m) for m in months])


def _factor_forecast(origin, challenger):
    from api.ml.forecast_contract import target_version, _shift
    return {'candidate_id': 'cand', 'origin': origin, 'challenger': challenger, 'task': 'recession_12m',
            'issued_at': _shift(origin, -1) + '-15T08:30:00+00:00', 'as_of': _shift(origin, -2),
            'target_schema': target_version(), 'model_digest': 'd' * 64}


def _consecutive_months(count, start_year=2000):
    return [f'{start_year + i // 12}-{i % 12 + 1:02d}' for i in range(count)]


def test_a_matched_incumbent_cohort_is_paired_on_shared_origins_only(ledger, monkeypatch):
    from api.ml import engine
    monkeypatch.setattr(lifecycle, 'incumbent', lambda task: {'model': 'champion', 'identity': 'native:recession_12m:champion'})
    monkeypatch.setattr(engine, '_init', lambda: None)
    conn = _empty_conn()
    # The incumbent logged .70/.30/.50 on time; it has no entry for 2023-03 at all.
    for month, p in (('2023-01', .70), ('2023-02', .30), ('2023-04', .50)):
        _log_incumbent(conn, 'recession_12m', 'champion', [month], p)
    monkeypatch.setattr(engine, '_conn', lambda: conn)
    L.append('candidate', 'cand', {'specification': {'task': 'recession_12m', 'known_after': 24}, 'uncertainty': None,
                                   'model_digest': 'd' * 64})
    for origin, target, challenger in (('2023-01', 1, .90), ('2023-02', 0, .10), ('2023-03', 1, .80)):
        L.append('forecast', 'cand:' + origin, _factor_forecast(origin, challenger))
        L.append('outcome', 'cand:' + origin, {'candidate_id': 'cand', 'origin': origin, 'target': target})
    cohort = lifecycle.incumbent_cohort('cand')
    assert cohort['available'] is True
    # 2023-03 has no incumbent forecast and 2023-04 no candidate forecast: excluded and counted, not imputed.
    assert cohort['origins'] == 2 and (cohort['from'], cohort['to']) == ('2023-01', '2023-02')
    assert cohort['exclusions']['pair'] == {'no_counterpart': 2}
    assert cohort['candidate_brier'] == pytest.approx(((.9 - 1) ** 2 + (.1 - 0) ** 2) / 2)
    assert cohort['incumbent_brier'] == pytest.approx(((.7 - 1) ** 2 + (.3 - 0) ** 2) / 2)
    assert cohort['sufficient'] is False        # 2 paired origins, 24 required


def test_incumbent_log_excludes_obsolete_model_versions(monkeypatch):
    """Deep/average rows survive under every fingerprint they were trained with. An obsolete one
    describes a model that no longer serves, so it must not enter the cohort."""
    from api.ml import deep_config, engine
    monkeypatch.setattr(engine, '_init', lambda: None)
    monkeypatch.setattr(deep_config, 'fingerprint', lambda: 'LIVE')
    conn = _empty_conn()
    for model, p in (('deep_sequence', .10), ('deep_sequence__LIVE', .20), ('deep_sequence__OLD', .99), ('champion', .50)):
        _log_incumbent(conn, 'oil_up_3m', model, ['2026-01'], p)
    monkeypatch.setattr(engine, '_conn', lambda: conn)
    assert sorted(r['probability'] for r in lifecycle.incumbent_log('oil_up_3m', 'deep_sequence')) == [.10, .20]
    assert [r['probability'] for r in lifecycle.incumbent_log('oil_up_3m', 'champion')] == [.50]


def test_legacy_incumbent_rows_without_timing_metadata_are_excluded_not_assumed(ledger, monkeypatch):
    from api.ml import engine
    monkeypatch.setattr(lifecycle, 'incumbent', lambda task: {'model': 'champion', 'identity': 'native:recession_12m:champion'})
    monkeypatch.setattr(engine, '_init', lambda: None)
    conn = _empty_conn()
    origins = _consecutive_months(30)
    _log_incumbent(conn, 'recession_12m', 'champion', origins, .5, legacy=True)
    monkeypatch.setattr(engine, '_conn', lambda: conn)
    L.append('candidate', 'cand', {'specification': {'task': 'recession_12m', 'known_after': 24}, 'model_digest': 'd' * 64})
    for m in origins:
        L.append('forecast', 'cand:' + m, _factor_forecast(m, .9))
        L.append('outcome', 'cand:' + m, {'candidate_id': 'cand', 'origin': m, 'target': 1})
    cohort = lifecycle.incumbent_cohort('cand')
    assert cohort['available'] is False
    assert cohort['exclusions']['incumbent'] == {'missing_target_version': 30, 'missing_artifact_identity': 30}


def test_promotion_with_a_cohort_still_holds_when_the_bundle_cannot_be_verified(ledger, monkeypatch):
    from api.ml import engine
    monkeypatch.setattr(lifecycle, 'incumbent', lambda task: {'model': 'champion', 'identity': 'native:recession_12m:champion'})
    monkeypatch.setattr(engine, '_init', lambda: None)
    conn = _empty_conn()
    origins = _consecutive_months(30)
    _log_incumbent(conn, 'recession_12m', 'champion', origins, .5)
    monkeypatch.setattr(engine, '_conn', lambda: conn)
    L.append('candidate', 'cand', {'specification': {'task': 'recession_12m', 'known_after': 24},
                                   'model_digest': 'd' * 64,
                                   'uncertainty': {'count': 64, 'quantile': .4, 'calibrated_through': '2026-06'}})
    for m in origins:
        L.append('forecast', 'cand:' + m, _factor_forecast(m, .9))
        L.append('outcome', 'cand:' + m, {'candidate_id': 'cand', 'origin': m, 'target': 1})
    cohort = lifecycle.incumbent_cohort('cand')
    assert cohort['sufficient'] is True and cohort['brier_gain_vs_incumbent'] > 0
    record = lifecycle.transition('factor:cand', 'promote', 'alice', ['pm'], '')
    # A favourable cohort is not enough: the gate re-verifies the frozen bundle (absent here) and every other
    # requirement, and holds with the specific reasons.
    assert record['result']['decision'] == 'hold'
    keys = {r['key']: r['status'] for r in record['result']['requirements']}
    assert keys['bundle'] == 'failed' and keys['input_contracts'] == 'missing' and keys['incumbent_cohort'] == 'passed'


def test_promotion_without_paired_incumbent_evidence_is_recorded_as_a_hold(ledger, monkeypatch):
    from api.ml import engine
    monkeypatch.setattr(lifecycle, 'incumbent', lambda task: {'model': 'champion', 'identity': 'native:recession_12m:champion'})
    monkeypatch.setattr(engine, '_init', lambda: None)
    monkeypatch.setattr(engine, '_conn', lambda: _empty_conn())
    L.append('candidate', 'cand', {'specification': {'task': 'recession_12m'},
                                   'uncertainty': {'count': 64, 'quantile': .4, 'calibrated_through': '2026-06'}})
    record = lifecycle.transition('factor:cand', 'promote', 'alice', ['pm'], 'please')
    assert record['result']['decision'] == 'hold'
    assert 'No matured target month forecast by both' in record['result']['reason']
    assert L.events('hold')[0]['by'] == 'alice'
    assert not L.events('transition')


def test_transition_requires_an_identified_user_and_a_known_action(ledger):
    with pytest.raises(PermissionError):
        lifecycle.transition('factor:cand', 'retire', '')
    with pytest.raises(ValueError):
        lifecycle.transition('factor:cand', 'delete', 'alice')
    with pytest.raises(ValueError):
        lifecycle.transition('unknown:cand', 'retire', 'alice')


def test_rolling_back_a_factor_that_never_served_is_held_with_its_own_reason(ledger):
    L.append('candidate', 'cand', {'specification': {'task': 'recession_12m'}})
    record = lifecycle.transition('factor:cand', 'rollback', 'alice', ['pm'], '')
    assert record['result']['decision'] == 'hold'
    assert 'never served' in record['result']['reason']
    assert not L.events('retirement')


def test_factor_retirement_stops_issuing_but_keeps_scoring_outstanding_forecasts(ledger):
    from api.ml import factor_shadow as S
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.},
              {'mean': [0., 0.], 'scale': [1., 1.], 'coef': [0., 1.], 'intercept': 0.}]
    L.append('candidate', 'c', {'specification': {'features': ['x'], 'task': 't', 'factor': 'f', 'known_after': 1},
                                'models': models, 'model_digest': L.digest(models), 'enrolled_month': '2026-01',
                                'stage': 'shadow', 'uncertainty': None})
    tasks = {'t': SimpleNamespace(name='t', features=['x'], known_after=1, target=lambda: {'2026-02': 1})}
    S.cycle({'x': {'2026-01': 0.}}, {'f': {'values': {'2026-01': 1.}}}, tasks,
            datetime(2026, 1, 3, tzinfo=timezone.utc))
    assert len(L.events('forecast')) == 1

    lifecycle.transition('factor:c', 'retire', 'bob', ['risk'], 'withdrawing')
    assert lifecycle.retired() == {'c'}
    # A retired candidate issues nothing new...
    S.cycle({'x': {'2026-02': 0.}}, {'f': {'values': {'2026-02': 1.}}}, tasks,
            datetime(2026, 2, 3, tzinfo=timezone.utc))
    assert len(L.events('forecast')) == 1
    # ...but the origin it already committed to is still scored once it matures.
    S.cycle({}, {}, tasks, datetime(2026, 4, 3, tzinfo=timezone.utc))
    assert len(L.events('outcome')) == 1
    assert len(L.events('shadow_score')) == 1
    retiring_again = lifecycle.transition('factor:c', 'retire', 'bob', ['risk'], '')
    assert retiring_again['result'] == {'decision': 'hold', 'reason': 'Already retired'}


def test_a_revised_label_is_recorded_beside_the_original_not_over_it(ledger):
    from api.ml import factor_shadow as S
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.},
              {'mean': [0., 0.], 'scale': [1., 1.], 'coef': [0., 1.], 'intercept': 0.}]
    L.append('candidate', 'c', {'specification': {'features': ['x'], 'task': 't', 'factor': 'f', 'known_after': 1},
                                'models': models, 'model_digest': L.digest(models), 'enrolled_month': '2026-01',
                                'stage': 'shadow', 'uncertainty': None})
    observed = {'2026-02': 1}
    tasks = {'t': SimpleNamespace(name='t', features=['x'], known_after=1, target=lambda: dict(observed))}
    S.cycle({'x': {'2026-01': 0.}}, {'f': {'values': {'2026-01': 1.}}}, tasks,
            datetime(2026, 1, 3, tzinfo=timezone.utc))
    S.cycle({}, {}, tasks, datetime(2026, 4, 3, tzinfo=timezone.utc))
    assert len(L.events('outcome')) == 1 and L.events('outcome')[0]['target'] == 1
    assert not L.events('label_revision')

    observed['2026-02'] = 0                       # the archive was revised underneath the scored origin
    S.cycle({}, {}, tasks, datetime(2026, 5, 3, tzinfo=timezone.utc))
    revision = L.events('label_revision')[0]
    assert revision['originally_scored'] == 1 and revision['revised_to'] == 0
    # The scored outcome is untouched, so every score derived from it still means what it said.
    assert len(L.events('outcome')) == 1 and L.events('outcome')[0]['target'] == 1
    assert L.events('shadow_score')[0]['origins'] == 1

    S.cycle({}, {}, tasks, datetime(2026, 6, 3, tzinfo=timezone.utc))
    assert len(L.events('label_revision')) == 1   # recorded once, not once per cycle

    observed['2026-02'] = 1                       # revised back to the value that was scored
    S.cycle({}, {}, tasks, datetime(2026, 7, 3, tzinfo=timezone.utc))
    assert len(L.events('label_revision')) == 1   # no standing disagreement, so no new record


def test_an_immature_forecast_from_an_expired_candidate_does_not_fetch_labels(ledger):
    """The scoring loop walks every forecast ever issued, including ones whose candidate has expired.
    An immature origin must short-circuit before paying for a label lookup it cannot use."""
    from api.ml import factor_shadow as S
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.},
              {'mean': [0., 0.], 'scale': [1., 1.], 'coef': [0., 1.], 'intercept': 0.}]
    # Enrolled two years ago, so it is outside the 12-month issuing window and never touched above.
    L.append('candidate', 'old', {'specification': {'features': ['x'], 'task': 't', 'factor': 'f', 'known_after': 1},
                                  'models': models, 'model_digest': L.digest(models), 'enrolled_month': '2024-01',
                                  'stage': 'shadow', 'uncertainty': None})
    L.append('forecast', 'old:2026-02', {'candidate_id': 'old', 'task': 't', 'origin': '2026-02',
                                         'issued_at': '2026-01-03T00:00:00+00:00', 'baseline': .5, 'challenger': .6,
                                         'model_digest': L.digest(models), 'known_after': 1, 'label_set': [0, 1]})
    calls = []

    def expensive():
        calls.append(1)
        return {'2026-02': 1}

    tasks = {'t': SimpleNamespace(name='t', features=['x'], known_after=1, target=expensive)}
    S.cycle({}, {}, tasks, datetime(2026, 1, 5, tzinfo=timezone.utc))
    assert calls == [] and not L.events('outcome')
    S.cycle({}, {}, tasks, datetime(2026, 4, 3, tzinfo=timezone.utc))
    assert calls and len(L.events('outcome')) == 1


# ── coverage monitoring ──────────────────────────────────────────────────────────────────────────
def test_coverage_is_reported_against_the_nominal_rate(ledger):
    L.append('shadow_score', 'c:24', {'candidate_id': 'c', 'origins': 24, 'realized_coverage': .70,
                                      'nominal_coverage': .90, 'brier_gain': .001, 'coverage_note': 'n'})
    out = lifecycle.coverage('c')
    assert out['available'] is True and out['origins'] == 24
    assert out['coverage_gap'] == -.2 and out['coverage_state'] == 'under-covering'
    assert lifecycle.coverage('missing') == {'available': False,
                                             'reason': 'No matured prospective origin yet', 'origins': 0}


def test_coverage_withholds_a_verdict_on_a_small_sample(ledger):
    L.append('shadow_score', 'c:3', {'candidate_id': 'c', 'origins': 3, 'realized_coverage': .0,
                                     'nominal_coverage': .9, 'brier_gain': .0})
    out = lifecycle.coverage('c')
    assert 'coverage_gap' not in out
    assert out['coverage_state'] == 'too few matured origins to judge'


# ── the search-size control ──────────────────────────────────────────────────────────────────────
def test_a_positive_gain_from_a_wide_search_is_not_called_supported():
    from api.ml.factor_evaluation import decide
    raw = {'discovery_gain': 1e-4, 'recent_48m_gain': 1e-4, 'evaluation_months': 120, 'p_value': .04}
    assert decide(raw, 1, 'f')['status'] == 'needs prospective validation'
    searched = decide(raw, 24, 'f')
    assert searched['status'] == 'not supported after multiplicity control'
    assert searched['adjusted_p'] == pytest.approx(.96)
    assert searched['trials_searched'] == 24
    assert decide({'discovery_gain': -1., 'recent_48m_gain': 1., 'p_value': .0}, 1, 'f')['status'] == 'not supported'
    assert decide({'status': 'evaluation failed', 'reason': 'ValueError'}, 24, 'f')['status'] == 'evaluation failed'


def test_the_bootstrap_p_value_is_deterministic_and_respects_serial_dependence():
    from api.ml.factor_evaluation import block_bootstrap_p
    rng = np.random.default_rng(0)
    gains = (rng.normal(size=400) + np.repeat(rng.normal(scale=.4, size=40), 10)).tolist()
    first = block_bootstrap_p(gains, draws=200)
    assert first == block_bootstrap_p(gains, draws=200)
    assert block_bootstrap_p(gains[:12], draws=200) is None
    strong = [g + 3. for g in gains]
    assert block_bootstrap_p(strong, draws=200) <= first


# ── the contract the frontend actually reads ─────────────────────────────────────────────────────
def test_a_full_factor_record_carries_every_field_the_registry_ui_reads(ledger, monkeypatch):
    """No factor candidate exists in production evidence yet, so the shape the UI renders against is
    pinned here instead: build one real record through the real code path and assert the contract."""
    from api.ml import autonomous, engine, deep_config
    from api.ml import factor_shadow as S
    monkeypatch.setattr(deep_config, 'fingerprint', lambda: 'fp')
    monkeypatch.setattr(autonomous, 'runtime_directory', lambda: L.ROOT / 'absent')
    monkeypatch.setattr(autonomous, 'served', lambda task: None)
    monkeypatch.setattr(engine, 'registry', lambda: {'stages': [], 'promotions': []})
    monkeypatch.setattr(engine, '_init', lambda: None)
    monkeypatch.setattr(engine, '_conn', _empty_conn)

    months, series = archive()
    base = {'a': series}
    factor = dict(zip(months, np.random.default_rng(3).normal(size=len(months))))
    targets = {m: int(i % 7 > 3) for i, m in enumerate(months)}
    task = make_task('oil_up_3m')
    from api.ml.factor_shadow import enroll
    enroll('screen-x', {'task': task.name, 'factor': 'oil6:mean6', 'features': ['a'], 'known_after': 4,
                        'hypothesis': {'hypothesis': 'h', 'mechanism': 'm', 'rejection_criterion': 'r'}},
           task, base, factor, targets, '2026-11', 'snap')
    identity = L.events('candidate')[0]['identity']
    S.cycle(base, {'oil6:mean6': {'values': factor}}, {task.name: task},
            datetime(2026, 11, 5, tzinfo=timezone.utc))
    assert len(L.events('forecast')) == 1
    L.append('transition', identity + ':retire:now', {'identity': 'factor:' + identity, 'action': 'retire',
                                                      'by': 'alice', 'at': '2026-11-06T00:00:00+00:00',
                                                      'result': {'decision': 'applied', 'adapter': 'ledger'}})
    L.append('hold', identity + ':promote:now', {'identity': 'factor:' + identity, 'action': 'promote',
                                                 'by': 'bob', 'at': '2026-11-06T00:00:00+00:00',
                                                 'result': {'decision': 'hold', 'reason': 'no cohort'}})

    record = next(r for r in lifecycle.status()['records'] if r['id'] == 'factor:' + identity)
    # Every field FactorDiscovery.tsx dereferences, asserted against real output rather than a mock.
    assert record['family'] == 'factor' and record['task'] == 'oil_up_3m'
    assert record['name'] == 'oil6:mean6' and record['stage'] == 'shadow'
    assert record['horizon'] == 2 and record['artifact_digest']
    assert record['issued_forecasts'] == 1 and record['observed_origins'] == 0
    assert record['hypothesis']['mechanism'] == 'm'
    assert record['incumbent_cohort']['available'] is False
    assert record['coverage'] == {'available': False, 'reason': 'No matured prospective origin yet', 'origins': 0}
    assert record['uncertainty']['calibration'] in ('current', 'stale', 'insufficient', 'unknown')
    assert record['promotion_eligible'] is False
    assert any('serving incumbent' in b for b in record['promotion_blockers'])
    assert record['actions'] == ['retire']            # promote is withheld while blockers stand

    forecast = L.events('forecast')[0]
    for field in ('task', 'as_of', 'horizon', 'origin', 'issued_at', 'label_set'):
        assert field in forecast
    assert forecast['uncertainty']['count'] == 64 and 'status' in forecast['uncertainty']


def test_the_discovery_status_payload_carries_every_key_the_ui_reads(tmp_path, monkeypatch):
    from api.ml import factor_discovery as D
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    monkeypatch.setattr(D, 'REPORT', tmp_path / 'report.json')
    L.append('run_started', 'r1', {'code': {}, 'seed': 0})            # never settled
    L.append('source_version', 'b:S1', {'series': 'S1', 'title': 'T', 'url': 'u', 'snapshot': 'x',
                                        'history_months': 300, 'units': 'Index', 'lag_months': 3,
                                        'release_delay_months': 3, 'seasonal_adjustment': 'SA',
                                        'usage': 'terms', 'scope': 'research only'})
    L.append('source_rejected', 'b:S2', {'series': 'S2', 'reason': 'ValueError', 'detail': 'Stale source'})
    L.append('agent_proposals', 'h1', {'proposals': [{'factor': 'f', 'hypothesis': 'h',
                                                     'mechanism': 'm', 'rejection_criterion': 'r'}]})
    L.append('agent_unavailable', 'h2', {'reason': 'RuntimeError'})
    L.append('shadow_score', 'c:12', {'candidate_id': 'c', 'origins': 12, 'brier_gain': .01,
                                      'realized_coverage': .88, 'nominal_coverage': .9,
                                      'status': 'collecting evidence', 'production_eligible': False,
                                      'coverage_note': 'n'})
    payload = D.status()
    assert payload['running'] is False
    assert payload['interrupted_runs'] == [{'run_id': 'r1', 'started_at': payload['ledger']['interrupted_runs'][0]['started_at']}]
    led = payload['ledger']
    for key in ('counts', 'sources', 'source_rejections', 'forecasts', 'abstentions', 'hypotheses',
                'agent_failures', 'recent_runs', 'recent_failures', 'evaluations', 'outcomes',
                'label_revisions', 'transitions', 'holds', 'retirements', 'interrupted_runs'):
        assert key in led, key
    assert led['sources'][0]['units'] == 'Index' and led['sources'][0]['lag_months'] == 3
    assert led['source_rejections'][0]['detail'] == 'Stale source'
    assert led['hypotheses'][0]['proposals'][0]['rejection_criterion'] == 'r'
    assert led['agent_failures'][0]['reason'] == 'RuntimeError'
    assert led['evaluations'][0]['realized_coverage'] == .88
    assert 'No completed discovery run yet' not in str(payload)


# ── the institutional adapter ────────────────────────────────────────────────────────────────────
def test_offered_actions_match_the_authority_that_actually_exists(ledger, monkeypatch):
    from api.ml import autonomous, engine
    from api.ml import deep_config
    monkeypatch.setattr(deep_config, 'fingerprint', lambda: 'fp')
    monkeypatch.setattr(autonomous, 'runtime_directory', lambda: L.ROOT / 'absent')
    monkeypatch.setattr(engine, 'registry', lambda: {
        'stages': [
            {'task': 'oil_up_3m', 'model': 'champion', 'model_name': 'Champion', 'stage': 'production',
             'gate': None, 'live_months': 1},
            {'task': 'oil_up_3m', 'model': 'network', 'model_name': 'Network', 'stage': 'shadow',
             'gate': 'eligible', 'live_months': 1},
            {'task': 'yields_up_3m', 'model': 'network', 'model_name': 'Network', 'stage': 'production',
             'gate': 'eligible', 'live_months': 2},
            {'task': 'yields_up_3m', 'model': 'champion', 'model_name': 'Champion', 'stage': 'shadow',
             'gate': None, 'live_months': 2},
        ],
        # yields_up_3m has a live promotion; oil_up_3m serves its default champion.
        'promotions': [{'task': 'yields_up_3m', 'model': 'network', 'active': True}],
    })
    by_id = {r['id']: r for r in lifecycle.status()['records']}
    default_champion = by_id['native:oil_up_3m:champion:untrained']
    assert default_champion['actions'] == []
    assert 'no promotion to retire' in default_champion['note']
    assert by_id['native:oil_up_3m:network:untrained']['actions'] == ['promote']
    promoted = by_id['native:yields_up_3m:network:untrained']
    assert promoted['actions'] == ['retire', 'rollback'] and promoted['note'] is None
    assert by_id['native:yields_up_3m:champion:untrained']['actions'] == ['promote']


def test_institutional_retire_refuses_the_serving_champion(tmp_path):
    from api.ml.institutional.registry import ModelRegistry
    registry = ModelRegistry(tmp_path / 'registry.sqlite')
    with sqlite3.connect(registry.path) as c:
        c.execute('INSERT INTO artifacts VALUES(?,?,?)', ('champ', '{}', 'champion'))
        c.execute('INSERT INTO artifacts VALUES(?,?,?)', ('rival', '{}', 'challenger'))
    with pytest.raises(ValueError):
        registry.retire('champ')
    with pytest.raises(ValueError):
        registry.retire('absent')
    assert registry.retire('rival') == 'challenger'
    with sqlite3.connect(registry.path) as c:
        assert c.execute("SELECT stage FROM artifacts WHERE id='rival'").fetchone()[0] == 'retired'
        assert c.execute("SELECT stage FROM artifacts WHERE id='champ'").fetchone()[0] == 'champion'


def test_institutional_promotion_is_held_and_named(ledger, monkeypatch):
    from api.ml import autonomous
    monkeypatch.setattr(autonomous, 'runtime_directory', lambda: L.ROOT)
    from api.ml.institutional.registry import ModelRegistry
    registry = ModelRegistry(L.ROOT / 'registry.sqlite')
    with sqlite3.connect(registry.path) as c:
        c.execute('INSERT INTO artifacts VALUES(?,?,?)', ('art', '{}', 'challenger'))
    record = lifecycle.transition('institutional:art', 'promote', 'alice', ['pm'], '')
    assert record['result']['decision'] == 'hold'
    assert record['result']['owner'] == 'api.ml.institutional.registry.ModelRegistry.decide'
    # A request the gate could not attest left the challenger pointer untouched.
    with sqlite3.connect(registry.path) as c:
        assert c.execute("SELECT stage FROM artifacts WHERE id='art'").fetchone()[0] == 'challenger'
    missing = lifecycle.transition('institutional:absent', 'retire', 'alice', ['pm'], '')
    assert missing['result'] == {'decision': 'hold', 'reason': 'Artifact not registered'}
    applied = lifecycle.transition('institutional:art', 'retire', 'alice', ['pm'], '')
    assert applied['result']['decision'] == 'applied'
    assert applied['result']['prior_stage'] == 'challenger'


def test_unknown_factor_cannot_be_retired(ledger):
    record = lifecycle.transition('factor:missing', 'retire', 'alice', ['pm'])
    assert record['result'] == {'decision': 'hold', 'reason': 'Unknown candidate identity'}
    assert not L.events('retirement')
