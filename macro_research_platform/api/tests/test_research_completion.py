from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest
from api.ml import research_ledger as L
from api.ml.factor_research_agent import compile_recipe
from api.ml.source_discovery import accept_monthly


def test_generated_formula_is_causal_and_rejects_code():
    months=pd.date_range('1990-01-01',periods=300,freq='MS').strftime('%Y-%m')
    data={'a':dict(zip(months,map(float,range(300)))),'b':dict(zip(months,np.sin(np.arange(300))))}
    spec={'sources':['a','b'],'operation':'interaction','window':12}
    first=compile_recipe(spec,data)['values'];data['b'][months[-1]]=100
    second=compile_recipe(spec,data)['values']
    assert all(first[m]==second[m] for m in first if m<months[-1])
    with pytest.raises(ValueError):compile_recipe({**spec,'operation':'__import__'},data)
    with pytest.raises(ValueError):compile_recipe({**spec,'sources':['missing','b']},data)


def test_new_source_requires_long_nonconstant_recent_history_and_lags_values():
    index=pd.date_range('2000-01-01',periods=300,freq='MS');raw=pd.Series(np.arange(300),index=index)
    accepted=accept_monthly(raw,'2024-12')
    assert accepted['2024-12']==297
    with pytest.raises(ValueError):accept_monthly(raw.iloc[:100],'2024-12')
    with pytest.raises(ValueError):accept_monthly(raw*0,'2024-12')
    with pytest.raises(ValueError):accept_monthly(raw,'2026-12')


def test_release_timing_evidence_extends_the_lag_rather_than_leaking_unpublished_values():
    from api.ml.source_discovery import applied_lag,release_delay
    index=pd.date_range('2000-01-01',periods=300,freq='MS');raw=pd.Series(np.arange(300),index=index)
    # FRED last published this series five months after its newest observation.
    slow={'observation_end':'2024-12-01','last_updated':'2025-05-15'}
    assert release_delay(slow)==5 and applied_lag(slow)==5
    # Same research month, same archive: the floor lag reads 2024-10, the evidenced lag reads 2024-07.
    assert accept_monthly(raw,'2024-12')['2024-12']==297
    assert accept_monthly(raw,'2024-12',slow)['2024-12']==294
    # An 18-month publication delay is beyond what this module will vouch for at all.
    with pytest.raises(ValueError,match='Publication delay'):
        accept_monthly(raw,'2026-12',{'observation_end':'2024-12-01','last_updated':'2026-06-01'})


def test_a_gappy_series_is_rejected_on_quality_not_truncation():
    index=pd.date_range('2000-01-01',periods=300,freq='MS')
    raw=pd.Series(np.arange(300,dtype=float),index=index)
    raw.iloc[10:60]=np.nan                   # 50 interior holes in a 300-month span
    with pytest.raises(ValueError,match='Interior gaps'):accept_monthly(raw,'2024-12')
    raw=pd.Series(np.arange(300,dtype=float),index=index)
    raw.iloc[10:20]=np.nan                   # 10 holes is inside the 5% tolerance
    assert len(accept_monthly(raw,'2024-12'))>=240


def test_release_delay_metadata_that_cannot_be_parsed_falls_back_to_the_floor():
    from api.ml.source_discovery import applied_lag,release_delay
    assert release_delay(None) is None
    assert release_delay({'observation_end':'not-a-date','last_updated':'2025-01-01'}) is None
    assert release_delay({'observation_end':'2024-12-01'}) is None
    assert release_delay({'observation_end':'2024-12-01','last_updated':'2020-01-01'}) is None
    assert applied_lag(None)==2


def test_enrollment_reserves_calibration_and_freezes_weights(tmp_path,monkeypatch):
    from api.ml.factor_shadow import enroll
    monkeypatch.setattr(L,'ROOT',tmp_path)
    months=pd.date_range('1990-01-01',periods=360,freq='MS').strftime('%Y-%m')
    rng=np.random.default_rng(1);base={'a':dict(zip(months,rng.normal(size=360)))}
    factor=dict(zip(months,rng.normal(size=360)));target=dict(zip(months,rng.integers(0,2,360)))
    task=SimpleNamespace(features=['a'],known_after=4)
    enroll('test',{'task':'test','features':['a']},task,base,factor,target,'2020-01','snapshot')
    candidate=L.events('candidate')[0]
    assert candidate['uncertainty']['count']==64
    assert candidate['trained_rows']<len(months)-64
    assert candidate['uncertainty']['quantile'] is not None
    enroll('test',{'task':'test','features':['a']},task,base,factor,target,'2020-02','new-snapshot')
    assert len(L.events('candidate'))==1


def test_independent_evaluator_reads_hashed_snapshot(tmp_path,monkeypatch):
    from api.ml.factor_evaluation import isolated_evaluate
    monkeypatch.setattr(L,'ROOT',tmp_path)
    result=isolated_evaluate({'task':{'features':['x'],'known_after':4},'base':{'x':{'2020-01':1.}},
        'targets':{'2020-01':0},'origin':'2026-01','candidates':[{'factor':'f','values':{'2020-01':2.}}]})
    assert result['results'][0]['status']=='insufficient evidence'
