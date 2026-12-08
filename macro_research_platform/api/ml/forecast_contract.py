"""One forecast eligibility and pairing contract for evaluation, promotion and the UI.

A forecast is described by: model artifact identity, task, target definition version, target month (origin),
prediction horizon, target interval, exact issue timestamp (timezone-aware), information cutoff (the newest input
month it read), and how its outcome matures and is revised. Two forecasts are compared only when they answer the
same question (task, target version, origin, horizon) and both were issued under the same deadline, so neither saw
information the other could not. A month label alone is never evidence of when a forecast was made.

Every forecast that is not paired is counted under an explicit reason.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

POLICY_PATH = Path(__file__).resolve().parents[2] / 'config' / 'ml_promotion_policy.json'
CONTRACT_VERSION = 'forecast-pairing-v1'

# Prediction horizon per task, in months: the length of the outcome window the label describes.
HORIZON = {'recession_12m': 12, 'spx_drawdown_6m': 6, 'yields_up_3m': 3, 'inflation_up_3m': 3,
           'oil_up_3m': 3, 'unemployment_up_6m': 6, 'fed_cut_6m': 6, 'indpro_down_6m': 6, 'housing_down_6m': 6}

REASONS = {
    'missing_issue_time': 'No issue timestamp recorded',
    'timestamp_without_timezone': 'Issue timestamp has no time zone',
    'missing_target_version': 'Target definition version not recorded (legacy row)',
    'target_version_mismatch': 'Different target definition version from the comparison',
    'missing_artifact_identity': 'Model artifact identity not recorded (legacy row)',
    'horizon_mismatch': 'Different prediction horizon',
    'issued_after_deadline': 'Issued after the shared deadline for this target month',
    'information_after_origin': 'Read inputs labelled after the target month',
    'duplicate_superseded': 'Later duplicate of an eligible forecast for the same target',
    'no_counterpart': 'No eligible forecast from the other model for this target month',
    'outcome_not_matured': 'Outcome not yet matured',
    'no_outcome': 'No observed outcome recorded',
}


def policy():
    body = POLICY_PATH.read_bytes()
    out = json.loads(body)
    out['digest'] = hashlib.sha256(body).hexdigest()
    return out


def target_version():
    return hashlib.sha256((Path(__file__).with_name('tasks.py')).read_bytes()).hexdigest()


def _month_start(month):
    return datetime(int(month[:4]), int(month[5:7]), 1, tzinfo=timezone.utc)


def _number(month):
    return int(month[:4]) * 12 + int(month[5:7])


def _shift(month, n):
    v = _number(month) - 1 + n
    return f'{v // 12:04d}-{v % 12 + 1:02d}'


def parse_time(text):
    """(datetime in UTC, reason). Naive or unparsable times return a reason instead of a guess."""
    if not text:
        return None, 'missing_issue_time'
    try:
        t = datetime.fromisoformat(str(text).replace('Z', '+00:00'))
    except ValueError:
        return None, 'missing_issue_time'
    if t.tzinfo is None:
        return None, 'timestamp_without_timezone'
    return t.astimezone(timezone.utc), None


def deadline(origin, window_days):
    """Latest issue time for a forecast of target month `origin` (shared by every model family)."""
    return _month_start(origin) + timedelta(days=window_days)


def describe(task, origin, known_after):
    h = HORIZON.get(task)
    return {'task': task, 'origin': origin, 'horizon_months': h,
            'target_interval': [origin, _shift(origin, h - 1)] if h else None,
            'matures': _shift(origin, known_after) if known_after is not None else None}


def native_forecast(row, task):
    """A native engine log row as a forecast record. Legacy rows keep their missing fields as None."""
    keys = row.keys() if hasattr(row, 'keys') else row
    get = (lambda k: row[k] if k in keys else None)
    return {'model': get('model'), 'artifact': get('artifact'), 'task': task, 'origin': get('month'),
            'probability': get('probability'), 'issued_at': get('logged_at'), 'info_cutoff': get('info_cutoff'),
            'target_version': get('target_version'), 'horizon_months': HORIZON.get(task)}


def factor_forecast(event, artifact):
    return {'model': 'factor:' + event['candidate_id'], 'artifact': artifact or event.get('model_digest'),
            'task': event.get('task'), 'origin': event['origin'], 'probability': event.get('challenger'),
            'issued_at': event.get('issued_at'), 'info_cutoff': event.get('as_of'),
            'target_version': event.get('target_schema'), 'horizon_months': HORIZON.get(event.get('task'))}


def eligibility(f, *, window_days, target=None):
    """Reasons this forecast cannot be used as prospective evidence (empty list = eligible)."""
    reasons = []
    t, why = parse_time(f.get('issued_at'))
    if why:
        reasons.append(why)
    if not f.get('target_version'):
        reasons.append('missing_target_version')
    elif target and f['target_version'] != target:
        reasons.append('target_version_mismatch')
    if not f.get('artifact'):
        reasons.append('missing_artifact_identity')
    if f.get('horizon_months') is None or (f.get('task') in HORIZON and f['horizon_months'] != HORIZON[f['task']]):
        reasons.append('horizon_mismatch')
    if t is not None and f.get('origin') and t > deadline(f['origin'], window_days):
        reasons.append('issued_after_deadline')
    if f.get('info_cutoff') and f.get('origin') and _number(str(f['info_cutoff'])[:7]) > _number(f['origin']):
        reasons.append('information_after_origin')
    return reasons


def _eligible_by_origin(rows, window_days, target, excluded, side):
    keep = {}
    for f in sorted(rows, key=lambda r: (str(r.get('origin')), str(r.get('issued_at')))):
        reasons = eligibility(f, window_days=window_days, target=target)
        if not reasons and f['origin'] in keep:
            reasons = ['duplicate_superseded']
        if reasons:
            for r in reasons:
                excluded[side][r] += 1
            continue
        keep[f['origin']] = f
    return keep


def pair(candidate, incumbent, outcomes, *, now=None, window_days=None, known_after=0):
    """Pair candidate and incumbent forecasts on the same target months under one contract.

    `outcomes` maps target month → observed label (first eligible observation, per the revision policy).
    Returns pairs plus exclusion counts per side and reason; nothing is imputed.
    """
    now = now or datetime.now(timezone.utc)
    if window_days is None:
        window_days = policy()['forecast_pairing']['issue_window_days']
    target = target_version()
    excluded = {'candidate': Counter(), 'incumbent': Counter(), 'pair': Counter()}
    cand = _eligible_by_origin(candidate, window_days, target, excluded, 'candidate')
    inc = _eligible_by_origin(incumbent, window_days, target, excluded, 'incumbent')
    pairs = []
    for origin in sorted(set(cand) | set(inc)):
        if origin not in cand or origin not in inc:
            excluded['pair']['no_counterpart'] += 1
            continue
        matures = _shift(origin, known_after)
        if _month_start(matures) > now:
            excluded['pair']['outcome_not_matured'] += 1
            continue
        y = outcomes.get(origin)
        if y not in (0, 1):
            excluded['pair']['no_outcome'] += 1
            continue
        c, i = cand[origin], inc[origin]
        tc, ti = parse_time(c['issued_at'])[0], parse_time(i['issued_at'])[0]
        pairs.append({'origin': origin, 'y': int(y), 'candidate': float(c['probability']), 'incumbent': float(i['probability']),
                      'candidate_issued_at': tc.isoformat(), 'incumbent_issued_at': ti.isoformat(),
                      'candidate_info_cutoff': c.get('info_cutoff'), 'incumbent_info_cutoff': i.get('info_cutoff'),
                      'issue_gap_days': round((ti - tc).total_seconds() / 86400, 2),
                      'candidate_artifact': c['artifact'], 'incumbent_artifact': i['artifact']})
    return {'contract': CONTRACT_VERSION, 'window_days': window_days, 'target_version': target, 'pairs': pairs,
            'counts': {'candidate_forecasts': len(candidate), 'incumbent_forecasts': len(incumbent),
                       'candidate_eligible': len(cand), 'incumbent_eligible': len(inc), 'paired': len(pairs)},
            'exclusions': {side: dict(v) for side, v in excluded.items()},
            'reasons': REASONS,
            'rule': (f'Same task, target version, target month and horizon; both issued no later than {window_days} days after the '
                     'target month starts, with timezone-aware timestamps and recorded artifact identities; inputs no later than the '
                     'target month; earliest eligible forecast per month; only matured observed outcomes.')}
