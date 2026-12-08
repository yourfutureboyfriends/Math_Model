"""Round 3: restricted-outcome boundary, frozen campaigns, transactional budgets, alpha allocation, evidence-aware
retraining. Every test runs against an isolated research root (tmp_path); nothing touches the live ledger."""
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from api.ml import research_ledger as L

T = SimpleNamespace(name='t', title='T', question='q?', features=['x'], known_after=1, target=lambda: {})


@pytest.fixture
def world(tmp_path, monkeypatch):
    from api.ml import factor_serving, forecast_contract as FC, tasks
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    monkeypatch.setitem(tasks.TASKS, 't', T)
    monkeypatch.setitem(FC.HORIZON, 't', 1)
    factor_serving._cache.update(at=0.0, pointers={})
    yield tmp_path
    factor_serving._cache.update(at=0.0, pointers={})


def at(y, m, d=3):
    return datetime(y, m, d, tzinfo=timezone.utc)


def candidate(cid='c', enrolled='2025-12'):
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.},
              {'mean': [0., 0.], 'scale': [1., 1.], 'coef': [0., 1.], 'intercept': 0.}]
    L.append('candidate', cid, {'specification': {'features': ['x'], 'task': 't', 'factor': 'f', 'known_after': 1, 'sources': ['x']},
                                'models': models, 'model_digest': L.digest(models), 'enrolled_month': enrolled, 'stage': 'shadow'})


def forecast(cid, origin, p=.9):
    from api.ml.forecast_contract import target_version, _shift
    L.append('forecast', f'{cid}:{origin}', {'candidate_id': cid, 'task': 't', 'origin': origin, 'issued_at': _shift(origin, -1) + '-20T00:00:00+00:00',
             'as_of': _shift(origin, -2), 'known_after': 1, 'baseline': .5, 'challenger': p, 'label_set': [0, 1],
             'target_schema': target_version(), 'model_digest': next(c for c in L.events('candidate', 99) if c['identity'] == cid)['model_digest']})


# ── 1. restricted outcomes cannot escape ───────────────────────────────────────
def test_restricted_outcomes_are_vaulted_and_absent_from_every_general_path(world, monkeypatch):
    from api.ml import campaigns, factor_shadow, research_inputs
    from api.routers import ml_platform
    labels = {'2026-01': 1, '2026-02': 1, '2026-03': 0}
    monkeypatch.setattr(research_inputs, '_labels', lambda task: dict(labels))
    candidate()
    forecast('c', '2026-01'); forecast('c', '2026-02'); forecast('c', '2026-03')
    c = campaigns.open_campaign('boundary', ['t'], 'alice', final_months=6, now=at(2026, 1))  # final cohort 2026-02 … 2026-07
    assert c['final_start'] == '2026-02'
    factor_shadow.cycle({}, {}, {'t': T}, at(2026, 6))
    public = {r['origin'] for r in L.events('outcome', 99)}
    assert public == {'2026-01'}  # only the unrestricted month reaches the ledger
    assert campaigns.vault_counts() == {'t': 2}
    assert set(research_inputs.targets(T)) == {'2026-01'} and set(research_inputs.targets(T, 'scoring')) == {'2026-01'}
    assert all(s['origins'] == 1 for s in L.events('shadow_score', 99))  # scores derive only from the public month
    rows = {r['origin']: r for r in ml_platform._maturity()['forecasts']}
    assert rows['2026-02']['state'] == 'collected (restricted)' and rows['2026-02']['outcome'] is None
    assert campaigns.mask_months('t', ['2026-01', '2026-02'], [1, 1]) == ([1, None], 1)
    assert ml_platform._efficiency()['separation']['prospective'].startswith('1 public')
    # Closing releases the cohort to the ledger, labelled, with the original observation time.
    campaigns.close(c['campaign_id'], 'alice', 'abandoned')
    released = {r['origin']: r for r in L.events('outcome', 99)}
    assert set(released) == {'2026-01', '2026-02', '2026-03'} and released['2026-02']['released_from_vault'].endswith('closed')


