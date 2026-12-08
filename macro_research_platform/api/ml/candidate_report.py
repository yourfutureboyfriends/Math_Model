"""Candidate decision reports built only from persisted evidence.

Two kinds of candidate exist: screened recipes (every recorded evaluation) and frozen shadow candidates (enrolled
after surviving screening). For each, the report separates historical and prospective evidence, shows the matched
incumbent comparison with its exclusions, lists every promotion requirement with its status, and states the next
action that could resolve a hold. The explanation text is assembled deterministically from those records; nothing
here computes a new metric or overrides the authoritative gate (api/ml/promotion_gate.py).
"""
from __future__ import annotations

from datetime import datetime, timezone

from api.ml import research_ledger as L

NEXT_ACTION = {
    'candidate': 'Nothing to do: the candidate is retired or unknown.',
    'bundle': 'Re-enroll a new generation: the frozen bundle no longer matches the current code or task definition.',
    'screening': 'Not promotable: only a recipe that survives the multiplicity-corrected screen is enrolled in shadow.',
    'input_contracts': 'Run discovery (or a data refresh) so every input has a current, passing, compatible data contract.',
    'artifact_integrity': 'Run "Verify artifacts" under Jobs & health and resolve any corrupt or missing snapshot.',
    'calibration': 'Wait for, or re-enroll with, a held-out calibration cohort within the staleness limit.',
    'coverage': 'Wait for more matured prospective outcomes to judge coverage.',
    'incumbent_cohort': 'Wait for on-time, metadata-complete forecasts from both the candidate and the serving incumbent to mature.',
    'statistical_policy': 'Wait for enough paired matured outcomes; the policy threshold is frozen and will not be lowered.',
}


def _evaluations():
    latest = {}
    for r in L.events('evaluation', 100000):  # newest first
        cid = r.get('candidate_id') or r['identity']
        latest.setdefault(cid, r)
    return latest


def listing():
    from api.ml import campaigns, lifecycle, promotion_gate
    rows = []
    shadow = L.events('candidate', 100000)
    by_screen = {c['specification'].get('screening_id'): c for c in shadow}
    for cid, e in _evaluations().items():
        if cid in by_screen:
            continue
        rows.append({'id': cid, 'kind': 'screened', 'factor': e.get('factor'), 'task': e.get('task'), 'run_id': e.get('run_id') or e['identity'].split(':')[0],
                     'status': e.get('status'), 'stage': campaigns.candidate_stage(evaluation=e),
                     'discovery_gain': e.get('discovery_gain'), 'recent_48m_gain': e.get('recent_48m_gain'),
                     'p_value': e.get('p_value'), 'adjusted_p': e.get('adjusted_p'), 'trials': e.get('trials_searched'),
                     'evaluation_months': e.get('evaluation_months'), 'recorded_at': e['recorded_at'], 'protocol': e.get('protocol')})
    gone = lifecycle.retired()
    for c in shadow:
        g = promotion_gate.evaluate(c['identity'])
        rows.append({'id': c['identity'], 'kind': 'shadow', 'factor': c['specification'].get('factor'), 'task': c['specification'].get('task'),
                     'status': 'retired' if c['identity'] in gone else g['decision'], 'stage': campaigns.candidate_stage(candidate=c, gate=g),
                     'generation': c['specification'].get('generation', 0), 'holds': len(g['holds']), 'recorded_at': c['recorded_at']})
    return {'candidates': rows, 'counts': {s: sum(1 for r in rows if r['stage'] == s) for s in {r['stage'] for r in rows}},
            'stages': list(campaigns.STAGES)}


def _lineage(run_id):
    from api.ml import jobs
    started = next((r for r in L.events('run_started', 10000) if r['identity'] == run_id), None)
    contract = next((r for r in L.events('data_contract', 10000) if r['identity'] == run_id), None)
    try:
        job = jobs.get(run_id, with_events=False)
    except LookupError:
        job = None
    return {'run_id': run_id, 'protocol': (started or {}).get('protocol'), 'code': (started or {}).get('code'),
            'revision': (started or {}).get('revision'), 'environment': (started or {}).get('environment'),
            'data_contract': contract and {'digest': contract['digest'], 'classes': contract['classes'], 'recorded_at': contract.get('recorded_at')},
            'job': job and {'id': job['id'], 'state': job['state'], 'kind': job['kind'], 'finished_at': job['finished_at']}}


