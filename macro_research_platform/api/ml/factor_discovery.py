"""Bounded automatic feature research. Results never change served forecasts."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
REPORT=ROOT/'data/processed/factor_discovery.json'


def external_running():
    import fcntl
    from api.ml import research_ledger as L
    path=L.ROOT/'worker.lock'
    if not path.exists():return False
    with path.open('a') as guard:
        try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return True
        fcntl.flock(guard,fcntl.LOCK_UN)
        return False


def status():
    try: report=json.loads(REPORT.read_text())
    except (OSError,ValueError): report={}
    from api.ml.research_ledger import summary
    ledger=summary()
    from api.ml import jobs
    active=[j for j in jobs.list_jobs(20) if j['kind'] in ('factor_discovery','factor_shadow') and j['state'] in ('queued','running')]
    last=next((j for j in jobs.list_jobs(20) if j['kind']=='factor_discovery'),None)
    running=bool(active) or external_running()
    # A run that was started and never settled is reported as interrupted rather than left looking
    # in-flight forever: nothing resumes it, and the previous completed report is still the truth.
    return {**report,'running':running,'jobs':active,'last_job':last,
            'error':(last or {}).get('error') if (last or {}).get('state') in ('failed','interrupted') else None,'ledger':ledger,
            'interrupted_runs':[] if running else ledger['interrupted_runs'],
            'scope':'Exploratory factor screening; no automatic production adoption. Revised history and repeated searches require prospective validation.'}


def generate(series):
    """Calendar-aligned recipes use only present/past already-lagged inputs."""
    import pandas as pd
    out={}
    for name,values in sorted(series.items()):
        if len(values)<180: continue
        s=pd.Series(values,dtype=float)
        s.index=pd.to_datetime(s.index,format='%Y-%m')
        s=s.sort_index().asfreq('MS').replace([np.inf,-np.inf],np.nan)
        prior=s.shift(1).rolling(24,min_periods=24)
        recipes={'change3':s.diff(3),'mean6':s.rolling(6,min_periods=6).mean(),
                 'surprise24':(s-prior.mean())/prior.std().replace(0,np.nan)}
        for op,v in recipes.items():
            key=f'{name}:{op}'
            out[key]={'recipe':op,'sources':[name],'values':{d.strftime('%Y-%m'):float(x) for d,x in v.items() if np.isfinite(x)}}
    # Cross-source combinations of standardized surprises have comparable units.
    names=sorted(k for k in out if k.endswith(':surprise24'))
    for a,b in zip(names,names[1:]):
        av,bv=out[a]['values'],out[b]['values']
        out[a+'*'+b]={'recipe':'surprise interaction','sources':out[a]['sources']+out[b]['sources'],
                       'values':{m:float(np.clip(av[m],-5,5)*np.clip(bv[m],-5,5)) for m in av.keys()&bv.keys()}}
    return out


from api.ml.factor_evaluation import isolated_evaluate


def _note(progress,stage,fraction=None,message=None):
    if progress:progress(stage,fraction,message)


def load_series(discover_batch=None):
    """The research input catalogue: archived core features, lagged context caches and admitted sources."""
    from api.ml import research_inputs
    from api.handlers.macro_inputs import _disk_load
    base=research_inputs.features();series=dict(base)
    # Adapters have already applied their publication lags. No raw quote substitutions.
    for cache in ('ri_ml_context','ri_ml_text','ri_ml_extended'):
        data=(_disk_load(cache) or {}).get('data',{})
        if isinstance(data,dict):
            series.update({cache+'/'+k:v for k,v in data.items() if isinstance(v,dict)})
    if discover_batch:
        from api.ml.source_discovery import discover
        series.update(discover(discover_batch))
    else:
        from api.ml.source_discovery import load
        series.update(load())
    return base,series


def _prior_trials(ledger,task,run_id):
    # Earlier batches of the same task are part of the same search, so they widen the multiplicity
    # correction instead of being forgotten each month. This run's own resumed trials are excluded
    # here because they are counted once in the batch itself.
    return sum(1 for r in ledger.events('evaluation',100000) if r.get('task')==task.name and not r['identity'].startswith(run_id+':'))


def _run(run_id,progress=None):
    from api.ml import research_inputs
    from api.ml.tasks import TASKS
    from api.ml.live import _write
    from api.ml import research_ledger as ledger
    from api.ml.factor_evaluation import PROTOCOL
    from api.ml import data_contracts
    finished=next((r for r in ledger.events('run_finished',1000) if r['identity']==run_id),None)
    if finished:return finished  # an earlier attempt completed; the job only failed to record it
    today=datetime.now(timezone.utc);batch=today.strftime('%Y-%m')
    _note(progress,'loading inputs',0.02,'Reading archived inputs and admitting new sources')
    base,series=load_series(batch)
    _note(progress,'data contracts',0.08,f'Recording versions and receipts for {len(series)} series')
    contracts=data_contracts.record(series,run_id,today)
    input_snapshot=ledger.snapshot(series)
    recipes=generate(series)
    _note(progress,'proposals',0.12,'Requesting bounded hypotheses and recipes (deterministic fallback if the provider fails)')
    from api.ml.factor_research_agent import invent,propose,propose_tasks
    invented=invent(series,batch)
    recipes.update(invented)
    # Rotate deterministic, bounded batches rather than always selecting alphabetically first.
    ranked=sorted(recipes,key=lambda k:hashlib.sha256((batch+k).encode()).hexdigest())
    # Hypotheses are recorded against the catalogue they were drawn from; they annotate a trial and
    # cannot change which factors are tested, how they are scored, or whether one is adopted.
    proposals=propose(recipes,batch)
    task_suggestions=propose_tasks(series,batch)
    ranked=list(dict.fromkeys(list(invented)+[p['factor'] for p in proposals]+ranked))
    results=[];skipped=[]
    tasks=list(TASKS.values())
    for index,task in enumerate(tasks):
        if any(k not in base for k in task.features):continue
        _note(progress,'evaluating',0.15+0.75*index/len(tasks),f'Task {task.name} ({index+1}/{len(tasks)})')
        done={r['factor']:r for r in ledger.events('evaluation',100000) if r['identity'].startswith(run_id+':') and r.get('task')==task.name}
        if done:
            # A retried attempt resumes: these trials are already immutable evidence for this run.
            results.extend(done.values());continue
        try:
            targets=research_inputs.targets(task)
            target_snapshot=ledger.snapshot(targets)
            previous={(r.get('candidate_id'),r.get('values_digest'),r.get('target_snapshot')):r for r in ledger.events('evaluation',100000)
                      if r.get('task')==task.name and r.get('values_digest')}
            selected=[];values_digest={}
            for name in ranked:
                if len(selected)>=BATCH_SIZE:break
                specification=_specification(name,recipes[name],task,PROTOCOL,proposals)
                candidate_id=ledger.digest(specification)
                values_digest[name]=ledger.digest(recipes[name]['values'])
                old=previous.get((candidate_id,values_digest[name],target_snapshot))
                if old:
                    # Identical recipe, inputs and labels were already tested: re-testing adds a trial
                    # to the multiplicity count and no information, so it is skipped and recorded.
                    ledger.append('trial_skipped',run_id+':'+candidate_id,{'run_id':run_id,'task':task.name,'factor':name,
                                  'reason':'duplicate of an earlier trial with identical recipe, inputs and labels','earlier':old['identity']})
                    skipped.append({'task':task.name,'factor':name});continue
                selected.append(name)
            prior=_prior_trials(ledger,task,run_id)
            batch_payload={'task':{'features':task.features,'known_after':task.known_after},'base':{k:base[k] for k in task.features},
                           'targets':targets,'origin':batch,'prior_trials':prior,
                           'candidates':[{'factor':name,'values':recipes[name]['values']} for name in selected]}
            ledger.append('evaluation_requested',run_id+':'+task.name,{'snapshot':ledger.snapshot(batch_payload),'protocol':PROTOCOL,
                          'task':task.name,'input_snapshot':input_snapshot,'target_snapshot':target_snapshot})
            evaluated={r['factor']:r for r in isolated_evaluate(batch_payload)['results']}
            for name in selected:
                recipe=recipes[name]
                specification=_specification(name,recipe,task,PROTOCOL,proposals)
                candidate_id=ledger.digest(specification)
                ledger.append('proposal',run_id+':'+candidate_id,{'run_id':run_id,'candidate_id':candidate_id,
                              'specification':specification,'input_snapshot':input_snapshot,'target_snapshot':target_snapshot})
                try:
                    result={**specification,**evaluated[name]}
                except Exception as exc:
                    result={**specification,'status':'evaluation failed','reason':type(exc).__name__}
                result.update(candidate_id=candidate_id,run_id=run_id,values_digest=values_digest[name],target_snapshot=target_snapshot,
                              contract_digest=contracts['digest'])
                ledger.append('evaluation',run_id+':'+candidate_id,result)
                results.append(result)
                if result['status']=='needs prospective validation':
                    from api.ml.factor_shadow import enroll
                    enroll(candidate_id,specification,task,base,recipe['values'],targets,batch,input_snapshot)
        except Exception as exc:
            if type(exc).__name__=='Cancelled':raise
            result={'task':task.name,'status':'unavailable','reason':type(exc).__name__,'detail':str(exc)[:300]}
            ledger.append('task_failed',run_id+':'+task.name,result)
            results.append(result)
    _note(progress,'shadow cycle',0.92,'Issuing due shadow forecasts and scoring matured outcomes')
    from api.ml.factor_shadow import cycle
    cycle(base,recipes,TASKS)
    report={'run_at':today.isoformat(),'available_sources':len(series),'candidate_universe':len(recipes),
            'tested_factors':len({r.get('factor') for r in results if r.get('factor')}),'results':results,'batch':batch,
            'skipped_duplicates':len(skipped),'task_suggestions':task_suggestions,
            'data_contracts':{'digest':contracts['digest'],'classes':contracts['classes'],'quality_failures':contracts['quality_failures']},
            'input_digest':hashlib.sha256(json.dumps(series,sort_keys=True).encode()).hexdigest(),
            'method':'Annual expanding-window logistic models with an inner purged choice of regularization; train-only scaling, task-specific outcome purge, matched baseline cohorts and a base-rate reference. Last 48 evaluation months reported separately. Bootstrap p-values are Bonferroni-corrected for every trial searched for that task, including earlier batches; exact duplicate trials are skipped and not re-counted. A surviving gain is a screening result, not significance or production approval.'}
    report['run_id']=run_id
    _note(progress,'publishing report',0.97,'Recording the run and publishing the report')
    ledger.append('run_finished',run_id,report)
    _write(REPORT,report)
    return report


BATCH_SIZE=24


def _specification(name,recipe,task,protocol,proposals):
    specification={'factor':name,'task':task.name,'recipe':recipe['recipe'],'sources':recipe['sources'],
                   'features':task.features,'known_after':task.known_after,'protocol':protocol,
                   'target_schema':hashlib.sha256(Path(__file__).with_name('tasks.py').read_bytes()).hexdigest(),
                   'recipe_version':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    hypothesis=next((p for p in proposals if p['factor']==name),None)
    if hypothesis:specification['hypothesis']=hypothesis
    return specification


MODULES=('factor_discovery.py','factor_evaluation.py','factor_shadow.py','factor_research_agent.py',
         'source_discovery.py','research_inputs.py','research_ledger.py','tasks.py','data_contracts.py')


def environment():
    from importlib.metadata import PackageNotFoundError,version
    def library(name):
        try:return version(name)
        except PackageNotFoundError:return 'unknown'
    return {'python':sys.version.split()[0],'platform':sys.platform,
            'libraries':{n:library(n) for n in ('numpy','pandas','scikit-learn','scipy')}}


def code_digests():
    return {name:hashlib.sha256((Path(__file__).with_name(name)).read_bytes()).hexdigest() for name in MODULES}


def git_revision():
    try:
        out=subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,capture_output=True,text=True,timeout=5)
        dirty=subprocess.run(['git','status','--porcelain','--','api/ml'],cwd=ROOT,capture_output=True,text=True,timeout=5)
        return {'commit':out.stdout.strip() or None,'ml_tree_dirty':bool(dirty.stdout.strip()),
                'note':'Uncommitted ML sources are identified by the per-module digests, not the commit.'}
    except Exception:
        return {'commit':None,'ml_tree_dirty':None}


def run(run_id=None,progress=None):
    import uuid
    from api.ml import research_ledger as ledger
    import fcntl
    ledger.ROOT.mkdir(parents=True,exist_ok=True)
    guard=(ledger.ROOT/'worker.lock').open('a')
    try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        guard.close()
        return {'action':'already running'}
    run_id=run_id or uuid.uuid4().hex
    # Every module that can change the result is digested, not just the three obvious ones: a replay
    # is only reproducible if the record names the whole recipe and the environment it ran in.
    from api.ml.factor_evaluation import PROTOCOL,DRAWS,BLOCK
    try:
        ledger.append('run_started',run_id,{'code':code_digests(),'seed':0,'protocol':PROTOCOL,'revision':git_revision(),
            'budget':{'batch_size':BATCH_SIZE,'evaluator_timeout_seconds':300,'bootstrap_draws':DRAWS,'bootstrap_block':BLOCK,
                      'source_admissions_per_batch':3,'agent_proposals':6,'agent_recipes':6},
            'environment':environment()})
    except ValueError:
        fcntl.flock(guard,fcntl.LOCK_UN);guard.close()
        raise ValueError('Code or environment changed between attempts of this run; start a new job instead of resuming')
    try:return _run(run_id,progress)
    except BaseException as exc:
        if not any(r['identity'].split(':')[0]==run_id for r in ledger.events('run_failed',1000)):
            ledger.append('run_failed',run_id,{'reason':type(exc).__name__,'detail':str(exc)[:300]})
        raise
    finally:
        fcntl.flock(guard,fcntl.LOCK_UN)
        guard.close()


def job_discovery(config,progress,job):
    """Durable-job entry point. The job id is the run id, so a retried attempt resumes the same evidence."""
    report=run(job['id'],progress)
    if report.get('action')=='already running':raise RuntimeError('Another research worker holds the research lock')
    statuses={}
    for r in report.get('results',[]):statuses[r.get('status')]=statuses.get(r.get('status'),0)+1
    return {'run_id':report['run_id'],'tested_factors':report.get('tested_factors'),'evaluations':len(report.get('results',[])),
            'statuses':statuses,'skipped_duplicates':report.get('skipped_duplicates',0),
            'enrolled':statuses.get('needs prospective validation',0)}


def job_shadow(config,progress,job):
    from api.ml import research_ledger as ledger
    progress('shadow cycle',0.1,'Issuing due forecasts and scoring matured outcomes')
    before={k:len(ledger.events(k,100000)) for k in ('forecast','outcome','abstention')}
    result=shadow_tick()
    after={k:len(ledger.events(k,100000)) for k in before}
    if result=='locked':raise RuntimeError('Another research worker holds the research lock')
    return {'new':{k:after[k]-before[k] for k in before}}


def shadow_tick():
    from api.ml.tasks import TASKS
    from api.ml.factor_shadow import cycle
    from api.ml import research_ledger as ledger
    base,series=load_series()
    import fcntl
    ledger.ROOT.mkdir(parents=True,exist_ok=True)
    with (ledger.ROOT/'worker.lock').open('a') as guard:
        try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return 'locked'
        recipes=generate(series)
        from api.ml.factor_research_agent import compile_recipe
        for batch in ledger.events('agent_recipes',10000):
            for spec in batch['recipes']:
                try:recipes['agent/'+ledger.digest(spec)[:24]]=compile_recipe(spec,series)
                except ValueError:continue  # a source that is no longer available cannot be compiled
        cycle(base,recipes,TASKS)
        return 'ok'


def request(shadow_only=False,owner='scheduler',source='schedule'):
    """Submit through the durable job queue. Scheduled calls use one idempotency key per slot, so a
    restart or a coalesced trigger never runs the same monthly batch or daily update twice."""
    from api.ml import jobs
    now=datetime.now(timezone.utc)
    kind='factor_shadow' if shadow_only else 'factor_discovery'
    key=None
    if source=='schedule':key=f"{kind}:{now.strftime('%Y-%m-%d' if shadow_only else '%Y-%m')}"
    out=jobs.submit(kind,owner,{},idempotency_key=key,source=source)
    return {'queued':out['created'],'job':out['job'],'reason':out.get('reason')}


if __name__=='__main__':
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    import socket
    socket.setdefaulttimeout(12)
    if '--shadow' in sys.argv:shadow_tick()
    else:run()
