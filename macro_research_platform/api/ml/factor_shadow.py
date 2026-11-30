"""Frozen logistic challenger recipes; forecasts start next month, never backdated."""
from datetime import datetime,timezone
import hashlib
from pathlib import Path
import math
import numpy as np
from api.ml import research_ledger as L
from api.ml import research_inputs as _inputs


def archived_targets(task):
    # Operational collection of outcomes for already-issued frozen forecasts. Restricted months are routed to the
    # campaign vault below, never to the public ledger.
    # looked up at call time, not bound at import: a binding taken while a test (or a hot reload) had replaced
    # research_inputs.targets kept the replacement for the rest of the process
    return _inputs.targets(task,'collection')


def number(month):
    return int(month[:4])*12+int(month[5:])


def shift(month,n):
    value=number(month)-1+n
    return f'{value//12:04d}-{value%12+1:02d}'


def vector(features,base,candidate,month):
    values=[base.get(k,{}).get(month) for k in features]+[candidate.get(month)]
    return values if all(isinstance(v,(int,float)) and math.isfinite(v) for v in values) else None


def as_of(features,base,candidate,latest=None):
    """Newest month whose whole input vector exists. Publication lags differ per series, so this is
    usually behind the calendar month; a forecast may only target an origin after it."""
    months=set(candidate)
    for k in features:months&=set(base.get(k,{}))
    if latest:months={m for m in months if m<=latest}
    return max(months) if months else None


def horizon(task,base,candidate,month):
    """Frozen months between an input vector and the target it predicts.

    One month is not servable: the slowest required series trails the calendar, so `as_of + 1` is a
    month that has already begun. Predicting `as_of + lag + 1` keeps the origin genuinely in the
    future while training and serving use the identical input-to-target offset.
    """
    reference=as_of(task.features,base,candidate,month)
    return number(month)-number(reference)+1 if reference else None


def enroll(screening,spec,task,base,candidate,targets,month,snapshot,generation=0,retrain_of=None,reason=None):
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    months=horizon(task,base,candidate,month)
    if months is None:return
    # One frozen variant per screening recipe. A later batch must not spawn a look-alike whose only
    # difference is the input offset it happened to measure that day.
    # A retrain is a new generation with its own identity; generation 0 keeps its original identity form.
    if any(r['specification'].get('screening_id')==screening and int(r['specification'].get('generation',0))==generation
           for r in L.events('candidate',10000)):return
    # The offset is part of the identity: this variant is not the screened historical model.
    body={'screening_recipe':screening,'shadow_protocol':'lagged-input-v2','horizon':months}
    if generation:body.update(generation=generation,trained_through=month)
    identity=L.digest(body)
    if any(r['identity']==identity for r in L.events('candidate',10000)):return
    spec={**spec,'screening_id':screening,'horizon':months}
    if generation:spec.update(generation=generation,retrain_of=retrain_of,retrain_reason=reason)
    rows=[]
    for origin,y in sorted(targets.items()):
        x=vector(task.features,base,candidate,shift(origin,-months))
        if shift(origin,task.known_after)<month and y in (0,1) and x is not None:rows.append((origin,x,y))
    if len(rows)<120 or min(sum(r[2]==v for r in rows) for v in (0,1))<10:return
    # Calibration is held out from all fitted weights and scalers, with an outcome gap.
    reserve=64
    boundary=len(rows)-reserve-task.known_after
    train=rows[:boundary] if boundary>=120 else rows
    calibration=rows[-reserve:] if boundary>=120 else []
    if min(sum(r[2]==v for r in train) for v in (0,1))<10:return
    x=np.array([r[1] for r in train]);y=np.array([r[2] for r in train]);models=[]
    for data in (x[:,:-1],x):
        scaler=StandardScaler().fit(data)
        model=LogisticRegression(C=1,max_iter=300,random_state=0).fit(scaler.transform(data),y)
        models.append({'mean':scaler.mean_.tolist(),'scale':scaler.scale_.tolist(),
                       'coef':model.coef_[0].tolist(),'intercept':float(model.intercept_[0])})
    uncertainty={'alpha':.1,'count':0,'quantile':None,'status':'insufficient calibration','calibrated_through':None}
    if calibration:
        from api.ml.institutional.uncertainty import SplitConformal
        predictions=np.array([probability(models[1],r[1])[0] for r in calibration]).reshape(-1,1,1)
        outcomes=np.array([r[2] for r in calibration]).reshape(-1,1,1)
        cal=SplitConformal(('binary',),alpha=.1,minimum=64).fit(predictions,outcomes,np.ones_like(outcomes,dtype=bool),model_digest=L.digest(models))
        quantile=float(cal.q[0,0])
        uncertainty={'alpha':.1,'count':len(calibration),'quantile':quantile if math.isfinite(quantile) else None,
                     'status':'historical split calibration','calibrated_through':calibration[-1][0],
                     'model_digest':L.digest(models)}
    uncertainty['limitation']='Label sets, not probability confidence intervals. Exchangeability is not assured for macro time series.'
    L.append('candidate',identity,{'specification':spec,'models':models,'enrolled_month':month,
            'input_snapshot':snapshot,'stage':'shadow','model_digest':L.digest(models),'horizon':months,
            'protocol':f'Inputs {months} month(s) before the target; separately frozen variant, not the screened historical model.',
            'trained_rows':len(train),'trained_through':train[-1][0],'uncertainty':uncertainty})
    # Arrival order in the hypothesis family is persisted at enrollment, before any prospective outcome exists.
    from api.ml import campaigns
    from api.ml.forecast_contract import policy
    campaigns.family_rank(f"promotion:{policy().get('hypothesis_family','factor-promotion')}:{spec['task']}",identity)
    return identity


