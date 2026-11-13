import io
from types import SimpleNamespace
import pytest
from api.marketdata import china_transport as C

TEXT='''Passenger Volume 10,000 Passengers 6430.0 2.6 59318.6 2.0
Cargo andMail Volume 10,000Tonnes 92.6 5.3 772.1 4.4
Cargo andMail 197.9 4.0 1645.1 3.4
10,000Tonnes
Throughput
AircraftMovements 10,000Movements 101.5 0.3 905.1 -3.5'''


def test_caac_units_periods_and_different_cargo_measures():
    values={r['id']:r for r in C.caac_values(TEXT)}
    assert values['air_cargo']['monthly']==926000
    assert values['airport_cargo']['monthly']==1979000
    assert values['movements']['ytd']==9051000
    assert values['passengers']['monthly_yoy_pct']==2.6
    with pytest.raises(ValueError):C.caac_values('Some unrelated transport statistics 100 200 300 400')


def test_report_discovery_sorts_deduplicates_and_rejects_future_periods():
    html='''<a href="./a.html">Statistics of Key Performance Indicators for China's Civil Aviation Industry in September 2025</a>
    <a href="./b.html">Statistics of Key Performance Indicators for China's Civil Aviation Industry in August 2025</a>
    <a href="./a.html">Statistics of Key Performance Indicators for China's Civil Aviation Industry in September 2025</a>
    <a href="./f.html">Statistics of Key Performance Indicators for China's Civil Aviation Industry in August 2099</a>'''
    assert [r['period_end'] for r in C.releases(html,'aviation')]==['2025-09-30','2025-08-31']
    assert C.releases('<a href="./port.html">2025年1-9月港口货物、集装箱吞吐量</a>','ports')[0]['period_end']=='2025-09-30'


def test_official_fetch_rejects_non_official_and_non_https_urls():
    for url in ['http://www.caac.gov.cn/','https://evil.test/','https://www.caac.gov.cn.evil.test/','https://www.caac.gov.cn:8443/']:
        with pytest.raises(ValueError):C.fetch(url)


def test_mot_uses_published_sheet_and_does_not_sum_subtotals(monkeypatch):
    import openpyxl
    rows=[['货物吞吐量','集装箱吞吐量','万吨','万TEU','累计'],[],[],[],[],[],['全国总计',None,100,2,40,3,5,4],[None,'其中：上 海',10,1,4,2,1,3],[None,'江苏',50,2,20,3,4,5]]
    sheet=SimpleNamespace(sheet_state='visible',iter_rows=lambda **kwargs:iter(rows))
    hidden=SimpleNamespace(sheet_state='hidden',iter_rows=lambda **kwargs:iter([]))
    monkeypatch.setattr(openpyxl,'load_workbook',lambda *a,**k:SimpleNamespace(worksheets=[hidden,sheet],close=lambda:None))
    parsed=C.port_values(b'fixture')
    assert [r['name'] for r in parsed]==['China total','Shanghai']
    assert parsed[0]['cargo_tonnes_ytd']==1000000
    assert parsed[0]['containers_teu_ytd']==50000
    assert parsed[1]['foreign_trade_tonnes_ytd']==40000


def test_free_hub_sample_is_cached_and_rejects_stale_fixes(monkeypatch):
    from api.marketdata import airtraffic as A
    import time
    now=time.time()
    monkeypatch.setattr(C,'_cached',lambda key,ttl,fn:fn())
    monkeypatch.setattr(A,'_adsblol_point',lambda lat,lon:[{'hex':'abc123','lat':lat,'lon':lon,'seen_pos':1,'_position_time':now-1},{'hex':'bad','lat':lat,'lon':lon,'_position_time':now-999}])
    report=C.aircraft('CGO')
    assert len(report['aircraft'])==1 and report['source']=='adsb.lol'
    assert report['aircraft'][0]['position_time']==now-1
    with pytest.raises(Exception):C.aircraft('NOPE')


def test_failure_of_one_source_keeps_other_source_available(monkeypatch):
    monkeypatch.setattr(C,'_cached',lambda key,ttl,fn:fn())
    monkeypatch.setattr(C,'aviation',lambda:(_ for _ in ()).throw(ValueError('format changed')))
    monkeypatch.setattr(C,'ports',lambda:{'status':'available','ports':[]})
    result=C.dashboard()
    assert result['aviation']['status']=='available' and result['aviation']['retained']
    assert result['maritime']['status']=='available'
    assert 'format changed' not in result['aviation']['refresh_error']


from api.tests.test_funds import env


def test_china_routes_keep_free_sources_explicit_and_validate_hubs(env,monkeypatch):
    monkeypatch.setattr(C,'dashboard',lambda:{'source':'official','aviation':{'status':'available'},'maritime':{'status':'available'}})
    c=env('analyst')
    assert c.get('/api/v1/mkt/tracking/china').json()['source']=='official'
    assert c.get('/api/v1/mkt/tracking/china/aircraft',params={'hub':'UNKNOWN'}).status_code==422


def test_coastal_and_inland_ports_keep_distinct_identifiers(monkeypatch):
    import openpyxl
    rows=[['货物吞吐量','集装箱吞吐量','万吨','万TEU','累计'],[],[],[],[],[],['全国总计',None,100,2,40,3,5,4],['1.沿海合计'],[None,'上 海',10,1,4,2,1,3],['2.内河合计'],[None,'上 海',5,1,2,2,1,3]]
    sheet=SimpleNamespace(sheet_state='visible',iter_rows=lambda **kwargs:iter(rows))
    monkeypatch.setattr(openpyxl,'load_workbook',lambda *a,**k:SimpleNamespace(worksheets=[sheet],close=lambda:None))
    parsed=C.port_values(b'fixture')
    assert [r['name'] for r in parsed]==['China total','Shanghai (coastal)','Shanghai (inland)']
    assert len({r['id'] for r in parsed})==3
