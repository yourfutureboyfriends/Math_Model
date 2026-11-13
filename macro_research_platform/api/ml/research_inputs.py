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
    # These are observed labels persisted by the native walk-forward pipeline, not model predictions.
    for version in ('4','3'):
        data=(_disk_load('ri_ml_bt'+version+'_'+task.name) or {}).get('data',{}).get('history',{})
        if data.get('months') and len(data['months'])==len(data.get('y',[])):
            return {m:int(y) for m,y in zip(data['months'],data['y']) if y in (0,1)}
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
