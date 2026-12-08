"""Fixed evaluation protocol, independent of candidate generation."""
import numpy as np

PROTOCOL = "expanding-logistic-purged-v3"
DRAWS = 1000
BLOCK = 12


def block_bootstrap_p(gains, draws=DRAWS, block=BLOCK, seed=0):
    """One-sided moving-block bootstrap p-value for H0: mean paired gain <= 0.

    Blocks preserve the serial dependence that overlapping targets and persistent macro series
    create; an i.i.d. resample would understate the variance and overstate significance.
    Returns None when the series is too short to resample meaningfully.
    """
    x = np.asarray(gains, dtype=float)
    n = len(x)
    if n < block * 2: return None
    observed = float(x.mean())
    centered = x - observed
    per = int(np.ceil(n / block))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n - block + 1, size=(draws, per))[:, :, None] + np.arange(block)[None, None, :]
    means = centered[starts].reshape(draws, per * block)[:, :n].mean(axis=1)
    return float((means >= observed).mean())

C_GRID=(0.1,1.0,10.0)
INNER_MONTHS=36


def _logloss(p,y):
    p=np.clip(p,1e-6,1-1e-6)
    return float(-np.mean(y*np.log(p)+(1-y)*np.log(1-p)))


def _auc(p,y):
    pos=p[y==1];neg=p[y==0]
    if not len(pos) or not len(neg):return None
    order=np.argsort(np.concatenate([pos,neg]),kind='mergesort')
    ranks=np.empty(len(order));ranks[order]=np.arange(1,len(order)+1)
    # ties share the average rank
    allv=np.concatenate([pos,neg])
    for v in np.unique(allv):
        idx=np.where(allv==v)[0]
        if len(idx)>1:ranks[idx]=ranks[idx].mean()
    return float((ranks[:len(pos)].sum()-len(pos)*(len(pos)+1)/2)/(len(pos)*len(neg)))


def calibration_table(p,y,bins=10):
    """Reliability bins (predicted vs observed) and expected calibration error."""
    p=np.asarray(p);y=np.asarray(y);edges=np.linspace(0,1,bins+1);rows=[];ece=0.
    for i in range(bins):
        m=(p>=edges[i])&((p<edges[i+1]) if i<bins-1 else (p<=edges[i+1]))
        if m.sum():
            rows.append({'bin':i,'from':float(edges[i]),'to':float(edges[i+1]),'n':int(m.sum()),
                         'predicted':float(p[m].mean()),'observed':float(y[m].mean())})
            ece+=m.sum()/len(p)*abs(p[m].mean()-y[m].mean())
    return {'bins':rows,'ece':float(ece)}


def block_bootstrap_ci(gains,level=.9,draws=DRAWS,block=BLOCK,seed=1):
    """Moving-block bootstrap interval for the mean paired gain (dependent observations)."""
    x=np.asarray(gains,dtype=float);n=len(x)
    if n<block*2:return None
    per=int(np.ceil(n/block));rng=np.random.default_rng(seed)
    starts=rng.integers(0,n-block+1,size=(draws,per))[:,:,None]+np.arange(block)[None,None,:]
    means=x[starts].reshape(draws,per*block)[:,:n].mean(axis=1)
    lo,hi=np.quantile(means,[(1-level)/2,1-(1-level)/2])
    return [float(lo),float(hi)]