def diagnose(requirements, historical=None, comparison=None, restricted_pending=0, policy_alpha=.05):
    """Classify every unmet requirement: what failed, the evidence, the policy, a next action and whether time alone
    can resolve it. A rejected hypothesis is never answered with 'search more'."""
    out = []
    h = historical or {}
    for r in requirements:
        if r['status'] == 'passed':
            continue
        key, cat, timed, action = r['key'], 'operational incompatibility', False, NEXT_ACTION.get(r['key'])
        if key == 'screening':
            if h.get('status') == 'insufficient evidence':
                cat, timed, action = 'insufficient observations', True, 'More labelled history must accumulate; nothing to change now.'
            elif (h.get('discovery_gain') or 0) <= 0 or (h.get('recent_48m_gain') or 0) <= 0:
                cat, action = 'poor predictive evidence', 'Hypothesis not supported; do not re-test the same recipe on the same data.'
            elif h.get('p_value') is not None and h['p_value'] <= policy_alpha < (h.get('adjusted_p') or 1):
                cat, action = 'multiple-testing rejection', ('Promising only before correcting for the search; a new, pre-registered '
                                                           'campaign on future data is the honest next test, not more searching.')
            else:
                cat, action = 'poor predictive evidence', 'Hypothesis not supported; do not re-test the same recipe on the same data.'
        elif key == 'input_contracts':
            cat, timed = 'data-quality failure', 'stale' in r['status']
        elif key in ('calibration', 'coverage'):
            cat, timed = ('calibration failure', r['status'] == 'stale') if key == 'calibration' else ('insufficient observations', True)
        elif key == 'incumbent_cohort':
            ex = (comparison or {}).get('exclusions') or {}
            inc = ex.get('incumbent') or {}
            if any(k in inc for k in ('missing_target_version', 'missing_artifact_identity', 'timestamp_without_timezone')):
                cat, timed = 'missing incumbent forecasts', True
                action = 'Legacy incumbent rows lack timing metadata; on-time incumbent forecasts accumulate from the next monthly fit.'
            elif inc.get('issued_after_deadline') or (ex.get('candidate') or {}).get('issued_after_deadline'):
                cat, action = 'incompatible forecast timing', 'Forecasts were issued after the shared deadline and cannot be paired.'
            else:
                cat, timed = 'insufficient observations', True
        elif key == 'statistical_policy':
            cat, timed = ('insufficient observations', True) if r['status'] == 'missing' else ('poor predictive evidence', False)
        elif key in ('bundle', 'artifact_integrity', 'candidate'):
            cat = 'operational incompatibility'
        if restricted_pending and key in ('incumbent_cohort', 'statistical_policy', 'coverage'):
            cat = 'restricted campaign evidence'
            action = f'{restricted_pending} matured outcomes are held for a campaign final evaluation and are not used here.'
        out.append({'requirement': key, 'label': r['label'], 'status': r['status'], 'category': cat, 'evidence': r['reason'],
                    'policy': 'factor-promotion policy (config/ml_promotion_policy.json)', 'next_action': action,
                    'time_resolvable': timed})
    return out


def _explain(requirements):
    failing = [r for r in requirements if r['status'] != 'passed']
    if not failing:
        return 'Every promotion requirement is met; promotion still needs an authorized pm or risk approval.'
    first = failing[0]
    return (f"Held. {len(failing)} of {len(requirements)} requirements are not met. The first is '{first['label']}': "
            f"{first['reason']}. Next action: {NEXT_ACTION.get(first['key'], 'Review the requirement evidence.')}")