def test_overlapping_campaigns_keep_a_month_restricted_until_both_release(world, monkeypatch):
    from api.ml import campaigns, factor_shadow, research_inputs
    monkeypatch.setattr(research_inputs, '_labels', lambda task: {'2026-03': 1})
    candidate(); forecast('c', '2026-03')
    a = campaigns.open_campaign('a', ['t'], 'alice', final_months=6, now=at(2026, 1))
    b = campaigns.open_campaign('b', ['t'], 'bob', final_months=12, now=at(2026, 2))
    factor_shadow.cycle({}, {}, {'t': T}, at(2026, 6))
    campaigns.invalidate(a['campaign_id'], 'alice', 'test exposure')
    assert not L.events('outcome', 9)  # still restricted by b
    assert campaigns.get(a['campaign_id'])['state'] == 'invalidated' and not campaigns.get(a['campaign_id'])['untouched']
    campaigns.close(b['campaign_id'], 'bob', 'done')
    assert len(L.events('outcome', 9)) == 1


# ── 2./3. frozen definitions, sealing, atomic budgets ──────────────────────────
def test_frozen_policy_is_used_and_implementation_changes_hold(world, monkeypatch):
    from api.ml import campaigns, forecast_contract as FC
    candidate()
    c = campaigns.open_campaign('frozen', ['t'], 'alice', final_months=6, now=at(2026, 1))
    original = FC.policy()['statistics']['minimum_paired_origins']
    monkeypatch.setattr(FC, 'policy', lambda: {**campaigns.json.loads('{}'), 'version': 'changed', 'digest': 'x', 'statistics': {}})
    assert campaigns.get(c['campaign_id'])['policy_version'] == 'factor-promotion-v2'
    with campaigns.connect() as db:
        frozen = campaigns.json.loads(db.execute('SELECT frozen FROM campaigns').fetchone()[0])
    assert frozen['policy']['statistics']['minimum_paired_origins'] == original
    campaigns.register_candidate(c['campaign_id'], 'c', 'alice', now=at(2026, 1))
    campaigns.seal(c['campaign_id'], 'alice')
    monkeypatch.setattr(campaigns, 'implementation_digest', lambda: {'changed': True})
    with pytest.raises(campaigns.Hold, match='implementation changed'):
        campaigns.reserve_evaluation(c['campaign_id'], 'k1', 'alice', now=at(2027, 1))


def test_membership_is_sealed_and_artifacts_are_bound(world):
    from api.ml import campaigns
    candidate('c'); candidate('d')
    c = campaigns.open_campaign('seal', ['t'], 'alice', final_months=6, now=at(2026, 1))
    campaigns.register_candidate(c['campaign_id'], 'c', 'alice', now=at(2026, 1))
    with pytest.raises(campaigns.Stale):
        campaigns.seal(c['campaign_id'], 'alice', expected_version=0)
    campaigns.seal(c['campaign_id'], 'alice')
    with pytest.raises(campaigns.Hold, match='sealed'):
        campaigns.register_candidate(c['campaign_id'], 'd', 'alice', now=at(2026, 1))
    late = campaigns.open_campaign('late', ['t'], 'alice', final_months=6, now=at(2026, 3))
    with pytest.raises(campaigns.Hold, match='final cohort has started'):
        campaigns.register_candidate(late['campaign_id'], 'c', 'alice', now=at(2026, 4))


