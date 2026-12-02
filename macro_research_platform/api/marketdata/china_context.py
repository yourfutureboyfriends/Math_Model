"""Read-only China context: official PMI, attributed news discovery and source terms."""
import calendar
import re
import threading
import time
from datetime import date, datetime, timezone
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
from bs4 import BeautifulSoup
from api.marketdata.core import _cached, Upstream
from api.marketdata import china_transport as C

NBS='https://www.stats.gov.cn/english/PressRelease/'
_news_lock=threading.Lock()
_news_last=0.0


def parse_pmi(body):
    soup=BeautifulSoup(body,'html.parser');out=[]
    for table in soup.find_all('table'):
        header=re.sub(r'\s+','',table.get_text())
        if not all(x in header for x in ['PMI','Production','Employment']):continue
        year=None
        for row in table.select('tr'):
            cells=[re.sub(r'\s+',' ',c.get_text(' ',strip=True)).strip() for c in row.find_all(['td','th'],recursive=False)]
            if len(cells)<7:continue
            stamp=re.search(r'(?:(20\d{2})\s*[-–]?\s*)?('+'|'.join(calendar.month_name[1:])+')',cells[0],re.I)
            if not stamp:continue
            if stamp[1]:year=int(stamp[1])
            if year is None:continue
            month=next(i for i,n in enumerate(calendar.month_name) if n.lower()==stamp[2].lower())
            vals=[C.number(x.replace('%','')) for x in cells[1:7]]
            if any(v is None or not 0<=v<=100 for v in vals):continue
            end=date(year,month,calendar.monthrange(year,month)[1])
            if end>date.today():continue
            out.append({'period_end':end.isoformat(),'pmi':vals[0],'production':vals[1],'new_orders':vals[2],
                        'inventory':vals[3],'employment':vals[4],'supplier_delivery':vals[5]})
        if out:break
    if not out:raise ValueError('NBS manufacturing PMI table could not be verified')
    return sorted({r['period_end']:r for r in out}.values(),key=lambda r:r['period_end'])


def pmi():
    def build():
        candidates=[]
        for title,url in C.links(C.fetch(NBS),NBS):
            if 'Purchasing Managers' not in title:continue
            m=re.search(r'for\s+([A-Za-z]+)\s+(20\d{2})',title)
            if not m:continue
            month=next((i for i,n in enumerate(calendar.month_name) if n.lower()==m[1].lower()),0)
            if month and date(int(m[2]),month,1)<=date.today():candidates.append((int(m[2]),month,url))
        if not candidates:raise Upstream('No dated NBS PMI release discovered')
        _,_,url=max(candidates);body=C.fetch(url)
        text=BeautifulSoup(body,'html.parser').get_text(' ',strip=True)
        pub=re.search(r'20\d{2}-\d{2}-\d{2}\s+\d{2}:\d{2}',text)
        return {'source':'NBS China manufacturing PMI','source_url':url,'published_at':pub[0] if pub else None,
                'retrieved_at':datetime.now(timezone.utc).isoformat(),'rows':parse_pmi(body),'units':'Diffusion index, seasonally adjusted; 50 is the expansion/contraction threshold.',
                'note':'Historical rows are the vintage printed in this release, not the values known in those historical months. Do not use them as historical forecast inputs without dated captures.'}
    return _cached('china:pmi:v1',21600,build)


def canonical_url(url):
    p=urlparse(url)
    if p.scheme not in ('https','http') or not p.hostname or p.username:return None
    query=[(k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid')]
    return urlunparse((p.scheme,p.netloc.lower(),p.path.rstrip('/'),'',urlencode(sorted(query)),''))


def news_rows(items):
    seen=set();out=[]
    for row in items[:100]:
        url=canonical_url(str(row.get('url') or ''));title=str(row.get('title') or '').strip()[:500]
        fingerprint=re.sub(r'\W+','',title).casefold()
        if not url or not title or url in seen or fingerprint in seen:continue
        seen.update((url,fingerprint))
        stamp=str(row.get('seendate') or '')
        try:indexed=datetime.strptime(stamp,'%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).isoformat()
        except ValueError:indexed=None
        out.append({'url':url,'title':title,'domain':urlparse(url).hostname,'language':row.get('language'),
                    'indexed_at':indexed,'status':'Reported; operational impact unverified'})
    return sorted(out,key=lambda r:r['indexed_at'] or '',reverse=True)[:30]


GDELT_TIMEOUT=(40,30)        # (connect incl. TLS handshake, read) seconds


def news(language):
    if language not in ('english','chinese'):raise ValueError('Unsupported news language')
    def build():
        import requests
        global _news_last
        with _news_lock:
            pause=6-(time.monotonic()-_news_last)
            if pause>0:time.sleep(pause)
            _news_last=time.monotonic()
        query='(China OR Shanghai OR Ningbo OR Shenzhen OR Zhengzhou OR Ezhou) (port OR airport OR cargo) (closure OR disruption OR delay OR typhoon) sourcelang:'+language
        # GDELT's TLS handshake took 13-31 s on 2 Dec 2026 (it counts against the connect timeout): with 5 s the
        # request almost never completed. The cache serves the last copy while this runs (§109).
        response=requests.get('https://api.gdeltproject.org/api/v2/doc/doc',params={'query':query,'mode':'ArtList','format':'json','maxrecords':30,'sort':'DateDesc','timespan':'7d'},timeout=GDELT_TIMEOUT)
        response.raise_for_status()
        if len(response.content)>2_000_000:raise Upstream('News response exceeded limit')
        payload=response.json()
        if not isinstance(payload,dict) or not isinstance(payload.get('articles',[]),list):raise Upstream('News response schema unavailable')
        return {'source':'GDELT DOC 2.0','source_url':'https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/amp/',
                'language':language,'retrieved_at':datetime.now(timezone.utc).isoformat(),'articles':news_rows(payload.get('articles',[])),
                'note':'News discovery over the last seven days; English query searches GDELT translations, filtered by original source language. Indexed time is not event time. Results are reports, not confirmed closures; same-title syndicated items are deduplicated.'}
    return _cached('china:news:'+language,900,build)


def registry():
    return {'reviewed_at':'2026-11-12','sources':[
        {'id':'caac','name':'CAAC','url':C.CAAC,'use':'Public official releases; redistribution rights not independently established','clock':'Monthly reporting period, publication and server capture are separate','refresh_minutes':30},
        {'id':'mot','name':'Ministry of Transport','url':C.MOT,'use':'Public official releases; redistribution rights not independently established','clock':'Year-to-date cargo/container throughput','refresh_minutes':30},
        {'id':'nbs','name':'NBS','url':NBS,'use':'Public official PMI releases; retain attribution','clock':'Published vintage of seasonally adjusted monthly index','refresh_minutes':360},
        {'id':'adsblol','name':'adsb.lol','url':'https://api.adsb.lol/docs','use':'ODbL; contact provider for production use; no paid access activated','clock':'Per-position timestamps; incomplete receiver coverage','refresh_minutes':1},
        {'id':'adsbfi','name':'adsb.fi','url':'https://github.com/adsbfi/opendata/blob/main/README.md','use':'Personal/non-commercial unless agreed with operator; existing connector','clock':'Provider snapshot minus position age; one request/second shared rate gate','refresh_minutes':None},
        {'id':'gdelt','name':'GDELT','url':'https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/amp/','use':'Discovery metadata; original publisher rights still apply','clock':'Indexing timestamp, not verified event time','refresh_minutes':15},
    ],'note':'Source terms are a dated review, not a licence grant. Configuration and successful fresh observations are separate states.'}
