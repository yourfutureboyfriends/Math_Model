"""Scoped China release surveillance, exposure research and point-in-time analytics."""
import calendar
import json
import math
import uuid
from datetime import date, datetime, timezone
from urllib.parse import urlparse
from api.workflows import store, evidence, workbench


def valid_url(value):
    p=urlparse(value)
    if p.scheme not in ('http','https') or not p.hostname or p.username:raise ValueError('Provide an HTTP(S) evidence source URL')
    return value


def release_items(data):
    for report in data.get('aviation',{}).get('reports',[]):
        if report.get('status')=='available':
            yield 'caac',report['period_end'],{'metrics':{r['id']:r for r in report['values']},'source':'CAAC','source_url':report['url'],
                'attachment_url':report.get('attachment'),'sha256':report.get('sha256'),'published_at':report.get('published_at'),
                'retained':bool(data['aviation'].get('retained')),'source_captured_at':data['aviation'].get('captured_at')}
    sea=data.get('maritime',{})
    if sea.get('status')=='available':
        yield 'mot',sea['period_end'],{'metrics':{r['id']:r for r in sea['ports']},'source':'Ministry of Transport','source_url':sea['url'],
            'attachment_url':sea.get('attachment'),'sha256':sea.get('sha256'),'published_at':sea.get('published_at'),
            'retained':bool(sea.get('retained')),'source_captured_at':sea.get('captured_at')}


def capture(fund,owner,data):
    current={r['id']:r for r in store.records(fund,owner)};saved=[]
    known={source:any(r['payload'].get('kind')=='china_release' and r['payload'].get('payload',{}).get('dataset')==source for r in current.values()) for source in ('caac','mot')}
    latest={source:max((r['payload']['payload']['period_end'] for r in current.values() if r['payload'].get('kind')=='china_release' and r['payload']['payload'].get('dataset')==source),default='') for source in ('caac','mot')}
    for source,period,body in sorted(release_items(data),key=lambda x:(x[0],x[1])):
        rid=f'china:{source}:{period}';prior=current.get(rid);old=(prior or {}).get('payload',{}).get('payload',{})
        changed=old.get('metrics')!=body['metrics'];attachment_changed=old.get('sha256')!=body.get('sha256')
        if prior and not changed and not attachment_changed:continue
        kind='baseline' if not known[source] else 'revision' if prior and changed else 'attachment_changed' if prior else 'new_period' if period>latest[source] else 'historical_capture'
        # A retained snapshot is a useful capture, never a claim of a newly verified release.
        if not prior and body['retained']:kind='retained_baseline'
        changes=[]
        for key,value in body['metrics'].items():
            before=old.get('metrics',{}).get(key)
            if before is not None and before!=value:changes.append({'metric':key,'before':before,'after':value})
        payload={'symbol':'CHINA','kind':'china_release','payload':{**body,'dataset':source,'as_of':period,'period_end':period,'units':'explicit per metric',
                 'value_type':'official published statistics','changes':changes,'change_type':kind}}
        row=store.put(fund,owner,rid,'observation',payload,(prior or {}).get('version',0),
            event={'kind':'china_transport','symbol':'CHINA','record_id':rid,'summary':f'{source.upper()} {period}: '+kind.replace('_',' '),'change_type':kind,'changes':changes,'version':(prior or {}).get('version',0)+1,'period_end':period})
        saved.append({'id':rid,'version':row['version'],'change_type':kind})
    registry=data.get('_terms_registry')
    if registry:
        rid='china:terms';prior=current.get(rid)
        if not prior or prior['payload'].get('payload')!=registry:
            store.put(fund,owner,rid,'observation',{'symbol':'CHINA','kind':'china_terms','payload':registry},(prior or {}).get('version',0))
    return {'saved':saved,'note':'First capture establishes a baseline. Revisions compare the same reporting period; retained data does not establish a new release. Known-at time is server receipt, not a backdated publication claim.'}


def snapshots(fund,owner):
    return [r for r in store.records(fund,owner) if r['payload'].get('kind')=='china_release']


