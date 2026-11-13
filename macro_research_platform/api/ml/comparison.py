"""One fair, matched model comparison per task (and optional factor), recorded and replayable.

Every participating model sees the same dataset and target version, the same origins (annual walk-forward
refits), the same rows (complete on every input), the same information set, the same training-only scaling and
the same label purge (task `known_after`). Participants:

* base rate (training-window positive share)
* regularized logistic (L2 strength chosen on a purged inner block of each training window)
* shallow gradient boosting (depth 2)
* the native bagged neural network used by the engine (`engine.BaggedNet`, core inputs)
* each of the above with and without the factor, when a factor is named

Models that cannot be matched are listed with the reason instead of being merged into the table: the deep sequence
model (its own sequence panel and refit schedule), the panel-factor models and sections (an ~80-series panel and
expert routing: a richer information set), and the regime-switching model (its own state estimation). Fit and
prediction time are recorded per model as the computational cost.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

import numpy as np

from api.ml import research_ledger as L

PROTOCOL = 'matched-comparison-v1'
EXCLUDED = {
    'deep_sequence': 'Trains on its own multi-series sequence panel with its own refit schedule; not the same rows or information set.',
    'factor_logit': 'Uses principal-component factors of an ~80-series panel: a richer information set than the task inputs.',
    'factor_network': 'Uses the ~80-series panel factors: a richer information set.',
    'sections': 'Expert routing over economic sections built from the wider panel: a different information set.',
    'regime_switch': 'Estimates its own latent regime states; not a like-for-like refit on these rows.',
    'autonomous_tft': 'Institutional multi-task model with its own data, horizons and promotion gate.',
}


def _models():
    from sklearn.ensemble import HistGradientBoostingClassifier
    from api.ml.engine import BaggedNet
    from api.ml.factor_evaluation import _fit_logistic

    class Rate:
        def fit(self, x, y, ka):
            self.p = float(y.mean()); return self

        def predict(self, x):
            return np.full(len(x), self.p)

    class Logistic:
        def fit(self, x, y, ka):
            self.m, self.c = _fit_logistic(x, y, None, ka, None); return self

        def predict(self, x):
            return self.m.predict_proba(x)[:, 1]

    class Boost:
        def fit(self, x, y, ka):
            self.m = HistGradientBoostingClassifier(max_depth=2, max_iter=80, learning_rate=.05, random_state=0).fit(x, y); return self

        def predict(self, x):
            return self.m.predict_proba(x)[:, 1]

    class Net:
        def fit(self, x, y, ka):
            self.m = BaggedNet(n=5).fit(x, y); return self

        def predict(self, x):
            return self.m.predict(x)
    return {'base_rate': Rate, 'logistic': Logistic, 'boosting': Boost, 'neural_bagged': Net}


def _metrics(p, y):
    from api.ml.factor_evaluation import _auc, _logloss
    return {'brier': float(np.mean((p - y) ** 2)), 'log_loss': _logloss(p, y), 'auc': _auc(p, y)}


def run_payload(payload):
    """Deterministic comparison from a recorded payload (used for both the run and its replay)."""
    from api.ml.engine import cutoff
    feats, known_after = payload['features'], payload['known_after']
    base, targets, factor = payload['base'], payload['targets'], payload.get('factor_values')
    months = set(targets).intersection(*(set(base[k]) for k in feats))
    if factor is not None:
        months &= set(factor)
    num = lambda m: int(m[:4]) * 12 + int(m[5:7])
    months = sorted(m for m in months if num(m) + known_after < num(payload['origin']) and targets[m] in (0, 1))
    rows = [(m, [base[k][m] for k in feats] + ([factor[m]] if factor is not None else []), targets[m]) for m in months]
    rows = [r for r in rows if np.isfinite(r[1]).all()]
    if factor is not None:
        variants = {**{k: slice(None, len(feats)) for k in _models()}, **{k + '+factor': slice(None) for k in _models()}}
    else:
        variants = {k: slice(None) for k in _models()}
    preds = {k: [] for k in variants}
    cost = {k: {'fit_seconds': 0.0, 'predict_seconds': 0.0, 'fits': 0} for k in variants}
    ys, origins = [], []
    for year in sorted({int(r[0][:4]) for r in rows}):
        tr = [r for r in rows if r[0] < cutoff(year, known_after)]
        te = [r for r in rows if r[0][:4] == str(year)]
        if len(tr) < 120 or min(sum(r[2] == v for r in tr) for v in (0, 1)) < 10 or not te:
            continue
        x = np.array([r[1] for r in tr]); y = np.array([r[2] for r in tr]); xt = np.array([r[1] for r in te])
        mu, sd = x.mean(0), x.std(0) + 1e-9  # training-only scaling, shared by every model
        z, zt = (x - mu) / sd, (xt - mu) / sd
        for name, cols in variants.items():
            cls = _models()[name.split('+')[0]]
            t0 = time.process_time(); m = cls().fit(z[:, cols], y, known_after); t1 = time.process_time()
            preds[name].extend(m.predict(zt[:, cols]).tolist()); t2 = time.process_time()
            cost[name]['fit_seconds'] += t1 - t0; cost[name]['predict_seconds'] += t2 - t1; cost[name]['fits'] += 1
        ys.extend(r[2] for r in te); origins.extend(r[0] for r in te)
    if len(ys) < 96:
        return {'available': False, 'reason': f'Only {len(ys)} matched evaluation months (96 required)', 'months': len(ys)}
    yv = np.array(ys, float)
    results = {}
    for name, p in preds.items():
        met = _metrics(np.array(p), yv)
        if name.startswith('base_rate'):
            met['auc'] = None
        results[name] = {**met, 'cost': {k: round(v, 3) if isinstance(v, float) else v for k, v in cost[name].items()}}
    return {'available': True, 'months': len(ys), 'from': origins[0], 'to': origins[-1], 'positives': int(yv.sum()),
            'models': results, 'excluded': EXCLUDED, 'protocol': PROTOCOL,
            'rules': 'Identical rows, origins, information set, training-only scaling and label purge for every model; '
                     'only the factor differs within a with/without pair. CPU seconds are process time.'}


def build_payload(task_name, factor=None):
    from api.ml import research_inputs
    from api.ml.factor_discovery import generate, load_series
    from api.ml.forecast_contract import target_version
    from api.ml.tasks import TASKS
    task = TASKS[task_name]
    base, series = load_series()
    if any(k not in base for k in task.features):
        raise LookupError('Task inputs are not all available in the archive')
    payload = {'task': task_name, 'features': task.features, 'known_after': task.known_after,
               'base': {k: base[k] for k in task.features}, 'targets': research_inputs.targets(task),
               'origin': datetime.now(timezone.utc).strftime('%Y-%m'), 'target_version': target_version(), 'factor': factor}
    if factor:
        recipes = generate(series)
        if factor not in recipes:
            raise LookupError('Unknown factor recipe')
        payload['factor_values'] = recipes[factor]['values']
    return payload


def run(task_name, factor=None, by='system', progress=None):
    if progress:
        progress('building', .1, 'Building the matched dataset')
    payload = build_payload(task_name, factor)
    snapshot = L.snapshot(payload)
    if progress:
        progress('fitting', .3, 'Fitting every participant on identical walk-forward windows')
    started = time.time()
    result = run_payload(payload)
    record = {'task': task_name, 'factor': factor, 'snapshot': snapshot, 'by': by, 'protocol': PROTOCOL,
              'wall_seconds': round(time.time() - started, 1), 'result': result,
              'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    cid = L.digest({'snapshot': snapshot, 'protocol': PROTOCOL})[:16]
    L.append('comparison', cid, record)
    return {'comparison_id': cid, **record}


def replay(cid, progress=None):
    from api.ml.artifacts import load_verified
    rec = next((r for r in L.events('comparison', 10000) if r['identity'] == cid), None)
    if rec is None:
        raise LookupError('Unknown comparison')
    if progress:
        progress('replaying', .3, 'Re-running from the recorded snapshot')
    again = run_payload(load_verified(rec['snapshot']))
    diffs = []
    for name, m in (rec['result'].get('models') or {}).items():
        n = (again.get('models') or {}).get(name, {})
        for k in ('brier', 'log_loss', 'auc'):
            a, b = m.get(k), n.get(k)
            if not (a == b or (a is not None and b is not None and abs(a - b) <= 1e-9)):
                diffs.append({'model': name, 'metric': k, 'recorded': a, 'replayed': b})
    out = {'comparison_id': cid, 'matches': not diffs, 'differences': diffs[:30],
           'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    L.append('comparison_replay', f"{cid}:{out['at']}", out)
    return out


def listing(limit=20):
    return [{'comparison_id': r['identity'], **{k: r[k] for k in ('task', 'factor', 'snapshot', 'by', 'protocol', 'wall_seconds', 'at')},
             'result': r['result'], 'replays': [x for x in L.events('comparison_replay', 1000) if x['identity'].startswith(r['identity'] + ':')][:3]}
            for r in L.events('comparison', limit)]


def job_run(config, progress, job):
    out = run(config['task'], config.get('factor') or None, job['owner'], progress)
    return {'comparison_id': out['comparison_id'], 'months': out['result'].get('months'), 'available': out['result'].get('available')}


def job_replay(config, progress, job):
    return replay(config['comparison_id'], progress)
