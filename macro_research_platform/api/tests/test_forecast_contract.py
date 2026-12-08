"""The shared forecast eligibility and pairing contract."""
from datetime import datetime, timezone

from api.ml import forecast_contract as FC

NOW = datetime(2026, 11, 13, tzinfo=timezone.utc)
TV = FC.target_version()


def f(origin, p=.5, issued=None, model='m', **kw):
    base = {'model': model, 'artifact': model + ':art', 'task': 'oil_up_3m', 'origin': origin, 'probability': p,
            'issued_at': issued or origin + '-01T07:00:00+00:00', 'info_cutoff': origin, 'target_version': TV,
            'horizon_months': 3}
    return {**base, **kw}


def run(cand, inc, outcomes=None, window=7):
    return FC.pair(cand, inc, outcomes or {r['origin']: 1 for r in cand + inc}, now=NOW, window_days=window, known_after=4)


def test_same_deadline_for_both_families_and_intramonth_issue_is_excluded():
    out = run([f('2025-01', issued='2024-12-20T00:00:00+00:00')], [f('2025-01', issued='2025-01-20T07:00:00+00:00')])
    assert out['counts']['paired'] == 0 and out['exclusions']['incumbent'] == {'issued_after_deadline': 1}
    ok = run([f('2025-01', issued='2024-12-20T00:00:00+00:00')], [f('2025-01', issued='2025-01-03T07:00:00+00:00')])
    assert ok['counts']['paired'] == 1 and ok['pairs'][0]['issue_gap_days'] == 14.29


def test_backfilled_rows_cannot_pass_on_their_month_label():
    out = run([f('2025-01')], [f('2025-01', issued='2025-06-01T00:00:00+00:00')])
    assert out['exclusions']['incumbent'] == {'issued_after_deadline': 1}


def test_missing_metadata_and_naive_times_are_excluded_with_reasons():
    out = run([f('2025-01'), f('2025-02', target_version=None), f('2025-03', artifact=None), f('2025-04', issued_at=None)],
              [f('2025-0%d' % i, issued='2025-0%d-01T07:00:00' % i) for i in range(1, 5)])
    assert out['exclusions']['candidate'] == {'missing_target_version': 1, 'missing_artifact_identity': 1, 'missing_issue_time': 1}
    assert out['exclusions']['incumbent'] == {'timestamp_without_timezone': 4}
    assert out['counts']['paired'] == 0


def test_mismatched_horizon_and_changed_target_definition_are_not_compared():
    out = run([f('2025-01', horizon_months=6), f('2025-02', target_version='0' * 64)], [f('2025-01'), f('2025-02')])
    assert out['exclusions']['candidate'] == {'horizon_mismatch': 1, 'target_version_mismatch': 1}


def test_time_zones_are_compared_as_instants():
    # 2025-01-08T01:00+08:00 is 2025-01-07T17:00Z: inside a 7-day window that ends 2025-01-08T00:00Z.
    out = run([f('2025-01')], [f('2025-01', issued='2025-01-08T01:00:00+08:00')])
    assert out['counts']['paired'] == 1
    late = run([f('2025-01')], [f('2025-01', issued='2025-01-07T20:00:00-05:00')])  # 2025-01-08T01:00Z
    assert late['exclusions']['incumbent'] == {'issued_after_deadline': 1}


def test_duplicates_keep_the_earliest_and_count_the_rest():
    out = run([f('2025-01', p=.9), f('2025-01', p=.1, issued='2025-01-02T00:00:00+00:00')], [f('2025-01')])
    assert out['pairs'][0]['candidate'] == .9 and out['exclusions']['candidate'] == {'duplicate_superseded': 1}


def test_immature_and_unobserved_outcomes_are_not_scored():
    out = FC.pair([f('2026-09'), f('2025-01')], [f('2026-09'), f('2025-01')], {}, now=NOW, window_days=7, known_after=4)
    assert out['exclusions']['pair'] == {'outcome_not_matured': 1, 'no_outcome': 1}


def test_information_after_the_target_month_is_excluded():
    out = run([f('2025-01', info_cutoff='2025-02')], [f('2025-01')])
    assert out['exclusions']['candidate'] == {'information_after_origin': 1}