def aligned(rows):
    months={}
    for row in rows:
        p=row['payload']['payload'];period=p['period_end'];m=months.setdefault(period,{'period_end':period,'caac':None,'mot':None})
        m[p['dataset']]={'metrics':p['metrics'],'known_at':row.get('server_received_at') or row.get('updated_at'),'version':row['version'],'record_id':row['id'],'retained':p.get('retained',False)}
    return sorted(months.values(),key=lambda r:r['period_end'])


def jan_feb(months):
    by_period={r['period_end'][:7]:r for r in months};years=sorted({int(k[:4]) for k in by_period});out=[]
    for year in years:
        a=by_period.get(f'{year}-01',{}).get('caac');b=by_period.get(f'{year}-02',{}).get('caac')
        value=a['metrics'].get('air_cargo',{}).get('monthly')+b['metrics'].get('air_cargo',{}).get('monthly') if a and b and a['metrics'].get('air_cargo',{}).get('monthly') is not None and b['metrics'].get('air_cargo',{}).get('monthly') is not None else None
        previous=next((r['cargo_tonnes'] for r in out if r['year']==year-1),None)
        out.append({'year':year,'cargo_tonnes':value,'yoy_pct':100*(value/previous-1) if value is not None and previous else None,'complete':value is not None})
    return {'rows':out,'note':'Combined January–February carrier cargo reduces holiday month-shift sensitivity. This is not a seasonally adjusted series or a matched-holiday-day comparison. Both monthly observations are required; no interpolation.'}


def first_vintage(fund,owner):
    with store.connect() as c:
        records=c.execute("SELECT v.* FROM workflow_versions v WHERE fund=? AND owner=? AND id LIKE 'china:caac:%' ORDER BY recorded_at,version",(fund,owner))
        seen=set();out=[]
        for r in records:
            payload=json.loads(r['payload']);p=payload.get('payload',{})
            if payload.get('kind')!='china_release' or p.get('period_end') in seen:continue
            seen.add(p['period_end']);metric=p.get('metrics',{}).get('air_cargo',{})
            if metric.get('monthly') is not None:out.append({'period_end':p['period_end'],'known_at':r['recorded_at'],'value':metric['monthly']})
        return out


def validate_nowcast(rows):
    """Expanding AR(1) versus persistence, with actual availability and no revised inputs."""
    import numpy as np
    def next_month(end):
        day=date.fromisoformat(end);year=day.year+(day.month==12);month=day.month%12+1
        return date(year,month,calendar.monthrange(year,month)[1]).isoformat()
    observations={r['period_end']:r for r in rows if isinstance(r.get('value'),(int,float)) and not isinstance(r['value'],bool) and math.isfinite(r['value']) and r['value']>=0}
    pairs=[]
    for period,row in sorted(observations.items()):
        target=observations.get(next_month(period));decision=row['known_at']
        if target is None:continue
        # The forecast must exist before the target month ends and before its value is captured.
        if decision[:10]>target['period_end'] or decision>=target['known_at']:continue
        pairs.append({'decision':decision,'x':row['value'],'y':target['value'],'actual_known_at':target['known_at'],'target':target['period_end']})
    predictions=[]
    for test in pairs:
        train=[r for r in pairs if r['target']<test['target'] and r['actual_known_at']<test['decision']]
        if len(train)<36:continue
        x=np.array([r['x'] for r in train]);y=np.array([r['y'] for r in train]);scale=max(float(x.std()),1.0);mean=float(x.mean())
        coef=np.linalg.lstsq(np.column_stack([np.ones(len(x)),(x-mean)/scale]),y,rcond=None)[0]
        predicted=max(0.0,float(coef[0]+coef[1]*(test['x']-mean)/scale))
        predictions.append({'period_end':test['target'],'decision_at':test['decision'],'forecast':predicted,'baseline':test['x'],'actual':test['y']})
    errors=[abs(r['forecast']-r['actual']) for r in predictions];base=[abs(r['baseline']-r['actual']) for r in predictions]
    mae=sum(errors)/len(errors) if errors else None;baseline=sum(base)/len(base) if base else None
    qualified=len(predictions)>=12 and mae is not None and baseline is not None and mae<baseline
    return {'status':'validated improvement' if qualified else 'insufficient history' if len(predictions)<12 else 'does not beat baseline',
            'captured_months':len(observations),'eligible_pairs':len(pairs),'test_months':len(predictions),'minimum_training_pairs':36,'minimum_test_months':12,
            'mae_tonnes':mae,'baseline_mae_tonnes':baseline,'skill':1-mae/baseline if baseline and mae is not None else None,
            'empirical_absolute_error_p80':float(np.quantile(errors,.8)) if len(errors)>=12 else None,'predictions':predictions,
            'note':'Research validation only. First captured vintages and availability dates are used; backfilled reports cannot create historical forecasts. Expanding AR(1), one-month persistence baseline. No current forecast is published without a separately reviewed model deployment. Error quantiles do not guarantee future coverage.'}


