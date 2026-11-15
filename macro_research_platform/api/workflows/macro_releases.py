"""Append-only, tenant-scoped macro expectations and source actuals. No backdated receipt.

Entry types: forecast | actual | revision | schedule. A `schedule` entry records a (re)scheduled, cancelled or
time-unknown release without a value. Schedule provenance is `verified` (checked against the publisher's own
calendar), `estimated` (derived from a typical lag) or `user_supplied` (default). Times are stored in UTC with the
event's IANA timezone kept beside them, so daylight-saving transitions are resolved by zoneinfo, not by a fixed
offset. When the release time is unknown, pre-release eligibility is judged against the START of the scheduled
day in the event timezone (conservative).
"""
import json
import statistics
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from api.workflows import store
from api.workflows.evidence import canonical,digest,instant,valid_source_url


def connect():
    c=store.connect()
    c.execute('''CREATE TABLE IF NOT EXISTS macro_release_entries (
        fund TEXT NOT NULL,owner TEXT NOT NULL,id TEXT NOT NULL,event_id TEXT NOT NULL,
        entry_type TEXT NOT NULL,payload TEXT NOT NULL,recorded_at TEXT NOT NULL,
        PRIMARY KEY(fund,owner,id))''')
    c.execute('CREATE INDEX IF NOT EXISTS macro_release_scope ON macro_release_entries(fund,owner,event_id,recorded_at)')
    return c


SCHEDULE_STATUS=('verified','estimated','user_supplied')
EVENT_STATUS=('scheduled','rescheduled','cancelled')
MIN_STANDARDISED_SAMPLE=8


def _schedule_fields(body):
    tz=body.get('timezone') or 'UTC'
    try:ZoneInfo(tz)
    except (ZoneInfoNotFoundError,ValueError):raise ValueError('timezone must be an IANA name such as America/New_York')
    status=body.get('schedule_status') or 'user_supplied'
    if status not in SCHEDULE_STATUS:raise ValueError('schedule_status must be verified, estimated or user_supplied')
    event_status=body.get('event_status') or 'scheduled'
    if event_status not in EVENT_STATUS:raise ValueError('event_status must be scheduled, rescheduled or cancelled')
    return {'timezone':tz,'schedule_status':status,'event_status':event_status,'time_known':bool(body.get('time_known',True))}


def release_deadline(scheduled_utc,tz,time_known):
    """The instant a forecast must precede to count as pre-declared. Unknown time → start of the local day."""
    at=datetime.fromisoformat(scheduled_utc)
    if time_known:return at
    local=at.astimezone(ZoneInfo(tz))
    return local.replace(hour=0,minute=0,second=0,microsecond=0)


def local_time(scheduled_utc,tz,time_known):
    """Scheduled time in the event's own timezone (DST-aware), for display."""
    local=datetime.fromisoformat(scheduled_utc).astimezone(ZoneInfo(tz))
    return {'local':local.isoformat() if time_known else local.date().isoformat(),'timezone':tz,
            'utc_offset':local.strftime('%z'),'time_known':time_known}


