import copy
import json
import calendar
from datetime import date
from pathlib import Path
import pytest
from api.workflows import china_intelligence as I,store
from api.marketdata import china_context as X
from api.tests.test_connected_workflows import database
from api.tests.test_funds import env


def seed():
    return json.loads((Path(__file__).resolve().parents[2]/'data/reference/china_transport_seed.json').read_text())


def test_captures_are_idempotent_scoped_and_revision_aware(database):
    data=seed();data['aviation']['retained']=True
    first=I.capture('f','u',data)
    assert len(first['saved'])==2 and first['saved'][0]['change_type']=='retained_baseline'
    assert I.capture('f','u',data)['saved']==[]
    assert I.state('f','other')['archive']==[] and I.state('other','u')['archive']==[]
    data['aviation']['reports'][0]['values'][1]['monthly']+=100
    changed=I.capture('f','u',data)
    assert changed['saved']==[{'id':'china:caac:2026-09-30','version':2,'change_type':'revision'}]
    history=store.history('f','u','china:caac:2026-09-30')
    assert history[0]['payload']['payload']['changes'][0]['metric']=='air_cargo'
    assert history[1]['payload']['payload']['metrics']['air_cargo']['monthly']==926000
    assert I.first_vintage('f','u')[0]['value']==926000
    data['aviation']['reports'][0]['sha256']='a'*64
    assert I.capture('f','u',data)['saved'][0]['change_type']=='attachment_changed'


def test_exposure_pins_versions_and_connects_same_company_cases(database):
    I.capture('f','u',seed())
    store.put('f','u','case:test','thesis',{'kind':'investment_case','symbol':'TEST','title':'Transport exposure'})
    body={'symbol':'TEST','entity':'Shanghai (coastal)','effective_date':'2026-01-01','basis':'revenue_share','share':.2,'source_url':'https://issuer.example/report','reasoning':'Reviewed source identifies exposure.','case_id':'case:test','release_id':'china:mot:2026-09-30'}
    row=I.exposure('f','u',body)
    assert row['payload']['payload']['pinned_release']['version']==1
    events=I.state('f','u')['events']
    assert any(e['related_cases'][0]['symbol']=='TEST' for e in events if e['related_cases'])
    with pytest.raises(ValueError):I.exposure('f','other',body)
    with pytest.raises(ValueError):I.exposure('f','u',{**body,'symbol':'OTHER'})
    with pytest.raises(ValueError):I.exposure('f','u',{**body,'basis':'qualitative'})
    with pytest.raises(ValueError):I.exposure('f','u',{**body,'source_url':'file:///tmp/private'})


def test_january_february_requires_both_months_and_does_not_interpolate():
    def row(year,month,value):return {'period_end':f'{year}-{month:02d}-28','caac':{'metrics':{'air_cargo':{'monthly':value}}}}
    result=I.jan_feb([row(2024,1,100),row(2024,2,200),row(2025,1,200),row(2025,2,400),row(2026,2,999)])
    assert result['rows'][1]['cargo_tonnes']==600 and result['rows'][1]['yoy_pct']==100
    assert result['rows'][2]['cargo_tonnes'] is None and not result['rows'][2]['complete']


def test_backfilled_reports_do_not_create_historical_forecasts():
    rows=[{'period_end':f'{year}-{month:02d}-{calendar.monthrange(year,month)[1]}','value':100+month,'known_at':'2026-11-12T00:00:00+00:00'} for year in range(2010,2020) for month in range(1,13)]
    r=I.validate_nowcast(rows)
    assert r['status']=='insufficient history' and r['test_months']==0 and r['mae_tonnes'] is None


def test_walk_forward_validation_compares_against_real_persistence_baseline():
    rows=[]
    for i in range(90):
        year=2010+i//12;month=i%12+1;next_year=year+(month==12);next_month=month%12+1
        rows.append({'period_end':f'{year}-{month:02d}-{calendar.monthrange(year,month)[1]}','value':1000+50*i,'known_at':f'{next_year}-{next_month:02d}-10T00:00:00+00:00'})
    report=I.validate_nowcast(rows)
    assert report['test_months']>=12 and report['status']=='validated improvement'
    assert report['baseline_mae_tonnes']==50 and report['mae_tonnes']<.001
    assert report['empirical_absolute_error_p80'] is not None


def test_pmi_rows_and_news_discovery_preserve_dates_and_deduplicate():
    html='<table><tr><th>Date</th><th>PMI</th><th>Production</th><th>New orders</th><th>Inventory</th><th>Employment</th><th>Delivery</th></tr><tr><td>2025-December</td><td>50.1</td><td>51</td><td>49</td><td>48</td><td>47</td><td>50</td></tr><tr><td>2026-January</td><td>49.3</td><td>51</td><td>49</td><td>48</td><td>47</td><td>50</td></tr></table>'
    assert [r['period_end'] for r in X.parse_pmi(html)]==['2025-12-31','2026-01-31']
    articles=[{'url':'https://news.example/a?utm_source=feed','title':'Port report','seendate':'20261101T000000Z','language':'Chinese'}, {'url':'https://news.example/a','title':'Different title'}, {'url':'https://other.example/b','title':'Port report'}, {'url':'javascript:alert(1)','title':'Invalid'}]
    out=X.news_rows(articles)
    assert len(out)==1 and out[0]['url']=='https://news.example/a'
    assert out[0]['indexed_at'].startswith('2026-11-01') and 'unverified' in out[0]['status']


def test_private_archive_routes_and_attachments_enforce_account_scope(env,monkeypatch):
    from api.marketdata import china_transport as C
    monkeypatch.setattr(C,'dashboard',seed)
    c=env('analyst');other=env('pm');prefix='/api/v1/mkt/tracking/china'
    assert c.post(prefix+'/capture').status_code==200
    state=c.get(prefix+'/intelligence');assert state.status_code==200,state.text
    assert len(state.json()['archive'])==2
    assert other.get(prefix+'/intelligence').json()['archive']==[]
    assert c.get(prefix+'/attachment',params={'record_id':'china:caac:2026-09-30','version':1}).content.startswith(b'%PDF')
    assert other.get(prefix+'/attachment',params={'record_id':'china:caac:2026-09-30','version':1}).status_code==422
    c.headers.pop('Authorization')
    assert c.get(prefix+'/intelligence').status_code==401


def test_holiday_offsets_preserve_missing_dates_and_fixed_terminal_cohort():
    from api.marketdata.china_holiday import compare
    rows=[{'portname':'Shanghai A','date':'2025-01-29','import':40,'export':60},
          {'portname':'Shanghai A','date':'2026-02-17','import':80,'export':120},
          {'portname':'Shanghai B','date':'2026-02-17','import':1000,'export':1000}]
    result=compare(rows,window=1)['ports'][0]
    assert result['matched_terminals']==1 and result['complete_pairs']==1
    assert result['days'][1]['yoy_pct']==100 and result['days'][1]['tonnes']==200
    assert result['days'][0]['tonnes'] is None and result['days'][0]['yoy_pct'] is None
    assert all(r['tonnes'] is None for r in compare(rows,partial=True,window=1)['ports'][0]['days'])


def test_backfill_is_not_reported_as_a_new_reporting_period(database):
    data=seed();I.capture('f','u',data)
    older=copy.deepcopy(data);older['aviation']['reports'][0]['period_end']='2026-08-31'
    assert I.capture('f','u',older)['saved'][0]['change_type']=='historical_capture'