def _fit_logistic(x,y,months,known_after,gap_fn):
    """Nested choice of the L2 strength on the training sample only: the last INNER_MONTHS months are
    a purged inner validation block (training labels in the gap are dropped), then refit on all of it."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    chosen=1.0
    n=len(y)
    split=n-INNER_MONTHS
    inner_train=split-known_after
    if inner_train>=96 and min((y[:inner_train]==v).sum() for v in (0,1))>=10 and len(set(y[split:]))>1:
        best=None
        for c in C_GRID:
            m=make_pipeline(StandardScaler(),LogisticRegression(C=c,max_iter=300)).fit(x[:inner_train],y[:inner_train])
            loss=float(np.mean((m.predict_proba(x[split:])[:,1]-y[split:])**2))
            if best is None or loss<best[0]-1e-12:best=(loss,c)
        chosen=best[1]
    model=make_pipeline(StandardScaler(),LogisticRegression(C=chosen,max_iter=300)).fit(x,y)
    return model,chosen


def evaluate(task,base,candidate,targets,origin,details=False):
    from api.ml.engine import cutoff
    months=sorted(set(candidate).intersection(targets,*(set(base[k]) for k in task.features)))
    month_number=lambda m:int(m[:4])*12+int(m[5:])
    months=[m for m in months if month_number(m)+task.known_after<month_number(origin) and targets[m] in (0,1)]
    rows=[(m,[base[k][m] for k in task.features]+[candidate[m]],targets[m]) for m in months]
    rows=[r for r in rows if np.isfinite(r[1]).all()]
    gains=[];dates=[];pb=[];pc=[];pr=[];ys=[];chosen=[]
    for year in sorted({int(r[0][:4]) for r in rows}):
        tr=[r for r in rows if r[0]<cutoff(year,task.known_after)]
        te=[r for r in rows if r[0][:4]==str(year)]
        if len(tr)<120 or min(sum(r[2]==v for r in tr) for v in (0,1))<10:continue
        x=np.array([r[1] for r in tr]);y=np.array([r[2] for r in tr]);xt=np.array([r[1] for r in te]);yt=np.array([r[2] for r in te])
        predictions=[]
        for columns in (slice(None,-1),slice(None)):
            model,c=_fit_logistic(x[:,columns],y,[r[0] for r in tr],task.known_after,None)
            chosen.append(c)
            predictions.append(model.predict_proba(xt[:,columns])[:,1])
        gains.extend(((predictions[0]-yt)**2-(predictions[1]-yt)**2).tolist());dates.extend(r[0] for r in te)
        pb.extend(predictions[0].tolist());pc.extend(predictions[1].tolist());pr.extend([float(y.mean())]*len(yt));ys.extend(yt.tolist())
    if len(gains)<96:return {'status':'insufficient evidence','evaluation_months':len(gains),'p_value':None}
    # Reserved recent segment is reported separately; repeated scans are not a pristine holdout.
    discovery=float(np.mean(gains[:-48]));recent=float(np.mean(gains[-48:]))
    pb,pc,pr,yv=map(np.asarray,(pb,pc,pr,ys))
    # A base rate has no cross-sectional ranking, so its AUC is not meaningful (only drift across windows).
    metrics={name:{'brier':float(np.mean((p-yv)**2)),'log_loss':_logloss(p,yv),'auc':None if name=='base_rate' else _auc(p,yv)}
             for name,p in (('base_rate',pr),('baseline',pb),('candidate',pc))}
    by_decade={}
    for d,g in zip(dates,gains):by_decade.setdefault(d[:3]+'0s',[]).append(g)
    subgroups={'by_decade':{k:{'n':len(v),'mean_gain':float(np.mean(v))} for k,v in sorted(by_decade.items())},
               'by_outcome':{str(c):{'n':int((yv==c).sum()),'mean_gain':float(np.mean(np.asarray(gains)[yv==c])) if (yv==c).any() else None} for c in (0,1)}}
    out={'discovery_gain':discovery,'recent_48m_gain':recent,'evaluation_months':len(gains),
         'p_value':block_bootstrap_p(gains),'gain_ci90':block_bootstrap_ci(gains),'from':dates[0],'to':dates[-1],
         'metrics':metrics,'positives':int(yv.sum()),'calibration':calibration_table(pc,yv),'subgroups':subgroups,
         'regularization':{'grid':list(C_GRID),'chosen_counts':{str(c):chosen.count(c) for c in C_GRID},'inner_months':INNER_MONTHS}}
    if details:
        out['series']={'months':dates,'gain':[float(g) for g in gains],'baseline':pb.tolist(),'candidate':pc.tolist(),'outcome':yv.tolist()}
    return out


def model_comparison(task,base,candidate,targets,origin):
    """Matched-row comparison of model classes and the factor ablation: base rate, logistic and shallow
    gradient boosting, each with and without the factor, on identical origins and training windows."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    from api.ml.engine import cutoff
    month_number=lambda m:int(m[:4])*12+int(m[5:])
    months=sorted(set(candidate).intersection(targets,*(set(base[k]) for k in task.features)))
    months=[m for m in months if month_number(m)+task.known_after<month_number(origin) and targets[m] in (0,1)]
    rows=[(m,[base[k][m] for k in task.features]+[candidate[m]],targets[m]) for m in months]
    rows=[r for r in rows if np.isfinite(r[1]).all()]
    preds={k:[] for k in ('base_rate','logistic','logistic_factor','tree','tree_factor')};ys=[]
    for year in sorted({int(r[0][:4]) for r in rows}):
        tr=[r for r in rows if r[0]<cutoff(year,task.known_after)];te=[r for r in rows if r[0][:4]==str(year)]
        if len(tr)<120 or min(sum(r[2]==v for r in tr) for v in (0,1))<10:continue
        x=np.array([r[1] for r in tr]);y=np.array([r[2] for r in tr]);xt=np.array([r[1] for r in te]);yt=np.array([r[2] for r in te])
        preds['base_rate'].extend([float(y.mean())]*len(yt))
        for key,cols in (('logistic',slice(None,-1)),('logistic_factor',slice(None))):
            m,_=_fit_logistic(x[:,cols],y,None,task.known_after,None);preds[key].extend(m.predict_proba(xt[:,cols])[:,1].tolist())
        for key,cols in (('tree',slice(None,-1)),('tree_factor',slice(None))):
            m=HistGradientBoostingClassifier(max_depth=2,max_iter=80,learning_rate=.05,random_state=0).fit(x[:,cols],y)
            preds[key].extend(m.predict_proba(xt[:,cols])[:,1].tolist())
        ys.extend(yt.tolist())
    if len(ys)<96:return {'available':False,'reason':'insufficient matched evaluation months','months':len(ys)}
    yv=np.asarray(ys)
    return {'available':True,'months':len(ys),
            'models':{k:{'brier':float(np.mean((np.asarray(v)-yv)**2)),'log_loss':_logloss(np.asarray(v),yv),'auc':None if k=='base_rate' else _auc(np.asarray(v),yv)} for k,v in preds.items()},
            'note':'Identical origins, training windows and information sets for every model; the factor is the only difference within each class.'}


