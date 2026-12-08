"""Automatic, bounded research refits from established market/macro feeds.

No generated targets, web scraping, code rewriting or automatic trading. Observations
and labels retain the existing publication-lag and known-after rules.
"""
from __future__ import annotations
import hashlib
import json
import logging
import os
from pathlib import Path
import threading
import time

log=logging.getLogger(__name__)
STATE=Path(__file__).resolve().parents[2]/'data'/'processed'/'ml_continual.json'
_lock=threading.Lock()


def _read():
    try:
        value=json.loads(STATE.read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}


def _write(value):
    import tempfile
    STATE.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=STATE.parent,delete=False) as handle:
        json.dump(value,handle,allow_nan=False);tmp=handle.name
    os.replace(tmp,STATE)


def _record(state, action, now):
    events=state.get('events',[])
    events.append({'at':now,'action':action,'as_of':state.get('observation',{}).get('as_of'),
                   'new_matured_labels':state.get('new_matured_labels',False)})
    state['events']=events[-100:]


def status():
    state=_read()
    retry=24*3600 if state.get('action') in ('blocked','training_failed') else 6*3600
    return {'enabled':os.getenv('ML_AUTO_LEARN','1').lower() not in ('0','false','off'),
            'schedule':'Every six hours and at startup while the backend is running.',
            'minimum_refit_days':7,'new_label_refit_days':1,'failure_retry_hours':24,
            'policy':'Changed validated inputs or matured labels may trigger a research refit. Production promotion still requires the existing evidence and approval gates.',
            **state,
            'next_check_eligible_at':state.get('last_attempt',0)+retry if state.get('last_attempt') else None,
            'running':_lock.locked(),
            'improvement_claim':'A completed refit is not proof of improved accuracy. Only later unseen outcomes can establish that.'}


class InputsUnavailable(ValueError):
    """The learning inputs could not be assembled because data is missing (a fetch failed), not because of a fault: the
    check is retried at the normal six-hourly interval instead of being blocked for a day."""


# load_frame's own messages for data that is missing, stale or too thin
_INPUT_MESSAGES=('Required task inputs are missing','Insufficient macro-panel coverage','stale, empty or future-dated')


def missing_inputs():
    """Task inputs that are absent or empty right now (a fetch that failed during an outage returns an empty series,
    and assembling the frame then fails on it)."""
    from api.ml import features as F
    from api.ml.tasks import TASKS
    feats=F.load()
    return sorted({k for t in TASKS.values() for k in t.features if not feats.get(k)})


def _load_frame():
    """deep.load_frame, with a failure caused by missing data reported as InputsUnavailable naming the inputs.
    (deep.py itself is part of the institutional recipe digest, so it is left unchanged.)"""
    from api.ml import deep
    try:
        return deep.load_frame()
    except ValueError as exc:
        try:
            missing=missing_inputs()
        except Exception:                                    # noqa: BLE001 — the diagnosis is best effort
            missing=[]
        if missing:
            raise InputsUnavailable('empty or missing inputs: '+', '.join(missing[:8])+(f' (+{len(missing)-8} more)' if len(missing)>8 else '')) from exc
        if any(m in str(exc) for m in _INPUT_MESSAGES):
            raise InputsUnavailable(str(exc)) from exc
        raise


def observe():
    """Fingerprint exactly the assembled, lagged learning inputs and matured labels."""
    import numpy as np
    from datetime import datetime,timezone
    from api.ml import deep
    fr=_load_frame()
    origin=datetime.now(timezone.utc).strftime('%Y-%m')
    if not fr['months'] or not 0<=deep._months_between(fr['months'][-1],origin)<=3:raise InputsUnavailable('Learning inputs are stale or future-dated')
    # Validate the same transformations, label purge and history requirement as training.
    from api.ml.deep_config import configured
    deep._prepare(fr,len(fr['months']),origin,configured())
    known=deep._labels_known(fr,origin)
    counts={task:int(np.isfinite(known[:,j]).sum()) for j,task in enumerate(fr['tasks'])}
    digest=signature(fr,origin)
    from api.ml.terminal_inputs import GROUPS
    coverage = {key: int(np.isfinite(fr["T"][:, col]).sum())
                for col, key in enumerate(fr["text_keys"]) if key in GROUPS}
    return {'terminal_coverage':coverage,'known_label_counts':counts,'digest':digest,'as_of':fr['months'][-1],'months':len(fr['months']),
            'tasks':fr['tasks'],'core_inputs':len(fr['core_keys']),'panel_inputs':len(fr['panel_keys']),'news_inputs':len(fr['text_keys']),
            'limitation':'Some macro/news history is revised data, not a complete first-release archive.'}