def add(fund,owner,body):
    body=dict(body);valid_source_url(body['source_url'])
    scheduled=instant(body['scheduled_at']);published=instant(body['published_at']) if body.get('published_at') else None
    body.update(scheduled_at=scheduled,published_at=published,**_schedule_fields(body))
    if body['entry_type']=='schedule':
        if body.get('value') is not None:raise ValueError('Schedule entries carry no value')
    elif body.get('value') is None:raise ValueError('Forecasts, actuals and revisions need a value')
    key={k:body[k].strip() for k in ('country','indicator','reference_period','units','transformation','seasonal_adjustment')}
    key['indicator']=key['indicator'].casefold()
    event_id=digest(key);kind=body['entry_type']
    with connect() as c:
        c.execute('BEGIN IMMEDIATE');stamp=store.now();now=datetime.fromisoformat(stamp)
        if published and datetime.fromisoformat(published)>now:raise ValueError('Publication cannot be in the future')
        if kind in ('actual','revision') and not published:raise ValueError('Actuals/revisions require a source publication timestamp')
        rows=c.execute('SELECT * FROM macro_release_entries WHERE fund=? AND owner=? AND event_id=? ORDER BY recorded_at,rowid',(fund,owner,event_id)).fetchall()
        actuals=[json.loads(r['payload']) for r in rows if r['entry_type']!='forecast']
        actuals=[a for a in actuals if a['entry_type']!='schedule']
        if kind=='actual' and actuals:raise store.Conflict('A first recorded actual already exists. Append a revision with its reference ID.')
        if kind=='revision':
            if not actuals or body.get('supersedes')!=actuals[-1]['id']:raise store.Conflict('Revision must reference the latest recorded actual/revision')
            if datetime.fromisoformat(published)<=datetime.fromisoformat(actuals[-1]['published_at']):raise ValueError('Revision publication must follow the previous source publication')
        elif body.get('supersedes'):raise ValueError('Only revisions can supersede an actual')
        # Merely importing an old forecast never creates a pre-release track record.
        eligible=kind=='forecast' and not actuals and now<release_deadline(scheduled,body['timezone'],body['time_known'])
        payload={**body,'id':str(uuid.uuid4()),'event_id':event_id,'server_received_at':stamp,
                 'predeclared_before_scheduled_release':eligible,'publisher_schedule_verified':body['schedule_status']=='verified',
                 'availability_basis':'Server receipt; supplied publication/schedule and source contents are not independently verified'}
        if c.execute('SELECT COUNT(*) FROM macro_release_entries WHERE fund=? AND owner=?',(fund,owner)).fetchone()[0]>=10000:raise ValueError('Release ledger limit reached (10,000 entries per account/fund)')
        # Deduplicate the exact submitted evidence while retaining legitimate forecast updates.
        signature=digest(body)
        if any(json.loads(r['payload']).get('submission_sha256')==signature for r in rows):raise store.Conflict('This exact release evidence is already recorded')
        payload['submission_sha256']=signature
        raw=canonical(payload)
        if len(raw.encode())>16000:raise ValueError('Release evidence exceeds 16 KB')
        used=c.execute('SELECT COALESCE(SUM(length(CAST(payload AS BLOB))),0) FROM macro_release_entries WHERE fund=? AND owner=?',(fund,owner)).fetchone()[0]
        if used+len(raw.encode())>25_000_000:raise ValueError('Release evidence storage limit is 25 MB per account/fund')
        c.execute('INSERT INTO macro_release_entries VALUES(?,?,?,?,?,?,?)',(fund,owner,payload['id'],event_id,kind,raw,stamp))
        if kind in ('actual','revision'):
            event={'kind':'macro_release','symbol':(body.get('linked_symbols') or [''])[0],
                   'linked_symbols':body.get('linked_symbols',[]),'event_id':event_id,'entry_id':payload['id'],
                   'summary':f"{body['country']} {body['indicator']} {body['reference_period']}: {body['value']} {body['units']} ({kind})",
                   'source_url':body['source_url'],'relationship_basis':'Analyst-supplied linked securities; no causal return claim'}
            c.execute('INSERT INTO workflow_events(fund,owner,fingerprint,payload,created_at) VALUES(?,?,?,?,?)',
                      (fund,owner,'macro_release:'+payload['id'],canonical(event),stamp))
    return payload


IDENTITY=('country','indicator','reference_period','units','transformation','seasonal_adjustment')


def summarise(eid,items):
    """One event's interpretation from ALL of its entries (never a partial set)."""
    values=[r for r in items if r['entry_type']!='schedule']
    actual=next((r for r in values if r['entry_type']=='actual'),None)
    latest=next((r for r in reversed(values) if r['entry_type'] in ('actual','revision')),None)
    sched=[r for r in items if r['entry_type']=='schedule']
    current=(sched or items)[-1]
    forecasts={}
    for row in values:
        if row['entry_type']!='forecast':continue
        if not row['predeclared_before_scheduled_release']:continue
        # Late imported actuals still exclude forecasts received after their stated publication.
        if actual and datetime.fromisoformat(row['server_received_at'])>=datetime.fromisoformat(actual['published_at']):continue
        forecasts[(row['source'],row['forecast_basis'])]=row
    comparisons=[{'forecast_id':f['id'],'source':f['source'],'forecast_basis':f['forecast_basis'],
                  'forecast':f['value'],'first_recorded_actual':actual['value'],
                  'surprise':actual['value']-f['value'],'surprise_units':actual['units'],
                  'latest_revision':latest['value'] if latest else None}
                 for f in forecasts.values()] if actual else []
    tz=current.get('timezone') or 'UTC';known=current.get('time_known',True)
    return {'event_id':eid,'identity':{k:items[-1][k] for k in IDENTITY},
            'entries':items,'comparisons':comparisons,'latest_actual_id':latest['id'] if latest else None,
            'schedule':{'scheduled_at_utc':current['scheduled_at'],**local_time(current['scheduled_at'],tz,known),
                        'schedule_status':current.get('schedule_status','user_supplied'),
                        'event_status':current.get('event_status','scheduled'),'changes':len(sched)},
            'consensus':'unavailable' if not any(f['forecast_basis']=='consensus' for f in forecasts.values()) else 'recorded'}


