"""Free public China transport releases and explicitly requested receiver samples.

Official quantities never become live map positions. Missing data stays unavailable.
"""
import calendar
import hashlib
import io
import json
import os
import tempfile
from pathlib import Path
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from api.marketdata.core import _cached, NotFound

CAAC = 'https://www.caac.gov.cn/English/Research/Data/KPIS/'
MOT = 'https://www.mot.gov.cn/shuju/tongjishuju/gangkoutuntuliang/'
HOSTS = {'www.caac.gov.cn', 'www.mot.gov.cn', 'xxgk.mot.gov.cn', 'www.stats.gov.cn'}
HUBS = [
    {'id':'PVG','name':'Shanghai Pudong','lat':31.144,'lon':121.808},
    {'id':'CGO','name':'Zhengzhou Xinzheng','lat':34.5265,'lon':113.8492},
    {'id':'EHU','name':'Ezhou Huahu','lat':30.3412,'lon':115.0393},
    {'id':'CAN','name':'Guangzhou Baiyun','lat':23.392,'lon':113.299},
    {'id':'SZX','name':'Shenzhen Baoan','lat':22.639,'lon':113.811},
    {'id':'PEK','name':'Beijing Capital','lat':40.08,'lon':116.584},
    {'id':'HKG','name':'Hong Kong (separate statistical jurisdiction)','lat':22.308,'lon':113.918},
]
PORTS = {'全国总计':'China total','上海':'Shanghai','宁波舟山':'Ningbo-Zhoushan','深圳':'Shenzhen','广州':'Guangzhou',
         '青岛':'Qingdao','天津':'Tianjin','厦门':'Xiamen','大连':'Dalian','营口':'Yingkou','唐山':'Tangshan','日照':'Rizhao'}


def fetch(url):
    import requests
    for _ in range(4):
        parsed=urlparse(url)
        if parsed.scheme!='https' or parsed.hostname not in HOSTS or parsed.port not in (None,443) or parsed.username:
            raise ValueError('Source URL is outside the official allowlist')
        with requests.get(url,timeout=(5,15),stream=True,allow_redirects=False,headers={'User-Agent':'MacroResearch/1.0 (public transport statistics)'}) as response:
            if response.is_redirect:
                url=urljoin(url,response.headers.get('Location',''));continue
            response.raise_for_status()
            chunks=[];size=0
            for chunk in response.iter_content(65536):
                size+=len(chunk)
                if size>10*1024*1024:raise ValueError('Official source exceeds the 10 MB limit')
                chunks.append(chunk)
            return b''.join(chunks)
    raise ValueError('Too many source redirects')


def links(body,base):
    out=[]
    for anchor in BeautifulSoup(body,'html.parser').select('a[href]'):
        url=urljoin(base,anchor['href']);parsed=urlparse(url)
        if parsed.scheme=='http' and parsed.hostname in HOSTS:
            url=parsed._replace(scheme='https').geturl()
        out.append((anchor.get_text(' ',strip=True),url))
    return out


def releases(body,kind):
    found={}
    for title,url in links(body,CAAC if kind=='aviation' else MOT):
        match=re.search(r'Industry in ([A-Za-z]+) (20\d{2})',title) if kind=='aviation' else re.search(r'(20\d{2})年1[-—－](\d{1,2})月港口货物',title)
        if not match:continue
        if kind=='aviation':
            month=next((i for i,name in enumerate(calendar.month_name) if name.lower()==match[1].lower()),0);year=int(match[2])
        else:year,month=int(match[1]),int(match[2])
        if month not in range(1,13):continue
        end=date(year,month,calendar.monthrange(year,month)[1])
        if end>date.today():continue
        found[end.isoformat()]={'period_end':end.isoformat(),'title':title,'url':url}
    return sorted(found.values(),key=lambda r:r['period_end'],reverse=True)


def number(value):
    if isinstance(value,bool):return None
    try:n=float(str(value).replace(',','').strip())
    except (TypeError,ValueError):return None
    return n if math.isfinite(n) else None