def cycle(*,now=None,observer=None,requester=None):
    """Scheduler entry point. Single flight, durable cooldown, no champion changes."""
    if not status()['enabled']:return {'action':'disabled'}
    if not _lock.acquire(blocking=False):return {'action':'already_checking'}
    now=time.time() if now is None else now
    try:
        from api.ml import deep
        if deep.status().get('training'):return {'action':'training_active'}
        old=_read()
        # Avoid repeatedly hitting providers after a failure or daily restart.
        interval=24*3600 if old.get('action') in ('blocked','training_failed') else 6*3600
        if now-old.get('last_attempt',0)<interval:return {'action':'cooldown'}
        old.update(last_attempt=now)
        try:
            snapshot=(observer or observe)()
            previous_counts=old.get('accepted_label_counts') or (old.get('observation') or {}).get('known_label_counts',{})
            if previous_counts and 'accepted_label_counts' not in old:old['accepted_label_counts']=previous_counts
            new_labels=bool(previous_counts) and any(count>previous_counts.get(task,0) for task,count in snapshot.get('known_label_counts',{}).items())
            refit_days=1 if new_labels else 7
            if snapshot['digest']==old.get('accepted_digest'):action='unchanged'
            elif now-old.get('last_queued',0)<refit_days*86400:action='refit_cooldown'
            else:
                response=(requester or deep.request_retrain)()
                action='queued' if response.get('queued') else 'training_active'
                if action=='queued':old.update(accepted_digest=snapshot['digest'],accepted_label_counts=snapshot.get('known_label_counts',{}),last_queued=now)
            old.update(action=action,observation=snapshot,new_matured_labels=new_labels,refit_minimum_days=refit_days,error=None,last_checked=now)
        except InputsUnavailable as exc:
            # data missing (e.g. a network outage emptied a series): retry at the normal interval, not a day later
            log.warning('Automatic neural learning check: inputs unavailable — %s',exc)
            old.update(action='inputs_unavailable',error=f'Learning inputs unavailable ({exc}); retrying at the next six-hourly check. Existing forecasts remain available.',last_checked=now)
        except Exception as exc:
            log.exception('Automatic neural learning check failed')
            old.update(action='blocked',error=f'Learning check failed ({type(exc).__name__}); existing forecasts remain available.',last_checked=now)
        _record(old,old['action'],now)
        _write(old)
        return status()
    finally:_lock.release()


def completed(success,digest=None):
    """Persist worker outcome so a failed attempt can be retried after restart."""
    with _lock:
        old=_read();old.update(last_completed=time.time(),last_training_success=bool(success))
        if not success:
            old.pop('accepted_digest',None);old['last_queued']=0
            old.update(action='training_failed',error='Research training failed; existing forecasts remain available. A later data check may retry.')
        else:
            old.update(action='research_updated',error=None,last_queued=time.time())
            if digest:old['accepted_digest']=digest
        _record(old,old['action'],old['last_completed'])
        _write(old)


def signature(fr,origin):
    import numpy as np
    from api.ml import deep
    from api.ml.deep_config import fingerprint
    h=hashlib.sha256(fingerprint().encode())
    for names in ('months','core_keys','text_keys','tasks'):h.update(json.dumps(fr[names]).encode())
    for key in ('C','P'):
        arr=np.asarray(fr[key],dtype='<f8')
        if not np.isfinite(arr).all():raise ValueError('Nonfinite required learning inputs')
        h.update(arr.tobytes())
    # Stable missing-value representation; future outcomes cannot trigger training.
    for arr in (fr['T'],deep._labels_known(fr,origin)):
        h.update(json.dumps([[float(v) if np.isfinite(v) else None for v in row] for row in arr],allow_nan=False).encode())
    return h.hexdigest()
