"""Lunar-New-Year-relative PortWatch comparisons; missing dates never become zero."""
import time
from collections import defaultdict
from datetime import date,timedelta
from api.marketdata.core import _cached,Upstream
from api.marketdata.tracker_quality import finite
from api.marketdata.edge import PW,_get

CALENDAR={2025:{'date':'2025-01-29','source':'https://www.labour.gov.hk/eng/news/latest_holidays2025.htm'},
          2026:{'date':'2026-02-17','source':'https://www.labour.gov.hk/eng/news/latest_holidays2026.htm'}}
PORTS=['Shanghai','Ningbo-Zhoushan','Shenzhen','Guangzhou','Qingdao','Tianjin']


def compare(rows,partial=False,year=2026,window=21):
    if year not in CALENDAR or year-1 not in CALENDAR:raise ValueError('No verified Lunar New Year date for both years')
    anchors=[date.fromisoformat(CALENDAR[y]['date']) for y in (year-1,year)]
    indexed=defaultdict(dict)
    for r in rows:
        name=str(r.get('portname') or '');base=next((p for p in PORTS if name.startswith(p)),None)
        if not base:continue
        try:day=date.fromisoformat(str(r['date'])[:10])
        except (KeyError,ValueError):continue
        if not any(abs((day-a).days)<=window for a in anchors):continue
        values={k:r.get(k) if finite(r.get(k)) and r[k]>=0 else None for k in ('import','export','portcalls')}
        key=(name,day.isoformat());old=indexed[base].get(key)
        if old is not None:values={k:v if old[k]==v else None for k,v in values.items()}
        indexed[base][key]=values
    result=[]
    for base,points in indexed.items():
        cohorts=[{name for name,day in points if abs((date.fromisoformat(day)-anchor).days)<=window} for anchor in anchors]
        common=sorted(cohorts[0]&cohorts[1]);daily=[]
        for offset in range(-window,window+1):
            dates=[(a+timedelta(days=offset)).isoformat() for a in anchors];values=[]
            for day in dates:
                observations=[points.get((name,day)) for name in common]
                complete=bool(common) and all(r is not None and r['import'] is not None and r['export'] is not None for r in observations) and not partial
                values.append(sum(r['import']+r['export'] for r in observations) if complete else None)
            daily.append({'offset_days':offset,'date':dates[1],'prior_date':dates[0],'tonnes':values[1],'prior_tonnes':values[0],
                          'yoy_pct':100*(values[1]/values[0]-1) if values[1] is not None and values[0] is not None and values[0]>0 else None})
        result.append({'port':base,'matched_terminals':len(common),'complete_pairs':sum(r['tonnes'] is not None and r['prior_tonnes'] is not None for r in daily),'days':daily})
    return {'year':year,'prior_year':year-1,'calendar':CALENDAR,'ports':result,'partial':partial,'window_days_each_side':window,
            'source':'IMF PortWatch daily port estimates; Lunar New Year reference dates from Hong Kong Labour Department calendars',
            'note':'Same reported-terminal cohort around Lunar New Year day; no interpolation or missing-as-zero. Modelled import+export tonnes, not customs data. Matched terminal names do not establish identical receiver coverage. First-day reference dates do not describe mainland statutory holiday durations or weekday adjustment.'}


def activity():
    def load():
        conditions=[]
        for entry in CALENDAR.values():
            d=date.fromisoformat(entry['date']);conditions.append(f"(date >= '{d-timedelta(days=21)}' AND date <= '{d+timedelta(days=21)}')")
        names=' OR '.join("portname LIKE '"+p+"%'" for p in PORTS);rows=[];partial=False;deadline=time.monotonic()+45
        for page in range(4):
            remaining=deadline-time.monotonic()
            if remaining<1:partial=True;break
            j=_get(f'{PW}/Daily_Ports_Data/FeatureServer/0/query',params={'f':'json','where':'('+names+') AND ('+' OR '.join(conditions)+')','outFields':'portname,date,import,export,portcalls','orderByFields':'portname,date','resultOffset':page*2000,'resultRecordCount':2000},timeout=min(15,remaining)).json()
            if j.get('error'):raise Upstream('PortWatch holiday comparison unavailable')
            batch=[r.get('attributes',{}) for r in j.get('features',[])];rows+=batch;partial=bool(j.get('exceededTransferLimit'))
            if not partial or not batch:break
        return compare(rows,partial)
    return _cached('china:holiday:2026:v1',21600,load)
