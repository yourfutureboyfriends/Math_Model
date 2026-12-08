"""The single authoritative promotion gate for discovered-factor candidates.

The registry view, the candidate report, the API and the serving transition all call `evaluate`, so they cannot
disagree. The gate fails closed: every requirement must be positively evidenced, and anything missing, stale,
incompatible or unverifiable is a hold with a named reason.

Statistical policy (`config/ml_promotion_policy.json`, versioned and digest-pinned):
* paired prospective target months under the shared forecast contract (`forecast_contract.pair`);
* a predeclared minimum relative Brier improvement;
* a moving-block bootstrap of the paired loss difference with block length at least the outcome horizon, so
  overlapping outcome windows are not treated as independent (reuses the institutional block sampler);
* a sequential, summable allocation of the family error budget across candidates (persisted arrival order) and
  their attempts — the total never exceeds the declared family alpha (campaigns.claim_alpha);
* insufficient samples or bootstrap resolution are holds that consume no allocation;
* previews (registry, reports) never claim allocation; only a transition-time confirmatory test does.

The statistical evidence identity covers forecasts, outcomes, compared artifacts and the statistical rules only; an
identical repeated confirmatory request reuses its recorded result.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from api.ml import research_ledger as L

REQUIREMENT_LABELS = {
    'candidate': 'Candidate exists and is not retired',
    'bundle': 'Frozen model bundle verifies (weights, preprocessing, target and recipe code)',
    'screening': 'Screening evidence bound to the candidate',
    'input_contracts': 'Valid, compatible, current data contract for every required input',
    'artifact_integrity': 'Artifact integrity verified recently, including the candidate input snapshot',
    'calibration': 'Calibration evidence current',
    'coverage': 'Prospective coverage adequate',
    'incumbent_cohort': 'Compatible paired cohort with the serving incumbent',
    'statistical_policy': 'Versioned promotion policy test passed',
}


def _req(key, status, reason, evidence=None):
    return {'key': key, 'label': REQUIREMENT_LABELS[key], 'status': status, 'reason': reason, 'evidence': evidence or {}}


def _now(now):
    return now or datetime.now(timezone.utc)


def _parse(text):
    try:
        t = datetime.fromisoformat(str(text))
        return t if t.tzinfo else None
    except (TypeError, ValueError):
        return None


def required_inputs(spec):
    """Every series the candidate reads: the task's inputs plus the factor's underlying sources."""
    return sorted(set(spec.get('features') or []) | set(spec.get('sources') or []))


def _screening(spec):
    sid = spec.get('screening_id')
    if not sid:
        return None
    return next((r for r in L.events('evaluation', 100000) if r.get('candidate_id') == sid), None)


def _contracts_requirement(spec, screening, now, freshness_days):
    needed = required_inputs(spec)
    if not needed:
        return _req('input_contracts', 'missing', 'Candidate declares no inputs; its lineage cannot be resolved')
    runs = L.events('data_contract', 1000)
    bound = next((r for r in runs if screening and r['identity'] == screening.get('run_id')), None)
    versions = {}
    for r in L.events('dataset_version', 100000):
        versions.setdefault((r['key'], r['version']), r)
    latest_desc = {}
    for r in L.events('dataset_version', 100000):
        latest_desc.setdefault(r['key'], r)
    problems, detail = [], {}
    for key in needed:
        current = next((r for r in runs if isinstance((r.get('series') or {}).get(key), dict)), None)
        if current is None:
            problems.append(f'{key}: no data contract records it'); detail[key] = 'missing'; continue
        judged = _parse(current.get('recorded_at'))
        if judged is None or now - judged > timedelta(days=freshness_days):
            problems.append(f'{key}: quality last judged {current.get("recorded_at")}, older than {freshness_days} days'); detail[key] = 'stale'; continue
        q = current['series'][key]['quality']
        if not q.get('passed'):
            problems.append(f"{key}: current quality failing ({'; '.join(q.get('failures', []))})"); detail[key] = 'failing'; continue
        if bound is None:
            problems.append(f'{key}: the screening run recorded no data contract, so the version it used is unknown'); detail[key] = 'unbound'; continue
        used = (bound.get('series') or {}).get(key)
        used_version = used.get('version') if isinstance(used, dict) else used
        if not used_version:
            problems.append(f'{key}: absent from the screening run contract'); detail[key] = 'unbound'; continue
        then, cur = versions.get((key, used_version)), latest_desc.get(key)
        fields = ('provider', 'series_id', 'transform', 'lag_months', 'availability', 'units', 'frequency')
        if then is None or cur is None:
            problems.append(f'{key}: dataset descriptor not recorded'); detail[key] = 'missing'; continue
        changed = [f for f in fields if then.get(f) != cur.get(f)]
        if changed:
            problems.append(f'{key}: definition changed since screening ({", ".join(changed)})'); detail[key] = 'incompatible'; continue
        detail[key] = 'passed'
    if problems:
        worst = 'missing' if any(v in ('missing', 'unbound') for v in detail.values()) else 'stale' if 'stale' in detail.values() else 'failed'
        return _req('input_contracts', worst, '; '.join(problems[:6]) + (f' (+{len(problems) - 6} more)' if len(problems) > 6 else ''),
                    {'inputs': detail, 'screening_run': (screening or {}).get('run_id')})
    return _req('input_contracts', 'passed', f'{len(needed)} inputs contracted, current and compatible with the screening run',
                {'inputs': detail, 'screening_run': screening.get('run_id')})


def _integrity_requirement(record, now, freshness_days):
    from api.ml import artifacts
    checks = L.events('integrity_check', 1)
    if not checks:
        return _req('artifact_integrity', 'missing', 'No artifact integrity check has run')
    last = checks[0]
    at = _parse(last.get('checked_at'))
    if at is None or now - at > timedelta(days=freshness_days):
        return _req('artifact_integrity', 'stale', f"Last integrity check {last.get('checked_at')} is older than {freshness_days} days")
    if not last.get('ok'):
        return _req('artifact_integrity', 'failed', f"Integrity check found {len(last.get('corrupt', []))} corrupt and {last.get('missing_count', 0)} missing snapshots")
    snap = record.get('input_snapshot')
    if not snap:
        return _req('artifact_integrity', 'missing', 'Candidate records no input snapshot')
    try:
        artifacts.load_verified(snap)
    except (LookupError, ValueError) as exc:
        return _req('artifact_integrity', 'failed', str(exc))
    return _req('artifact_integrity', 'passed', 'Recent integrity check passed and the candidate input snapshot verifies',
                {'checked_at': last.get('checked_at'), 'snapshot': snap})


def core_test(pairs, *, horizon, stats, alpha):
    """Pure statistical test of paired forecasts at a given allocated alpha (None = not allocated)."""
    base = {'n': len(pairs), 'alpha': alpha}
    if not pairs:
        return {**base, 'status': 'insufficient', 'reason': 'No paired prospective target months'}
    y = np.array([p['y'] for p in pairs], float)
    pc = np.array([p['candidate'] for p in pairs], float)
    pi = np.array([p['incumbent'] for p in pairs], float)
    classes = {int(c): int((y == c).sum()) for c in (0, 1)}
    if len(pairs) < stats['minimum_paired_origins'] or min(classes.values()) < stats['minimum_class_count']:
        return {**base, 'status': 'insufficient', 'classes': classes,
                'reason': f"{len(pairs)} paired months ({classes[1]} positive, {classes[0]} negative); policy needs "
                          f"{stats['minimum_paired_origins']} with at least {stats['minimum_class_count']} of each class."}
    d = (pi - y) ** 2 - (pc - y) ** 2
    inc_loss = float(np.mean((pi - y) ** 2))
    relative = float(d.mean() / max(inc_loss, 1e-12))
    block = max(int(stats['minimum_block_months']), int(horizon or 1))
    out = {**base, 'classes': classes, 'mean_loss_difference': float(d.mean()), 'relative_brier_gain': relative,
           'incumbent_brier': inc_loss, 'candidate_brier': float(np.mean((pc - y) ** 2)), 'block_months': block,
           'interval_note': 'Moving-block bootstrap bound at the allocated alpha; approximate under dependence and non-stationarity. '
                            'Budget accounting does not make an otherwise invalid test valid.'}
    if alpha is None:
        return {**out, 'status': 'insufficient', 'reason': 'No statistical allocation for this test'}
    if stats['bootstrap_draws'] * alpha < 1:
        return {**out, 'status': 'insufficient', 'reason': f"Bootstrap resolution ({stats['bootstrap_draws']} draws) is too coarse for alpha {alpha:.2e}"}
    from api.ml.institutional.registry import _block_indices
    rng = np.random.default_rng(stats['seed'])
    means = np.array([d[_block_indices(len(d), block, rng)].mean() for _ in range(stats['bootstrap_draws'])])
    lower, upper = float(np.quantile(means, alpha)), float(np.quantile(means, 1 - alpha))
    out['interval'] = [lower, upper]
    if relative < stats['minimum_relative_brier_gain']:
        return {**out, 'status': 'failed', 'reason': f"Relative Brier gain {relative:.3%} below the predeclared minimum {stats['minimum_relative_brier_gain']:.1%}"}
    if lower <= 0:
        return {**out, 'status': 'failed', 'reason': f'Paired loss-difference lower bound {lower:.5f} is not above zero at alpha {alpha:.2e}'}
    return {**out, 'status': 'passed', 'reason': 'Improvement exceeds the predeclared minimum and its dependence-aware lower bound is positive'}


def statistical_digest(candidate_id, model_digest, incumbent, pairs, stats):
    """Identity of the statistical experiment: forecasts, outcomes, compared artifacts and statistical rules only.
    Operational checks (integrity runs, wording, freshness) do not change it."""
    return L.digest({'candidate': candidate_id, 'model': model_digest, 'incumbent': incumbent, 'stats': stats,
                     'pairs': [[p.get('origin'), p['y'], round(p['candidate'], 12), round(p['incumbent'], 12),
                                p.get('candidate_artifact'), p.get('incumbent_artifact')] for p in pairs]})


def statistical_test(pairs, *, horizon, candidate_id, task, policy, record=False, evidence_digest=None, model_digest=None, incumbent=None):
    """Preview (record=False) or confirmatory (record=True) test under the sequential family allocation.

    Family: (hypothesis family from the policy, task). It does not change with the policy version, so publishing a
    new version cannot reset the budget. Candidate k (persisted arrival order), attempt j gets
    α·(6/π²)²/(k²·j²); the sum over every candidate and attempt is at most α.
    """
    from api.ml import campaigns
    stats = policy['statistics']
    family = f"promotion:{policy.get('hypothesis_family', 'factor-promotion')}:{task}"
    sdigest = statistical_digest(candidate_id, model_digest, incumbent, pairs, stats)
    pre = core_test(pairs, horizon=horizon, stats=stats, alpha=1.0)
    base = {'policy_version': policy['version'], 'policy_digest': policy['digest'], 'family': family, 'statistical_digest': sdigest}
    if pre['status'] == 'insufficient':
        return {**pre, **base, 'alpha': None, 'mode': 'not tested', 'reason': pre['reason'] + ' No allocation used.'}
    if not record:
        nxt = campaigns.preview_alpha(family, candidate_id, stats['family_alpha'])
        out = core_test(pairs, horizon=horizon, stats=stats, alpha=nxt['alpha'])
        return {**out, **base, **nxt, 'mode': 'exploratory preview',
                'reason': out['reason'] + ' (preview: no allocation claimed; not a confirmatory decision)'}
    out = campaigns.claim_alpha(family, candidate_id, sdigest, stats['family_alpha'],
                                lambda a: core_test(pairs, horizon=horizon, stats=stats, alpha=a))
    out = {**out, **base, 'mode': 'confirmatory'}
    if not out.get('reused'):
        L.append('promotion_test', f"{family}:{candidate_id}:{out['attempt']}", {**out, 'candidate_id': candidate_id, 'task': task})
    return out


def evaluate(candidate_id, *, now=None, record=False, policy=None):
    """Every promotion requirement for one candidate, with the decision and an evidence digest."""
    from api.ml import factor_serving, forecast_contract as FC, lifecycle
    now = _now(now)
    policy = policy or FC.policy()
    reqs = []
    rec = next((c for c in L.events('candidate', 100000) if c['identity'] == candidate_id), None)
    if rec is None:
        reqs.append(_req('candidate', 'missing', 'Unknown candidate identity'))
        return _finish(candidate_id, None, reqs, None, None, policy, now, record)
    spec = rec['specification']
    if candidate_id in lifecycle.retired():
        reqs.append(_req('candidate', 'failed', 'Candidate is retired'))
    else:
        reqs.append(_req('candidate', 'passed', 'Active frozen candidate', {'enrolled_month': rec.get('enrolled_month')}))
    try:
        factor_serving.bundle(candidate_id)
        reqs.append(_req('bundle', 'passed', 'Weights, preprocessing, target schema and recipe code match the frozen bundle',
                         {'model_digest': rec.get('model_digest')}))
    except (LookupError, ValueError, KeyError) as exc:
        reqs.append(_req('bundle', 'failed', f'{type(exc).__name__}: {exc}'))
    screening = _screening(spec)
    if screening is None:
        reqs.append(_req('screening', 'missing', 'No screening evaluation bound to this candidate'))
    else:
        reqs.append(_req('screening', 'passed' if screening.get('status') == 'needs prospective validation' else 'failed',
                         f"Screening status: {screening.get('status')}", {'run_id': screening.get('run_id'), 'adjusted_p': screening.get('adjusted_p')}))
    reqs.append(_contracts_requirement(spec, screening, now, policy['evidence']['contract_freshness_days']))
    reqs.append(_integrity_requirement(rec, now, policy['evidence']['integrity_check_freshness_days']))
    cal = lifecycle.calibration_state(rec.get('uncertainty'), now)
    reqs.append(_req('calibration', 'passed' if cal.get('calibration') == policy['calibration']['required_state'] else
                     ('missing' if cal.get('calibration') == 'insufficient' else 'stale' if cal.get('calibration') == 'stale' else 'failed'),
                     cal.get('calibration_detail', ''), {'state': cal.get('calibration'), 'calibrated_through': cal.get('calibrated_through')}))
    cov = lifecycle.coverage(candidate_id)
    if not cov.get('available') or cov.get('origins', 0) < policy['calibration']['minimum_coverage_origins']:
        reqs.append(_req('coverage', 'missing', f"{cov.get('origins', 0)} matured origins; {policy['calibration']['minimum_coverage_origins']} needed to judge coverage"))
    elif abs(cov.get('coverage_gap', 1)) > policy['calibration']['coverage_tolerance']:
        reqs.append(_req('coverage', 'failed', f"Realized coverage {cov['realized_coverage']:.3f} vs nominal {cov['nominal_coverage']:.3f}", cov))
    else:
        reqs.append(_req('coverage', 'passed', 'Realized coverage within tolerance', cov))
    serving = lifecycle.incumbent(spec['task'])
    comparison = lifecycle.cohort(rec, serving, lifecycle.incumbent_log(spec['task'], serving['model']), now=now)
    if not comparison.get('available'):
        reqs.append(_req('incumbent_cohort', 'missing', comparison.get('reason', 'No paired cohort'),
                         {'counts': comparison.get('counts'), 'exclusions': comparison.get('exclusions'), 'incumbent': serving.get('identity')}))
    else:
        reqs.append(_req('incumbent_cohort', 'passed', f"{comparison['origins']} paired target months under {comparison['contract']}",
                         {'counts': comparison['counts'], 'exclusions': comparison['exclusions'], 'incumbent': serving.get('identity')}))
    return _finish(candidate_id, rec, reqs, serving, comparison, policy, now, record)


def _finish(candidate_id, rec, reqs, serving, comparison, policy, now, record):
    pairs = (comparison or {}).get('pairs') or []
    evidence = {'candidate': candidate_id, 'model_digest': (rec or {}).get('model_digest'),
                'incumbent': (serving or {}).get('identity'), 'serving_version': (serving or {}).get('version'),
                'policy': policy['digest'], 'requirements': [(r['key'], r['status'], r['reason']) for r in reqs],
                'pairs': L.digest(pairs)}
    digest = L.digest(evidence)
    from api.ml import forecast_contract as FC
    test = statistical_test(pairs, horizon=FC.HORIZON.get((rec or {}).get('specification', {}).get('task')),
                            candidate_id=candidate_id, task=(rec or {}).get('specification', {}).get('task'),
                            policy=policy, record=record and all(r['status'] == 'passed' for r in reqs),
                            model_digest=(rec or {}).get('model_digest'), incumbent=(serving or {}).get('identity'))
    reqs.append(_req('statistical_policy', 'passed' if test['status'] == 'passed' else 'missing' if test['status'] == 'insufficient' else 'failed',
                     test['reason'], {k: test.get(k) for k in ('n', 'classes', 'relative_brier_gain', 'interval', 'alpha', 'attempt', 'rank',
                                                                 'block_months', 'family', 'mode', 'policy_version', 'statistical_digest')}))
    eligible = all(r['status'] == 'passed' for r in reqs)
    holds = [f"{r['label']}: {r['reason']}" for r in reqs if r['status'] != 'passed']
    out = {'candidate_id': candidate_id, 'eligible': eligible, 'decision': 'eligible' if eligible else 'hold',
           'requirements': reqs, 'holds': holds, 'evidence_digest': digest, 'policy_version': policy['version'],
           'policy_digest': policy['digest'], 'incumbent': serving, 'test': test,
           'comparison': {k: (comparison or {}).get(k) for k in ('available', 'origins', 'counts', 'exclusions', 'rule', 'candidate_brier',
                                                                 'incumbent_brier', 'brier_gain_vs_incumbent', 'from', 'to')},
           'evaluated_at': now.isoformat(timespec='seconds')}
    if record:
        body = {k: v for k, v in out.items() if k != 'evaluated_at'}
        body['test'] = {k: v for k, v in test.items() if k != 'reused'}
        L.append('gate_decision', f'{candidate_id}:{digest}:{L.digest(body)[:12]}', body)
    return out