def caac_values(text):
    """Extract only exact, labelled rows with four numeric columns and known units."""
    values=[]
    for key,label,unit,mult,pattern in [
        ('passengers','Passengers carried','passengers',10000,r'PassengerVolume10,000Passengers'),
        ('air_cargo','Cargo and mail carried','tonnes',10000,r'CargoandMailVolume10,000Tonnes'),
        ('airport_cargo','Airport cargo and mail throughput','tonnes',10000,r'CargoandMail(?:10,000TonnesThroughput|Throughput10,000Tonnes)'),
        ('movements','Airport aircraft movements','movements',10000,r'AircraftMovements10,000Movements'),
    ]:
        # Some PDF layouts place values before a wrapped unit/label. Handle that layout explicitly.
        # Parse numbers from physical lines, retaining spaces between the columns.
        normal='\n'.join(re.sub(r'(?<=[A-Za-z])\s+(?=[A-Za-z])','',line) for line in text.splitlines())
        match=None
        for line in normal.splitlines():
            if re.search(pattern,re.sub(r'\s+','',line)):
                nums=re.findall(r'[+-]?\d+(?:\.\d+)?', re.sub(r'10,000\s*(?:Passengers|Tonnes|Movements)','',line))
                if len(nums)==4:match=[float(v) for v in nums];break
        if key=='airport_cargo' and match is None:
            m=re.search(r'Cargo\s*and\s*Mail\s+([\d.]+)\s+([+-]?[\d.]+)\s+([\d.]+)\s+([+-]?[\d.]+)\s*\n10,000\s*Tonnes\s*\nThroughput',text)
            if m:match=[float(v) for v in m.groups()]
        if match and all(math.isfinite(v) for v in match) and match[0]>=0 and match[2]>=match[0] and match[1]>=-100 and match[3]>=-100:
            values.append({'id':key,'label':label,'unit':unit,'monthly':round(match[0]*mult,4),'monthly_yoy_pct':match[1],
                           'ytd':round(match[2]*mult,4),'ytd_yoy_pct':match[3],'source_unit':'10,000 '+unit,'conversion_multiplier':mult})
    if len(values)!=4:raise ValueError('CAAC table layout changed or supported values are incomplete')
    return values


def aviation():
    listed=releases(fetch(CAAC),'aviation')
    if not listed:raise ValueError('No dated CAAC releases discovered')
    def parse(release):
        try:
            urls=[url for _,url in links(fetch(release['url']),release['url']) if urlparse(url).path.lower().endswith('.pdf')]
            if not urls:raise ValueError('PDF attachment not found')
            raw=fetch(urls[0])
            import pdfplumber
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                if len(pdf.pages)>10:raise ValueError('Unexpected CAAC report length')
                text='\n'.join(page.extract_text() or '' for page in pdf.pages)
            end=date.fromisoformat(release['period_end'])
            if not re.search(r'Industry\s+in\s+'+calendar.month_name[end.month]+r'\s+'+str(end.year),text):
                raise ValueError('CAAC attachment period does not match release')
            from api.marketdata.china_archive import save
            save(raw)
            report={**release,'status':'available','attachment':urls[0],'sha256':hashlib.sha256(raw).hexdigest(),'values':caac_values(text)}
        except Exception as e:report={**release,'status':'unavailable','values':[],'error':type(e).__name__+': source unavailable or table format unsupported'}
        return report
    with ThreadPoolExecutor(max_workers=3) as pool:
        reports=list(pool.map(parse,listed[:3]))
    return {'source':'CAAC official monthly KPIs','source_url':CAAC,'status':'available' if reports[0]['values'] else 'unavailable','reports':reports,
            'note':'Carrier cargo/mail volume differs from airport throughput; do not add them. Movements count take-offs and landings, not unique flights. Monthly and year-to-date periods remain separate. Hong Kong CAD statistics are a separate series.'}


def port_values(raw):
    import openpyxl
    with io.BytesIO(raw) as stream:
        book=openpyxl.load_workbook(stream,read_only=True,data_only=True)
        try:
            # Ignore hidden/scratch worksheets, whose periods and column definitions may differ.
            sheet=next(s for s in book.worksheets if s.sheet_state=='visible')
            rows=list(sheet.iter_rows(max_row=200,max_col=8,values_only=True))
        finally:book.close()
    header=''.join(str(v) for row in rows[:6] for v in row if v is not None)
    if not all(token in header for token in ['货物吞吐量','集装箱吞吐量','万吨','万TEU','累计']):raise ValueError('MOT table columns could not be verified')
    out=[];scope='unspecified'
    for row in rows[6:]:
        heading=re.sub(r'\s+','',str(row[0] or ''))
        if '沿海合计' in heading:scope='coastal'
        if '内河合计' in heading:scope='inland'
        if len(row)<8:continue
        name=re.sub(r'\s+','',str(row[1] or row[0] or '')).replace('其中：','')
        if name not in PORTS:continue
        a,b,c,d,e,f=map(number,row[2:8])
        if a is None or a<0:continue
        out.append({'id':name if name=='全国总计' else scope+':'+name,'name':PORTS[name]+(' ('+scope+')' if name!='全国总计' and scope!='unspecified' else ''),'scope':'national' if name=='全国总计' else scope,'cargo_tonnes_ytd':a*10000,'cargo_yoy_pct':b,'foreign_trade_tonnes_ytd':c*10000 if c is not None and c>=0 else None,
                    'foreign_trade_yoy_pct':d,'containers_teu_ytd':e*10000 if e is not None and e>=0 else None,'containers_yoy_pct':f})
    if not out or not any(r['id']=='全国总计' for r in out):raise ValueError('MOT national total missing')
    return out


