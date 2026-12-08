"""Read existing input archives without rebuilding every provider during a research job."""
from api.handlers.macro_inputs import _disk_load


def features():
    load=lambda name:(_disk_load(name) or {}).get('data')
    curve=load('ri_gsw_ts_ntfs') or {};pay=load('ri_payems_rt') or {}
    out={key:{m:v[i] for m,v in curve.get('monthly',{}).items() if v[i] is not None} for i,key in enumerate(('ts','ntfs'))}
    out['ebp']={r[0]:float(r[2]) for r in (load('ri_ebp') or []) if r[2] is not None}
    out['pay6']=pay.get('pay6_real_time',{});out['baa']=load('ri_baa_spread') or {}
    for name in ('ri_ml_fred','ri_ml_market'):out.update(load(name) or {})
    if not any(out.values()):raise ValueError('No archived model inputs. Refresh data first.')
    return out


def _labels(task):
    """Observed labels (not predictions) from the walk-forward behind the task's currently published result — the
    record that result names (`backtest_key`), refitted monthly — else the task's own target.

    It used to read fixed names `ri_ml_bt4_<task>` / `ri_ml_bt3_<task>`, which the engine stopped writing in early
    November 2026 (its keys now carry the model fingerprint): every lookup since returned labels frozen on 4 Nov (the
    CPI task's last labelled month 2026-06), so outcomes maturing later were never collected, and a test task named
    like a leftover file could read it."""
    try:
        from api.ml import engine
        published = engine.cached(task.name) if task.name in engine.TASKS else None
        key = (published or {}).get('backtest_key')
        data = (_disk_load('ri_' + key) or {}).get('data', {}).get('history', {}) if key else {}
        if data.get('months') and len(data['months']) == len(data.get('y', [])):
            return {m: int(y) for m, y in zip(data['months'], data['y']) if y in (0, 1)}
    except Exception:                                                  # noqa: BLE001 — fall back to the target itself
        pass
    return task.target()


def targets(task,purpose='development'):
    """Observed labels under the campaign access policy (api/ml/campaigns.py): every purpose except 'collection'
    removes restricted months. 'collection' is used only by shadow scoring, which vaults restricted outcomes."""
    labels=_labels(task)
    if purpose=='development':
        from api.ml.campaigns import guard
        return guard(task.name,labels)
    if purpose=='collection':
        # Only factor_shadow.cycle: it routes restricted months to the campaign vault, never to the ledger.
        return labels
    if purpose=='scoring':
        from api.ml.campaigns import guard
        return guard(task.name,labels)
    raise ValueError('Unknown label purpose')