def _scoped_events(c,fund,owner,cutoff,limit):
    """The newest `limit` events (by latest entry) with every entry each one has at the cutoff."""
    ids=c.execute('SELECT event_id,MAX(recorded_at) AS last FROM macro_release_entries WHERE fund=? AND owner=? AND recorded_at<=? '
                  'GROUP BY event_id ORDER BY last DESC LIMIT ?',(fund,owner,cutoff,limit+1)).fetchall()
    keep=[r['event_id'] for r in ids[:limit]];events={}
    for i in range(0,len(keep),400):
        chunk=keep[i:i+400]
        q='SELECT payload FROM macro_release_entries WHERE fund=? AND owner=? AND recorded_at<=? AND event_id IN (%s) ORDER BY recorded_at,rowid'%','.join('?'*len(chunk))
        for r in c.execute(q,(fund,owner,cutoff,*chunk)):
            e=json.loads(r['payload']);events.setdefault(e['event_id'],[]).append(e)
    return [(eid,events[eid]) for eid in keep if eid in events],len(ids)>limit


def ledger(fund,owner,cutoff=None,limit=500):
    cutoff=instant(cutoff) if cutoff else store.now()
    if not 1<=int(limit)<=2000:raise ValueError('limit must be 1–2000 events')
    with connect() as c:
        rows,truncated=_scoped_events(c,fund,owner,cutoff,int(limit))
        total=c.execute('SELECT COUNT(DISTINCT event_id) FROM macro_release_entries WHERE fund=? AND owner=? AND recorded_at<=?',(fund,owner,cutoff)).fetchone()[0]
    result=[summarise(eid,items) for eid,items in rows]
    return {'events':result,'cutoff':cutoff,'truncated':truncated,'events_total':total,'events_returned':len(result),
            'truncation_basis':'Whole events (newest activity first); every entry of a returned event is included.',
            'note':'Append-only account/fund evidence. Surprise compares the last eligible forecast per named source/basis with the first recorded actual, not a verified first official print. Raw surprise units are preserved; no cross-indicator z-score or market-impact claim is inferred. Retrospective forecasts are retained but excluded from pre-release scoring.'}


def _series_key(identity):
    return tuple(identity[k] for k in IDENTITY if k!='reference_period')


def standardised(c,fund,owner,event,cutoff):
    """Standardised surprise per source/basis: raw surprise ÷ sample s.d. of the same source's EARLIER pre-declared
    surprises for the same indicator/units/transformation/adjustment. Only with ≥ MIN_STANDARDISED_SAMPLE."""
    key=_series_key(event['identity']);period=event['identity']['reference_period']
    rows=c.execute('SELECT event_id,payload FROM macro_release_entries WHERE fund=? AND owner=? AND recorded_at<=? ORDER BY recorded_at,rowid',(fund,owner,cutoff)).fetchall()
    grouped={}
    for r in rows:grouped.setdefault(r['event_id'],[]).append(json.loads(r['payload']))
    prior={}
    for eid,items in grouped.items():
        if eid==event['event_id']:continue
        s=summarise(eid,items)
        if _series_key(s['identity'])!=key or s['identity']['reference_period']>=period:continue
        for comp in s['comparisons']:prior.setdefault((comp['source'],comp['forecast_basis']),[]).append(comp['surprise'])
    out=[]
    for comp in event['comparisons']:
        sample=prior.get((comp['source'],comp['forecast_basis']),[])
        sd=statistics.stdev(sample) if len(sample)>=2 else None
        ok=len(sample)>=MIN_STANDARDISED_SAMPLE and sd and sd>0
        out.append({'source':comp['source'],'forecast_basis':comp['forecast_basis'],'raw_surprise':comp['surprise'],
                    'units':comp['surprise_units'],'sample_size':len(sample),
                    'standardised_surprise':round(comp['surprise']/sd,3) if ok else None,
                    'method':(f'raw surprise ÷ sample standard deviation of {len(sample)} earlier pre-declared surprises from the same source and basis, same indicator definition'
                              if ok else f'Unavailable: needs ≥{MIN_STANDARDISED_SAMPLE} earlier aligned surprises from this source (have {len(sample)})')})
    return out