def test_concurrent_registration_cannot_exceed_the_candidate_budget(world):
    from api.ml import campaigns
    for i in range(6):
        candidate(f'c{i}')
    c = campaigns.open_campaign('race', ['t'], 'alice', max_candidates=2, final_months=6, now=at(2026, 1))
    outcomes = []

    def reg(i):
        try:
            campaigns.register_candidate(c['campaign_id'], f'c{i}', 'alice', now=at(2026, 1)); outcomes.append('ok')
        except campaigns.Hold:
            outcomes.append('held')
    ts = [threading.Thread(target=reg, args=(i,)) for i in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert outcomes.count('ok') == 2 and len(campaigns.get(c['campaign_id'])['members']) == 2


def _sealed(n_forecasts=6):
    from api.ml import campaigns
    candidate()
    for m in range(2, 2 + n_forecasts):
        forecast('c', f'2026-{m:02d}')
    c = campaigns.open_campaign('eval', ['t'], 'alice', final_months=6, now=at(2026, 1))
    campaigns.register_candidate(c['campaign_id'], 'c', 'alice', now=at(2026, 1))
    campaigns.seal(c['campaign_id'], 'alice')
    return c['campaign_id']


def test_concurrent_reservations_cannot_overspend_and_retries_are_idempotent(world):
    from api.ml import campaigns
    cid = _sealed()
    results = []

    def go(k):
        try:
            results.append(campaigns.reserve_evaluation(cid, f'key{k}', 'alice', now=at(2027, 3))['operation']['op_key'])
        except campaigns.Hold:
            results.append('held')
    ts = [threading.Thread(target=go, args=(k,)) for k in range(5)]
    [t.start() for t in ts]; [t.join() for t in ts]
    winners = [r for r in results if r != 'held']
    assert len(winners) == 1
    again = campaigns.reserve_evaluation(cid, winners[0], 'alice', now=at(2027, 3))
    assert again['created'] is False and again['operation']['op_key'] == winners[0]


def test_failure_before_read_refunds_after_read_does_not_and_stale_workers_cannot_publish(world):
    from api.ml import campaigns
    cid = _sealed()
    campaigns.reserve_evaluation(cid, 'k1', 'alice', now=at(2027, 3))
    campaigns._transition('k1', 'w1', ('reserved',), 'running', owner='w1', claim=True)
    assert campaigns.fail_evaluation('k1', 'w1', 'crash before read') is True  # nothing seen: refunded
    assert campaigns.get(cid)['state'] == 'sealed' and campaigns.get(cid)['remaining']['evaluations'] == 1
    campaigns.reserve_evaluation(cid, 'k2', 'alice', now=at(2027, 3))
    campaigns._transition('k2', 'w2', ('reserved',), 'running', owner='w2', claim=True)
    campaigns._transition('k2', 'w2', ('running',), 'read', read_at='now')
    assert campaigns.fail_evaluation('k2', 'w2', 'crash after read') is False  # budget stays spent
    assert campaigns.get(cid)['remaining']['evaluations'] == 0
    with pytest.raises(campaigns.Hold):
        campaigns.reserve_evaluation(cid, 'k3', 'alice', now=at(2027, 3))
    # A new attempt takes ownership; the old worker can no longer publish.
    campaigns._transition('k2', 'w3', ('read',), 'read', owner='w3', claim=True)
    with pytest.raises(campaigns.Stale):
        campaigns.publish('k2', 'w2', {'results': []})


def test_full_evaluation_reads_the_vault_publishes_once_and_releases(world, monkeypatch):
    from api.ml import campaigns, factor_shadow, lifecycle, research_inputs
    labels = {f'2026-{m:02d}': m % 2 for m in range(2, 8)}
    monkeypatch.setattr(research_inputs, '_labels', lambda task: dict(labels))
    monkeypatch.setattr(lifecycle, 'incumbent_log', lambda task, model: [])
    cid = _sealed()
    factor_shadow.cycle({}, {}, {'t': T}, at(2026, 12))
    assert not L.events('outcome', 9) and campaigns.vault_counts() == {'t': 6}
    campaigns.reserve_evaluation(cid, 'final1', 'alice', now=at(2027, 3))
    out = campaigns.run_evaluation('final1', 'job:1', now=at(2027, 3))
    assert out['results'][0]['test']['status'] == 'insufficient'  # no incumbent forecasts: held, not passed
    view = campaigns.get(cid)
    assert view['state'] == 'disclosed' and len(view['disclosures']) == 1 and view['results']
    assert len(L.events('outcome', 99)) == 6  # released after disclosure
    with pytest.raises(campaigns.Hold):
        campaigns.reserve_evaluation(cid, 'final2', 'alice', now=at(2027, 3))


def test_legacy_campaigns_are_preserved_and_refused(world):
    from api.ml import campaigns
    L.append('campaign_opened', 'old1', {'name': 'old', 'tasks': ['t'], 'final_start': '2026-02', 'opened_by': 'x', 'policy_version': 'v1'})
    view = campaigns.get('old1')
    assert view['state'] == 'legacy' and view['legacy'] and 'not recorded' in view['exposure']
    with pytest.raises(campaigns.Hold, match='Legacy'):
        campaigns.reserve_evaluation('old1', 'k', 'x')


# ── 4. alpha allocation ────────────────────────────────────────────────────────
def test_sequential_allocation_never_exceeds_the_family_budget(world):
    from api.ml import campaigns
    total = 0
    for k in range(1, 41):
        for j in range(1, 6):
            total += campaigns.claim_alpha('fam', f'cand{k}', f'e{k}:{j}', .05, lambda a: {'status': 'failed'})['alpha']
    assert total < .05 and campaigns.family_budget('fam')['claimed'] == pytest.approx(total)


def test_identical_evidence_reuses_and_concurrent_claims_take_distinct_attempts(world):
    from api.ml import campaigns
    first = campaigns.claim_alpha('fam', 'c', 'e1', .05, lambda a: {'status': 'failed', 'alpha_seen': a})
    again = campaigns.claim_alpha('fam', 'c', 'e1', .05, lambda a: {'status': 'should not run'})
    assert again['reused'] and again['attempt'] == first['attempt'] == 1
    got = []
    ts = [threading.Thread(target=lambda i=i: got.append(campaigns.claim_alpha('fam', 'c', f'x{i}', .05, lambda a: {'status': 'failed'})['attempt'])) for i in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(got) == list(range(2, 8))


def test_statistical_identity_ignores_operational_checks():
    from api.ml.promotion_gate import statistical_digest
    pairs = [{'origin': '2026-01', 'y': 1, 'candidate': .9, 'incumbent': .5}]
    a = statistical_digest('c', 'm', 'inc', pairs, {'x': 1})
    assert a == statistical_digest('c', 'm', 'inc', [dict(p) for p in pairs], {'x': 1})
    assert a != statistical_digest('c', 'm', 'inc', [{**pairs[0], 'y': 0}], {'x': 1})


def test_policy_version_change_does_not_reset_the_family(world):
    from api.ml import campaigns
    from api.ml.forecast_contract import policy
    from api.ml.promotion_gate import statistical_test
    p = policy()
    pairs = [{'origin': f'2020-{(i % 12) + 1:02d}', 'y': i % 2, 'candidate': .9 if i % 2 else .1, 'incumbent': .5} for i in range(30)]
    a = statistical_test(pairs, horizon=1, candidate_id='c', task='t', policy=p, record=True)
    b = statistical_test(pairs[:-1], horizon=1, candidate_id='c', task='t', policy={**p, 'version': 'v-next', 'digest': 'other'}, record=True)
    assert a['family'] == b['family'] and (a['attempt'], b['attempt']) == (1, 2) and b['alpha'] < a['alpha']
    preview = statistical_test(pairs, horizon=1, candidate_id='c2', task='t', policy=p, record=False)
    assert preview['mode'] == 'exploratory preview' and campaigns.family_budget(a['family'])['claims'] == 2


# ── 5. evidence-aware retraining ───────────────────────────────────────────────
def _monitor(world, monkeypatch, quality=True):
    from api.ml import jobs, retraining
    monkeypatch.setattr(jobs, 'submit', lambda *a, **k: {'created': True, 'job': {'id': 'job'}})
    models = [{'mean': [0.], 'scale': [1.], 'coef': [0.], 'intercept': 0.},
              {'mean': [0., 0.], 'scale': [1., 1.], 'coef': [0., 1.], 'intercept': 0.}]
    L.append('candidate', 'm1', {'specification': {'features': ['x'], 'task': 't', 'factor': 'f', 'known_after': 1, 'sources': ['src'],
                                                   'screening_id': 's'}, 'models': models, 'model_digest': L.digest(models),
                                 'trained_through': '2026-10', 'enrolled_month': '2026-10'})
    L.append('data_contract', 'r', {'series': {'x': {'quality': {'passed': True}}, 'src': {'quality': {'passed': quality, 'failures': [] if quality else ['stale']}}},
                                    'recorded_at': '2026-11-13T00:00:00+00:00'})
    return retraining


def months_to(end, n=24):
    y, m = int(end[:4]), int(end[5:])
    out = []
    for _ in range(n):
        out.append(f'{y:04d}-{m:02d}'); m -= 1
        if m == 0:
            y, m = y - 1, 12
    return sorted(out)


def test_repeated_unchanged_checks_do_not_advance_streaks(world, monkeypatch):
    R = _monitor(world, monkeypatch)
    base = {'x': {m: 0. for m in months_to('2026-10')}}
    recipes = {'f': {'values': {m: 3. for m in months_to('2026-10')}}}  # the factor drifts, the base input does not
    streaks = [R.check(base, {'t': {}}, at(2026, 11, d), recipes=recipes)['results'][0]['drift_streak'] for d in (3, 4, 5, 6)]
    assert streaks == [1, 1, 1, 1]
    res = R.check(base, {'t': {}}, at(2026, 11, 7), recipes={'f': {'values': {**recipes['f']['values'], '2026-10': 3.5}}})['results'][0]
    assert res['input_relation'] == 'revision' and res['drift_streak'] == 1  # a revision is not a new period
    for end, day in (('2026-11', 8), ('2026-12', 9)):
        ms = months_to(end)
        r = R.check({'x': {m: 0. for m in ms}}, {'t': {}}, at(2026, 12, day), recipes={'f': {'values': {m: 3. for m in ms}}})['results'][0]
    assert r['drift_streak'] == 0 and r['decision'] == 'retrain'  # third distinct window → retrain, streak reset
    assert 'f' in r['drift_z'] and r['drift_z']['f'] == pytest.approx(3.0)


def test_factor_source_failures_are_incidents_and_suspend_streaks(world, monkeypatch):
    R = _monitor(world, monkeypatch, quality=False)
    base = {'x': {m: 0. for m in months_to('2026-10')}}
    r = R.check(base, {'t': {}}, at(2026, 11), recipes={'f': {'values': {m: 3. for m in months_to('2026-10')}}})['results'][0]
    assert r['decision'] == 'investigate' and r['drift_streak'] == 0 and any('src' in i for i in r['incidents'])


def test_retrain_job_rechecks_trigger_and_pause_at_execution(world, monkeypatch):
    R = _monitor(world, monkeypatch)
    out = R.retrain('m1', now=at(2026, 11))
    assert out['created'] is False and 'Trigger no longer valid' in out['reason']
    R.set_paused(True, 'risk', 'incident')
    assert 'paused' in R.retrain('m1', now=at(2026, 11))['reason']


# ── acceptance-round regressions ───────────────────────────────────────────────
def test_a_cancelled_evaluation_job_releases_its_reservation_for_the_next_request(world):
    from api.ml import campaigns, jobs
    cid = _sealed()
    first = campaigns.reserve_evaluation(cid, 'k1', 'alice', now=at(2027, 3))
    jobs.cancel(first['operation']['job_id'], 'alice')  # cancelled while queued: never read the cohort
    second = campaigns.reserve_evaluation(cid, 'k2', 'alice', now=at(2027, 3))
    assert second['created'] and campaigns.get(cid)['operations'][0]['state'] == 'released'


def test_resume_is_refused_while_the_evaluation_job_is_still_live(world):
    from api.ml import campaigns
    cid = _sealed()
    campaigns.reserve_evaluation(cid, 'k1', 'alice', now=at(2027, 3))  # job queued, not yet run
    campaigns._transition('k1', 'w1', ('reserved',), 'running', owner='w1', claim=True)
    campaigns._transition('k1', 'w1', ('running',), 'read', read_at='now')
    with pytest.raises(campaigns.Hold, match='still queued or running'):
        campaigns.resume_evaluation('k1', 'alice')


def test_retry_accounting_does_not_mix_generations(world, monkeypatch):
    from api.ml import jobs, retraining
    for key in ('retrain:c:10:try1', 'retrain:c:11:try1', 'retrain:c:1:try1'):
        j = jobs.submit('factor_retrain', 'x', {'candidate_id': 'cccccccc'}, idempotency_key=key)['job']
        jobs.cancel(j['id'], 'x')
    assert retraining._attempt('c', 1) == (1, False)


def test_restricted_outcomes_do_not_escape_through_reports_summaries_or_forecast_exports(world, monkeypatch):
    from api.ml import campaigns, candidate_report, factor_shadow, research_inputs
    from api.routers import ml_platform
    monkeypatch.setattr(research_inputs, '_labels', lambda task: {'2026-01': 1, '2026-02': 0, '2026-03': 1})
    candidate()
    for m in ('2026-01', '2026-02', '2026-03'):
        forecast('c', m)
    campaigns.open_campaign('reports', ['t'], 'alice', final_months=6, now=at(2026, 1))
    factor_shadow.cycle({}, {}, {'t': T}, at(2026, 6))
    report = candidate_report.report('c', now=at(2026, 6))
    assert report['prospective']['matured_outcomes'] == 1
    assert {o['origin'] for o in L.summary()['outcomes']} == {'2026-01'}
    exported = {r['origin']: r for r in ml_platform._forecasts()['forecasts']}
    assert exported['2026-02']['outcome'] is None and exported['2026-03']['outcome'] is None and exported['2026-01']['outcome'] == 1
    assert all(r.get('origin') != '2026-02' for r in L.events('label_revision', 99))