def report(identifier, now=None):
    from api.ml import campaigns, factor_shadow, lifecycle, promotion_gate
    from api.ml.forecast_contract import HORIZON
    now = now or datetime.now(timezone.utc)
    shadow = next((c for c in L.events('candidate', 100000) if c['identity'] == identifier), None)
    evaluations = _evaluations()
    if shadow is None and identifier not in evaluations:
        raise LookupError('Unknown candidate')
    spec = shadow['specification'] if shadow else {}
    e = evaluations.get(spec.get('screening_id') if shadow else identifier) or {}
    factor = spec.get('factor') or e.get('factor')
    agent = None
    if factor and factor.startswith('agent/'):
        agent = next((s for b in L.events('agent_recipes', 10000) for s in b['recipes'] if 'agent/' + L.digest(s)[:24] == factor), None)
    run_id = e.get('run_id') or (e.get('identity', '').split(':')[0] if e else None)
    historical = {k: e.get(k) for k in ('status', 'reason', 'discovery_gain', 'recent_48m_gain', 'gain_ci90', 'p_value', 'adjusted_p',
                                        'trials_searched', 'evaluation_months', 'from', 'to', 'positives', 'metrics', 'calibration',
                                        'subgroups', 'model_comparison', 'regularization', 'protocol')} if e else None
    all_evals = [{'run_id': r.get('run_id') or r['identity'].split(':')[0], 'status': r.get('status'), 'adjusted_p': r.get('adjusted_p'),
                  'trials': r.get('trials_searched'), 'recorded_at': r['recorded_at']}
                 for r in L.events('evaluation', 100000) if r.get('factor') == factor and r.get('task') == (spec.get('task') or e.get('task'))]
    out = {'id': identifier, 'kind': 'shadow' if shadow else 'screened', 'factor': factor, 'task': spec.get('task') or e.get('task'),
           'definition': {'recipe': spec.get('recipe') or e.get('recipe'), 'sources': spec.get('sources') or e.get('sources'),
                          'task_inputs': spec.get('features') or e.get('features'), 'agent_recipe': agent,
                          'hypothesis': spec.get('hypothesis') or e.get('hypothesis')},
           'lineage': {**(_lineage(run_id) if run_id else {}), 'input_snapshot': (shadow or {}).get('input_snapshot'),
                       'model_digest': (shadow or {}).get('model_digest'), 'generation': spec.get('generation', 0),
                       'retrain_of': spec.get('retrain_of')},
           'historical': historical, 'evaluation_history': all_evals,
           'historical_note': 'Walk-forward screening on revised history. Development evidence: these months were inspected by repeated searches.'}
    if not shadow:
        reqs = [{'key': 'screening', 'label': promotion_gate.REQUIREMENT_LABELS['screening'],
                 'status': 'passed' if e.get('status') == 'needs prospective validation' else 'failed',
                 'reason': f"Screening status: {e.get('status')}" + (f" (adjusted p {e['adjusted_p']:.3f} after {e.get('trials_searched')} trials)" if e.get('adjusted_p') is not None else '')}]
        for key in ('bundle', 'input_contracts', 'calibration', 'coverage', 'incumbent_cohort', 'statistical_policy'):
            reqs.append({'key': key, 'label': promotion_gate.REQUIREMENT_LABELS[key], 'status': 'not_reached',
                         'reason': 'Not reached: the recipe was never enrolled as a frozen shadow candidate'})
        out['diagnosis'] = diagnose(reqs[:1], historical)
        out.update(stage=campaigns.candidate_stage(evaluation=e), requirements=reqs, prospective=None, comparison=None,
                   decision='hold', explanation=_explain(reqs), earliest_maturity=None,
                   next_action=NEXT_ACTION['screening'] if reqs[0]['status'] == 'failed' else 'Await enrollment in the next shadow cycle.')
        return out
    gate = promotion_gate.evaluate(identifier, now=now)
    forecasts = [r for r in L.events('forecast', 100000) if r['candidate_id'] == identifier]
    outcomes = {r['origin']: r for r in L.events('outcome', 100000) if r['candidate_id'] == identifier}
    pending = sorted(f['origin'] for f in forecasts if f['origin'] not in outcomes)
    maturity = factor_shadow.shift(pending[0], spec.get('known_after', 0)) if pending else None
    with campaigns.connect() as db:
        restricted_pending = db.execute('SELECT count(*) FROM vault WHERE candidate_id=?', (identifier,)).fetchone()[0]
    out['diagnosis'] = diagnose(gate['requirements'], historical, gate['comparison'], restricted_pending,
                                gate['test'].get('alpha') or .05)
    out.update(stage=campaigns.candidate_stage(candidate=shadow, gate=gate), decision=gate['decision'],
               requirements=gate['requirements'], evidence_digest=gate['evidence_digest'], policy_version=gate['policy_version'],
               test=gate['test'], comparison=gate['comparison'], explanation=_explain(gate['requirements']),
               next_action=next((NEXT_ACTION.get(r['key']) for r in gate['requirements'] if r['status'] != 'passed'), 'Request an authorized promotion review.'),
               prospective={'forecasts': len(forecasts), 'matured_outcomes': len(outcomes), 'pending': len(pending),
                            'coverage': lifecycle.coverage(identifier),
                            'calibration': lifecycle.calibration_state(shadow.get('uncertainty'), now),
                            'abstentions': [a for a in L.events('abstention', 2000) if a.get('candidate_id') == identifier][:10]},
               earliest_maturity=maturity, horizon_months=HORIZON.get(spec.get('task')),
               maturity_note=('Earliest outcome month for a pending forecast; the label is final after the task\'s known-after delay.'
                              if maturity else 'No pending forecast; maturity cannot be calculated until one is issued.'))
    return out


def series_usage(version):
    """Runs (and candidates screened in them) whose data contract used this dataset version."""
    runs = [r['identity'] for r in L.events('data_contract', 10000)
            if any((v.get('version') if isinstance(v, dict) else v) == version for v in (r.get('series') or {}).values())]
    cands = [c['identity'] for c in L.events('candidate', 100000)
             if any(e.get('candidate_id') == c['specification'].get('screening_id') and e.get('run_id') in runs
                    for e in L.events('evaluation', 100000))]
    return {'runs': runs, 'shadow_candidates': cands}