def event_detail(fund,owner,event_id,cutoff=None):
    cutoff=instant(cutoff) if cutoff else store.now()
    with connect() as c:
        rows=c.execute('SELECT payload FROM macro_release_entries WHERE fund=? AND owner=? AND event_id=? AND recorded_at<=? ORDER BY recorded_at,rowid',(fund,owner,event_id,cutoff)).fetchall()
        if not rows:raise ValueError('Release event not found in this account/fund')
        ev=summarise(event_id,[json.loads(r['payload']) for r in rows])
        ev['standardised']=standardised(c,fund,owner,ev,cutoff)
    values=[e for e in ev['entries'] if e['entry_type']!='schedule']
    actual=next((e for e in values if e['entry_type']=='actual'),None)
    ev['first_recorded_actual']=None if not actual else {k:actual.get(k) for k in ('value','published_at','server_received_at','source','source_url')}
    ev['revisions']=[{k:e.get(k) for k in ('id','value','published_at','server_received_at','source','supersedes')} for e in values if e['entry_type']=='revision']
    ev['forecasts']=[{k:e.get(k) for k in ('id','value','source','forecast_basis','server_received_at','predeclared_before_scheduled_release')} for e in values if e['entry_type']=='forecast']
    ev['schedule_history']=[{k:e.get(k) for k in ('scheduled_at','timezone','time_known','schedule_status','event_status','server_received_at','source')} for e in ev['entries'] if e['entry_type']=='schedule']
    ev['official_first_vintage']='Request /releases/{event_id}/official?series=<FRED id> to compare with ALFRED; it is not inferred here.'
    ev['note']=('First recorded actual = what this account/fund captured (server receipt), not necessarily the publisher\'s first print. '
                'Consensus is shown only when a consensus forecast was entered with its source; none is fabricated.')
    return ev


def official_comparison(fund, owner, event_id, series):
    """Put ALFRED's official first-vintage value next to this ledger's first RECORDED actual for one event.
    They are different things: the recorded actual is what was captured here (server receipt); the official first
    release is the publisher's vintage (a date). Matching is by the event's reference period only."""
    from api.providers import alfred
    with connect() as c:
        rows = c.execute('SELECT payload FROM macro_release_entries WHERE fund=? AND owner=? AND event_id=? ORDER BY recorded_at,rowid',
                         (fund, owner, event_id)).fetchall()
    if not rows:
        raise ValueError('Release event not found in this account/fund')
    items = [json.loads(r['payload']) for r in rows]
    period = items[0]['reference_period']
    actual = next((r for r in items if r['entry_type'] == 'actual'), None)
    import re
    m = re.fullmatch(r'(\d{4})-(\d{2})(?:-\d{2})?', period.strip())
    if not m:
        raise ValueError('Reference period must be YYYY-MM to match an ALFRED observation')
    obs_date = f'{m.group(1)}-{m.group(2)}-01'
    comp = alfred.revision_comparison(series, start=obs_date)
    official = next((o for o in comp['observations'] if o['period'] == obs_date), None)
    return {'event_id': event_id, 'series': series, 'reference_period': period,
            'first_recorded_actual': None if not actual else {'value': actual['value'], 'published_at': actual['published_at'],
                                                               'server_received_at': actual['server_received_at'], 'source': actual.get('source')},
            'official_first_release': None if not official else {'value': official['first_value'], 'vintage_date': official['first_vintage_date']},
            'official_latest': None if not official else {'value': official['latest_value'], 'vintage_date': official['latest_vintage_date'],
                                                          'vintages': official['vintages']},
            'units_note': 'Compare only when the ledger entry uses the same units and transformation as the ALFRED series.',
            'inputs_sha256': comp['inputs_sha256'], 'imported_history': True, 'counts_as_prospective_evidence': False,
            'note': 'A first recorded actual is a server-received capture; the official first release is the publisher vintage. '
                    'Neither is a historical consensus, and imported vintages are not a prospective track record.'}
