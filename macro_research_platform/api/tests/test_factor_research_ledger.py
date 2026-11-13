from datetime import datetime,timezone
import sqlite3
from types import SimpleNamespace
import pytest
from api.ml import research_ledger as L
from api.ml import factor_shadow as S


@pytest.fixture
def ledger(tmp_path,monkeypatch):
    monkeypatch.setattr(L,'ROOT',tmp_path)


def test_immutable_events_and_snapshots(ledger):
    assert L.append('trial','a',{'loss':1})
    assert not L.append('trial','a',{'loss':1})
    with pytest.raises(ValueError):L.append('trial','a',{'loss':0})
    with L.connect() as c:
        with pytest.raises(sqlite3.IntegrityError):c.execute('DELETE FROM events')
        with pytest.raises(sqlite3.IntegrityError):c.execute("UPDATE events SET payload='{}'")
    key=L.snapshot({'x':[1,2]})
    assert L.snapshot({'x':[1,2]})==key


def setup_candidate():
    models=[{'mean':[0.],'scale':[1.],'coef':[0.],'intercept':0.},
            {'mean':[0.,0.],'scale':[1.,1.],'coef':[0.,1.],'intercept':0.}]
    L.append('candidate','c',{'specification':{'features':['x'],'task':'t','factor':'f','known_after':1},
        'models':models,'model_digest':L.digest(models),'enrolled_month':'2026-01','stage':'shadow'})
    return {'t':SimpleNamespace(name='t',features=['x'],known_after=1,target=lambda:{'2026-02':1})}


def test_forecasts_are_forward_dated_frozen_and_scored_only_after_maturity(ledger):
    tasks=setup_candidate()
    S.cycle({'x':{'2026-01':0.}},{'f':{'values':{'2026-01':1.}}},tasks,datetime(2026,1,3,tzinfo=timezone.utc))
    row=L.events('forecast')[0]
    assert row['origin']=='2026-02'
    assert row['issued_at']<'2026-02-01'
    S.cycle({'x':{'2026-01':1.}},{'f':{'values':{'2026-01':2.}}},tasks,datetime(2026,1,4,tzinfo=timezone.utc))
    assert L.events('forecast')[0]==row
    assert not L.events('outcome')
    S.cycle({}, {},tasks,datetime(2026,4,3,tzinfo=timezone.utc))
    assert len(L.events('outcome'))==1
    assert L.events('shadow_score')[0]['production_eligible'] is False


def test_missing_or_extreme_features_abstain(ledger):
    tasks=setup_candidate()
    S.cycle({}, {},tasks,datetime(2026,1,3,tzinfo=timezone.utc))
    S.cycle({'x':{'2026-01':100.}},{'f':{'values':{'2026-01':1.}}},tasks,datetime(2026,1,4,tzinfo=timezone.utc))
    assert not L.events('forecast')
    assert len(L.events('abstention'))==2


def test_discovery_records_failed_trials_and_successful_run(ledger,monkeypatch,tmp_path):
    from api.ml import factor_discovery as D,tasks,factor_research_agent,source_discovery,research_inputs
    monkeypatch.setattr(source_discovery,'discover',lambda *args:{})
    monkeypatch.setattr(factor_research_agent,'propose',lambda *args:[])
    monkeypatch.setattr(factor_research_agent,'invent',lambda *args:{})
    monkeypatch.setattr(factor_research_agent,'propose_tasks',lambda *args:{'suggestions':[]})
    from api.handlers import macro_inputs
    monkeypatch.setattr(research_inputs,'features',lambda:{'x':{'2026-01':1.}})
    monkeypatch.setattr(macro_inputs,'_disk_load',lambda key:None)
    monkeypatch.setattr(tasks,'TASKS',{'t':SimpleNamespace(name='t',features=['x'],known_after=1,target=lambda:{'2025-01':1})})
    monkeypatch.setattr(D,'generate',lambda series:{'a':{'recipe':'change3','sources':['x'],'values':{'2026-01':1.}}})
    def fail(*args):raise ValueError('invalid trial')
    monkeypatch.setattr(D,'isolated_evaluate',lambda payload:{'results':[{'factor':'a','status':'evaluation failed','reason':'ValueError'}]})
    monkeypatch.setattr(D,'REPORT',tmp_path/'latest.json')
    report=D.run()
    assert report['results'][0]['status']=='evaluation failed'
    assert len(L.events('proposal'))==1
    assert len(L.events('evaluation'))==1
    assert len(L.events('run_started'))==len(L.events('run_finished'))==1


def test_research_agent_cannot_invent_or_repeat_executable_recipes():
    from api.ml.factor_research_agent import validate
    valid={'factor':'x:mean6','hypothesis':'A testable hypothesis','mechanism':'A documented economic mechanism','rejection_criterion':'Reject absent prospective improvement'}
    assert validate({'proposals':[valid]},['x:mean6'])==[valid]
    with pytest.raises(ValueError):validate({'proposals':[{**valid,'factor':'exec(code)'}]},['x:mean6'])
    with pytest.raises(ValueError):validate({'proposals':[valid,valid]},['x:mean6'])


def test_snapshot_publication_failure_leaves_no_partial_artifact(ledger, monkeypatch):
    def fail(*args):
        raise OSError('publication interrupted')
    monkeypatch.setattr(L.os, 'link', fail)
    with pytest.raises(OSError, match='publication interrupted'):
        L.snapshot({'important': [1, 2, 3]})
    assert list((L.ROOT / 'snapshots').iterdir()) == []


def test_concurrent_snapshot_writers_publish_one_complete_artifact(ledger):
    from concurrent.futures import ThreadPoolExecutor
    payload = {'values': list(range(1000))}
    with ThreadPoolExecutor(max_workers=8) as pool:
        keys = list(pool.map(lambda _: L.snapshot(payload), range(24)))
    assert len(set(keys)) == 1
    assert (L.ROOT / 'snapshots' / (keys[0] + '.json')).read_text() == L.canonical(payload)
    assert len(list((L.ROOT / 'snapshots').iterdir())) == 1