def decide(result,searched,factor,alpha=0.05):
    """Turn raw paired evidence into a status, charging the search that produced it.

    The best of many screened ideas is upward biased, so the bootstrap p-value is corrected for the
    whole family searched for this task — including earlier monthly batches of the same idea space.
    """
    if 'status' in result:return {'factor':factor,**result}
    p=result.get('p_value')
    adjusted=None if p is None else min(1.,p*max(1,searched))
    out={'factor':factor,**result,'trials_searched':searched,'adjusted_p':adjusted}
    if result['discovery_gain']<=0 or result['recent_48m_gain']<=0:out['status']='not supported'
    elif adjusted is None:out['status']='insufficient evidence'
    elif adjusted>alpha:out['status']='not supported after multiplicity control'
    else:out['status']='needs prospective validation'
    return out


def evaluate_batch(payload):
    """Only numeric snapshots and task metadata enter this evaluator; no provider calls."""
    from types import SimpleNamespace
    task=SimpleNamespace(**payload['task'])
    searched=int(payload.get('prior_trials',0))+len(payload['candidates'])
    results=[]
    for candidate in payload['candidates']:
        try:
            result=evaluate(task,payload['base'],candidate['values'],payload['targets'],payload['origin'])
        except Exception as exc:result={'status':'evaluation failed','reason':type(exc).__name__}
        results.append(decide(result,searched,candidate['factor']))
    # Model-class comparison is costly, so it runs for at most three candidates whose earlier and recent
    # gains are both positive (the only ones that could matter), on the same matched rows.
    values={c['factor']:c['values'] for c in payload['candidates']}
    for r in sorted([r for r in results if (r.get('discovery_gain') or 0)>0 and (r.get('recent_48m_gain') or 0)>0],
                    key=lambda r:r.get('p_value') if r.get('p_value') is not None else 1)[:3]:
        try:r['model_comparison']=model_comparison(task,payload['base'],values[r['factor']],payload['targets'],payload['origin'])
        except Exception as exc:r['model_comparison']={'available':False,'reason':type(exc).__name__}
    return {'protocol':PROTOCOL,'results':results,'searched':searched}


def isolated_evaluate(payload,timeout=300):
    import json,os,subprocess,sys
    from api.ml import research_ledger as L
    snapshot=L.snapshot(payload)
    result=subprocess.run([sys.executable,'-m','api.ml.factor_evaluation',str(L.ROOT/'snapshots'/(snapshot+'.json')),snapshot],
        capture_output=True,text=True,timeout=timeout,env={**os.environ,'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'})
    if result.returncode:raise RuntimeError('Independent evaluator failed: '+(result.stderr or '').strip().splitlines()[-1][:200] if result.stderr else 'Independent evaluator failed')
    response=json.loads(result.stdout.splitlines()[-1])
    if response.get('protocol')!=PROTOCOL:raise ValueError('Evaluator protocol mismatch')
    return response


if __name__=='__main__':
    import hashlib,json,sys
    from pathlib import Path
    path=Path(sys.argv[1]);body=path.read_bytes()
    if hashlib.sha256(body).hexdigest()!=sys.argv[2]:raise ValueError('Evaluation snapshot integrity failure')
    print(json.dumps(evaluate_batch(json.loads(body)),allow_nan=False))