def ports():
    listed=releases(fetch(MOT),'ports')
    if not listed:raise ValueError('No dated MOT releases discovered')
    release=listed[0]
    attachments=[url for _,url in links(fetch(release['url']),release['url']) if urlparse(url).path.lower().endswith('.xlsx')]
    if not attachments:raise ValueError('MOT XLSX attachment not found')
    raw=fetch(attachments[0])
    from api.marketdata.china_archive import save
    save(raw)
    return {'source':'China Ministry of Transport','source_url':MOT,'status':'available',**release,'attachment':attachments[0],
            'sha256':hashlib.sha256(raw).hexdigest(),'ports':port_values(raw),
            'note':'January through reporting month, cumulative throughput. Units converted from 10,000 tonnes and 10,000 TEU. Selected ports are a subset; provincial subtotals are not added to ports or the national total. TEU is container capacity, not cargo tonnes or export value.'}


def source_snapshot(fn, name):
    from api.marketdata.core import PERSIST_DIR
    path=PERSIST_DIR / ('china-official-v2-'+name+'.json')
    try:
        result=fn()
        if result.get('status')!='available':raise ValueError('Latest release is unavailable')
        result['captured_at']=datetime.now(timezone.utc).isoformat()
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False,encoding='utf-8') as handle:
                json.dump(result,handle,ensure_ascii=False,allow_nan=False);temp=handle.name
            os.replace(temp,path)
        except OSError:
            pass  # A read-only deployment can still serve freshly fetched public data.
        return result
    except Exception as exc:
        previous=None
        try:previous=json.loads(path.read_text())
        except (OSError,ValueError):
            try:previous=json.loads((Path(__file__).resolve().parents[2]/'data/reference/china_transport_seed.json').read_text())[name]
            except (OSError,ValueError,KeyError):pass
        if previous:
            return {**previous,'retained':True,'refresh_error':type(exc).__name__+': latest official release could not be verified'}
        return {'status':'unavailable','error':type(exc).__name__+': official source unavailable or format unsupported'}


def dashboard():
    def build():
        with ThreadPoolExecutor(max_workers=2) as pool:
            air=pool.submit(source_snapshot,aviation,'aviation');sea=pool.submit(source_snapshot,ports,'maritime')
            aviation_data=air.result();maritime_data=sea.result()
            return {'retained':bool(aviation_data.get('retained') or maritime_data.get('retained')),'source':'Official public China transport releases','retrieved_at':datetime.now(timezone.utc).isoformat(),
                    'aviation':aviation_data,'maritime':maritime_data,'hubs':HUBS,'coverage':'Published statistics, not live positions. No API key or paid feed is used.',
                    'methods':[{'name':'adsb.lol','url':'https://www.adsb.lol/docs/open-data/api','basis':'Free community receiver samples; incomplete mainland coverage; ODbL; production users should contact provider.'},
                               {'name':'CAAC','url':CAAC,'basis':'Public monthly official quantities; publication lag.'},
                               {'name':'Ministry of Transport','url':MOT,'basis':'Public cumulative port cargo and container tables.'},
                               {'name':'Hong Kong CAD','url':'https://www.cad.gov.hk/english/statistics.html','basis':'Separate Hong Kong aircraft and freight statistics; source link only.'}]}
    return _cached('china:transport:v4',1800,build)


def aircraft(hub):
    target=next((r for r in HUBS if r['id']==hub),None)
    if target is None:raise NotFound('Unknown China observation hub')
    def build():
        import time
        from api.marketdata import airtraffic as A
        raw=A._adsblol_point(target['lat'],target['lon']);now=time.time();rows=[]
        for item in raw:
            fix=item.get('_position_time')
            from api.marketdata.tracker_quality import position,recent
            if not item.get('hex') or not position(item.get('lat'),item.get('lon')) or not recent(fix,now,120):continue
            rows.append({**A._ac(item),'position_time':fix})
        return {'source':'adsb.lol','source_url':'https://www.adsb.lol/','hub':target,'time':now,'aircraft':rows,
                'radius_nm':250,'coverage':'Observed receiver sample around the hub, not confirmed airport arrivals/departures or all Chinese flights. Cargo operator/type is a classification, not measured cargo carried.'}
    return _cached('china:aircraft:'+hub,60,build)
