from api.marketdata import airtraffic as A

def test_position_age_is_not_message_age():
    assert A._ac({'seen':0,'lat':1,'lon':2})['seen_s'] is None
    assert A._position_fix({'seen_s':5},1000,1100)==995
    assert A._position_fix({'seen_s':5},1000,1200) is None
    assert A._position_fix({'seen_s':float('nan')},1000,1000) is None
    assert A._position_fix({'seen_s':True},1000,1000) is None

def test_provider_millisecond_clock_and_future_rejection():
    now=1800000000
    assert A._position_fix({'seen_s':10},now*1000,now)==now-10
    assert A._position_fix({'seen_s':0},now+100,now) is None

def test_baltic_fallback_uses_external_clock_and_requested_bounds(monkeypatch):
    from api.marketdata import tracking as T
    import requests
    now=1800000000
    monkeypatch.setattr(T,'time_now',lambda:now)
    features=[]
    for ident,lon,stamp in [(1,20,(now-10)*1000),(2,25,(now-10)*1000),(3,20,(now-4000)*1000),(4,20,None)]:
        features.append({'geometry':{'coordinates':[lon,60]},'properties':{'mmsi':ident,'timestamp':20,'timestampExternal':stamp}})
    class Response:
        def raise_for_status(self):pass
        def json(self):return {'features':features}
    monkeypatch.setattr(requests,'get',lambda *a,**k:Response())
    result=T._digitraffic((59,19,61,21))
    assert [r['mmsi'] for r in result['vessels']]==[1]
    assert result['vessels'][0]['position_time']==now-10