def exposure(fund,owner,body):
    valid_url(body['source_url']);as_of=date.fromisoformat(body['effective_date'])
    if as_of>date.today():raise ValueError('Effective date must not be in the future')
    if body.get('case_id'):
        case=workbench.record_at_version(fund,owner,body['case_id'])
        if case['payload'].get('kind')!='investment_case' or case['payload'].get('symbol','').upper()!=body['symbol'].upper():raise ValueError('Choose a case for this company in the same account/fund')
    ref=body.get('release_id');pinned=None
    if ref:
        row=workbench.record_at_version(fund,owner,ref)
        if row['payload'].get('kind')!='china_release':raise ValueError('Choose a captured China release')
        pinned={'id':row['id'],'version':row['version'],'sha256':evidence.digest(row['payload'])}
    if body['basis']=='qualitative' and body.get('share') is not None:raise ValueError('A qualitative link cannot claim a numeric exposure share')
    if body['basis']!='qualitative' and body.get('share') is None:raise ValueError('A numeric exposure basis requires a documented share')
    rid='china-link:'+str(uuid.uuid4())
    return store.put(fund,owner,rid,'observation',{'symbol':body['symbol'].upper(),'kind':'china_exposure','payload':{**body,'source':'User-reviewed disclosure link','value_type':'user research assertion','pinned_release':pinned,
        'note':'Source and exposure estimate supplied by the user; not independently verified, a causal claim or trade approval.'}})


def state(fund,owner):
    rows=snapshots(fund,owner);months=aligned(rows);exposures=[r for r in store.records(fund,owner) if r['payload'].get('kind')=='china_exposure']
    archive=[]
    from api.marketdata import china_archive
    for r in rows[:100]:
        p=r['payload']['payload']
        try:china_archive.read(p.get('sha256'));available=True
        except ValueError:available=False
        archive.append({'id':r['id'],'version':r['version'],'period_end':p['period_end'],'source':p['source'],'sha256':p.get('sha256'),'raw_available':available,'retained':p.get('retained',False)})
    events=[e for e in store.inbox(fund,owner) if e['payload'].get('kind')=='china_transport']
    cases=workbench.cases(fund,owner)
    for event in events:
        dataset=event['payload'].get('record_id','').split(':')[1:2]
        linked={r['payload']['payload'].get('case_id') for r in exposures if r['payload']['payload'].get('pinned_release',{} ) and r['payload']['payload']['pinned_release']['id'].split(':')[1:2]==dataset}
        event['related_cases']=[{'id':r['id'],'title':r['payload']['title'],'symbol':r['payload']['symbol']} for r in cases if r['id'] in linked]
    return {'months':months,'archive':archive,'jan_feb':jan_feb(months),'validation':validate_nowcast(first_vintage(fund,owner)),
            'events':events,'exposures':exposures,
            'cases':[{'id':r['id'],'symbol':r['payload']['symbol'],'title':r['payload']['title']} for r in workbench.cases(fund,owner)],
            'note':'Account and fund scoped. Capture official releases to establish a baseline; future captures identify revisions. Latest captured values are shown, with exact versions retained.'}
