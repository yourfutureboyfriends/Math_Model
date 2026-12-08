"""Bounded discovery of additional monthly FRED series, with explicit provenance."""
import hashlib
import re
import numpy as np
from api.ml import research_ledger as L

TOPICS=('freight transportation','manufacturing new orders','labor productivity','credit delinquency','China industrial production','housing inventory')
# A blanket conservative lag is the floor; a series whose own publication delay is longer is shifted
# further rather than being allowed to leak an unpublished value into a research month.
MINIMUM_LAG=2
MAXIMUM_LAG=6
MAXIMUM_INTERIOR_GAP=0.05
TERMS='https://research.stlouisfed.org/docs/api/terms_of_use.html'


def release_delay(meta):
    """Months between a series' newest observation and the date FRED last published it.

    This is evidence about release timing taken from the search response itself, not an assumption.
    None when the metadata is absent, in which case the conservative floor lag applies.
    """
    if not meta:return None
    import pandas as pd
    try:
        end=pd.Timestamp(meta['observation_end']);updated=pd.Timestamp(meta['last_updated'])
    except (KeyError,TypeError,ValueError):return None
    months=(updated.year-end.year)*12+updated.month-end.month
    return months if 0<=months<=60 else None


def accept_monthly(raw,origin,meta=None):
    import pandas as pd
    s=raw.copy();s.index=pd.to_datetime(s.index)
    s=s.resample('MS').mean().replace([np.inf,-np.inf],np.nan)
    s=s[s.index<=pd.Timestamp(origin+'-01')]
    if s.empty:raise ValueError('No observations at or before the research month')
    present=int(s.notna().sum())
    if present<240:raise ValueError('Less than 20 years of usable monthly history')
    # Interior holes are a quality problem, not a truncation one: a rolling window over a gappy
    # series silently shortens every recipe computed from it.
    if (len(s)-present)>MAXIMUM_INTERIOR_GAP*len(s):raise ValueError('Interior gaps exceed 5% of the covered span')
    delay=release_delay(meta)
    lag=max(MINIMUM_LAG,delay) if delay is not None else MINIMUM_LAG
    if lag>MAXIMUM_LAG:raise ValueError('Publication delay beyond the conservative research lag')
    # Revised values, shifted by the publication lag. NOT claimed to be vintage history.
    s=s.shift(lag)
    values={d.strftime('%Y-%m'):float(v) for d,v in s.items() if np.isfinite(v) and d.strftime('%Y-%m')<=origin}
    if len(values)<240:raise ValueError('Less than 20 years of usable monthly history')
    latest=max(values);year,month=map(int,origin.split('-'));ly,lm=map(int,latest.split('-'))
    if (year-ly)*12+month-lm>4:raise ValueError('Stale source')
    if np.std(list(values.values()))<1e-10:raise ValueError('Constant source')
    return values


def applied_lag(meta):
    """The lag `accept_monthly` used, so the admitted record states its own publication assumption."""
    delay=release_delay(meta)
    return max(MINIMUM_LAG,delay) if delay is not None else MINIMUM_LAG


def discover(origin):
    existing=L.events('source_batch',1000)
    if any(r['identity']==origin for r in existing):return load()
    from api.models_ml.recession_ensemble import _fred
    try:
        fred=_fred();topic=TOPICS[int(hashlib.sha256(origin.encode()).hexdigest(),16)%len(TOPICS)]
        hits=fred.search(topic,limit=15,order_by='popularity',sort_order='desc')
        accepted=0
        if hits is not None:
            for sid,row in hits.iterrows():
                sid=str(sid)
                if row.get('frequency_short')!='M' or not re.fullmatch('[A-Za-z0-9_]{1,80}',sid):continue
                # Units are part of admission: a series with no declared unit cannot be compared,
                # standardized or interpreted, whatever its history looks like.
                meta={'observation_end':row.get('observation_end'),'last_updated':row.get('last_updated')}
                units=str(row.get('units_short') or '').strip()
                try:
                    if not units or units.lower() in ('na','n/a','none'):raise ValueError('Undeclared units')
                    values=accept_monthly(fred.get_series(sid),origin,meta)
                    snapshot=L.snapshot(values)
                    L.append('source_version',origin+':'+sid,{'series':sid,'title':str(row.get('title',sid)),
                        'url':'https://fred.stlouisfed.org/series/'+sid,'topic':topic,'snapshot':snapshot,
                        'latest':max(values),'history_months':len(values),
                        'units':units,'units_long':str(row.get('units') or ''),'frequency':'M',
                        'seasonal_adjustment':str(row.get('seasonal_adjustment') or ''),
                        'lag_months':applied_lag(meta),'release_delay_months':release_delay(meta),
                        'observation_start':str(row.get('observation_start') or ''),'observation_end':str(row.get('observation_end') or ''),
                        'last_updated':str(row.get('last_updated') or ''),
                        'terms':TERMS,
                        'usage':'FRED terms of use apply; attribution required, no redistribution of the raw series. Research use inside this platform only.',
                        'scope':'Research-only revised history; actual release/receipt vintages are not reconstructed, so this is not point-in-time evidence.'})
                    accepted+=1
                except Exception as exc:
                    L.append('source_rejected',origin+':'+sid,{'series':sid,'reason':type(exc).__name__,
                             'detail':str(exc)[:160]})
                if accepted>=3:break
        L.append('source_batch',origin,{'accepted':accepted,'topic':topic})
    except Exception as exc:L.append('source_batch',origin,{'accepted':0,'error':type(exc).__name__})
    return load()


def load():
    import json
    series={}
    for record in L.events('source_version',10000):
        key='discovered/'+record['series']
        if key in series:continue
        path=L.ROOT/'snapshots'/(record['snapshot']+'.json')
        body=path.read_bytes()
        if hashlib.sha256(body).hexdigest()!=record['snapshot']:raise ValueError('Source snapshot integrity failure')
        series[key]=json.loads(body)
    return series