def probability(model,x):
    z=(np.asarray(x)-model['mean'])/model['scale']
    logit=float(z@np.asarray(model['coef'])+model['intercept'])
    return float(1/(1+np.exp(-np.clip(logit,-40,40)))),float(np.max(np.abs(z)))


def cycle(base,recipes,tasks,now=None):
    now=now or datetime.now(timezone.utc)
    month=now.strftime('%Y-%m')
    candidates=L.events('candidate',10000)
    # A fixed maximum protects source providers and the research worker. A retired candidate stops
    # issuing here, but its outstanding forecasts are still scored below, so retirement never strands
    # an origin that matures later.
    gone={r['identity'] for r in L.events('retirement',100000)}
    active=[c for c in candidates if c['identity'] not in gone and shift(c['enrolled_month'],12)>=month][:24]
    targets={}
    for c in active:
        identity=c['identity'];spec=c['specification'];task=tasks.get(spec['task'])
        if task is None or task.features!=spec['features'] or task.known_after!=spec['known_after']:continue
        if spec.get('target_schema') and spec['target_schema']!=hashlib.sha256(Path(__file__).with_name('tasks.py').read_bytes()).hexdigest():continue
        if spec.get('recipe_version') and spec['recipe_version']!=hashlib.sha256(Path(__file__).with_name('factor_discovery.py').read_bytes()).hexdigest():continue
        if task.name not in targets:targets[task.name]=archived_targets(task)
        candidate=recipes.get(spec['factor'],{}).get('values',{})
        months=int(spec.get('horizon',1))
        reference=as_of(spec['features'],base,candidate,month)
        if reference is None:
            if not any(r['identity']==identity+':'+month for r in L.events('abstention',10000)):
                L.append('abstention',identity+':'+month,{'candidate_id':identity,'origin':None,
                         'reason':'No month has a complete input vector'})
            continue
        origin=shift(reference,months);key=identity+':'+origin
        x=vector(spec['features'],base,candidate,reference)
        if number(origin)<=number(month):
            # Inputs fell further behind than at enrollment; issuing would backdate the target window.
            reason=f'Inputs lag the frozen {months}-month horizon; origin {origin} has already begun'
        elif x is None:reason='Non-finite feature values'
        else:reason=None
        if reason:
            if not any(r['identity']==key for r in L.events('abstention',10000)):
                L.append('abstention',key,{'candidate_id':identity,'origin':origin,'as_of':reference,'reason':reason})
        elif not any(r['identity']==key for r in L.events('forecast',10000)):
            if L.digest(c['models'])!=c['model_digest']:raise ValueError('Frozen model integrity failure')
            pb,zb=probability(c['models'][0],x[:-1]);pc,zc=probability(c['models'][1],x)
            if max(zb,zc)>8:
                L.append('abstention',key+':range',{'candidate_id':identity,'origin':origin,'as_of':reference,'reason':'Input outside training range (absolute z > 8)'})
            else:
                snapshot=L.snapshot({'values':x,'features':spec['features']+[spec['factor']],
                                     'feature_month':reference,'horizon':months,'captured_at':now.isoformat()})
                uncertainty=c.get('uncertainty') or {'quantile':None,'count':0,'status':'insufficient calibration'}
                q=uncertainty.get('quantile')
                labels=[0,1] if q is None else [label for label,score in ((0,pc),(1,1-pc)) if score<=q]
                L.append('forecast',key,{'candidate_id':identity,'task':task.name,'origin':origin,
                         'issued_at':now.isoformat(),'baseline':pb,'challenger':pc,'model_digest':c['model_digest'],
                         'input_snapshot':snapshot,'known_after':task.known_after,'as_of':reference,'horizon':months,
                         'target_schema':spec.get('target_schema'),'label_set':labels,'uncertainty':uncertainty})
    from api.ml import campaigns
    scored={r['identity']:r.get('target') for r in L.events('outcome',100000)}
    windows=campaigns.restricted_windows();vaulted=campaigns.vaulted_identities()
    for row in L.events('forecast',100000):
        if row['identity'] in vaulted:continue
        # An unscored forecast is only worth looking at once its target has matured; checking that
        # first keeps an immature origin from triggering a label lookup it cannot use.
        already=scored.get(row['identity'])
        if already is None:
            if shift(row['origin'],row['known_after'])>=month:continue
            if row['issued_at']>=row['origin']+'-01T00:00:00+00:00':continue
        task=tasks.get(row['task'])
        if task is None or task.known_after!=row['known_after']:continue
        if row.get('target_schema') and row['target_schema']!=hashlib.sha256(Path(__file__).with_name('tasks.py').read_bytes()).hexdigest():continue
        if task.name not in targets:targets[task.name]=archived_targets(task)
        y=targets[task.name].get(row['origin'])
        if y not in (0,1):continue
        if already is not None:
            # A revised archive can move a label that was already scored. The original outcome is
            # immutable evidence, so the revision is recorded beside it rather than overwriting it,
            # and every score derived from the original keeps meaning what it said. The revised value
            # is part of the identity and nothing in the payload varies with the clock, so noticing
            # the same revision again next cycle is a no-op instead of an immutability conflict.
            if already!=y:
                L.append('label_revision',row['identity']+':'+str(y),
                         {'candidate_id':row['candidate_id'],'origin':row['origin'],'forecast':row['identity'],
                          'originally_scored':already,'revised_to':y,
                          'effect':'Recorded outcome and all scores derived from it still reflect the earlier value.'})
            continue
        payload={'candidate_id':row['candidate_id'],'origin':row['origin'],
                 'target':y,'observed_at':now.isoformat(),'baseline_loss':(row['baseline']-y)**2,
                 'challenger_loss':(row['challenger']-y)**2,'label_set_covered':y in row.get('label_set',[0,1]),
                 'label_policy':'First eligible target observed by this collector; a later revision is recorded separately, never applied here.'}
        if campaigns.restricted(task.name,row['origin'],windows):
            # Collected and kept inside the evaluation boundary; nothing derived from it reaches the ledger.
            campaigns.vault_outcome(row['identity'],task.name,row['origin'],row['candidate_id'],payload)
            continue
        L.append('outcome',row['identity'],payload)
    outcomes=L.events('outcome',100000)
    for c in candidates:
        # Every candidate with matured origins is scored, including retired ones: an outstanding
        # forecast that matures after retirement is still evidence about the frozen artifact.
        cohort=[r for r in outcomes if r['candidate_id']==c['identity']]
        if not cohort:continue
        gain=float(np.mean([r['baseline_loss']-r['challenger_loss'] for r in cohort]))
        realized=float(np.mean([bool(r.get('label_set_covered')) for r in cohort]))
        alpha=(c.get('uncertainty') or {}).get('alpha')
        L.append('shadow_score',c['identity']+':'+str(len(cohort)),{'candidate_id':c['identity'],
                 'origins':len(cohort),'brier_gain':gain,'status':'collecting evidence',
                 'realized_coverage':realized,'nominal_coverage':1-alpha if alpha else None,
                 'coverage_note':'Empirical coverage of the frozen label sets on matured origins. Small samples are noisy and time-series exchangeability is not assured, so this is monitoring, not a guarantee.',
                 'production_eligible':False,'reason':'Descriptive prospective score only; requires independent deployment review.'})
