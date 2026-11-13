import numpy as np
import pandas as pd
from api.ml.factor_discovery import generate
from api.ml.factor_evaluation import evaluate
from types import SimpleNamespace


def test_recipes_do_not_change_past_when_future_values_change():
    months=pd.date_range('1990-01-01',periods=200,freq='MS').strftime('%Y-%m')
    values=dict(zip(months,map(float,range(200))))
    before=generate({'x':values})
    values[months[-1]]=10000
    after=generate({'x':values})
    for key in before:
        assert {m:v for m,v in before[key]['values'].items() if m<months[-1]}=={m:v for m,v in after[key]['values'].items() if m<months[-1]}


def test_missing_calendar_month_is_not_treated_as_adjacent():
    values={m:float(i) for i,m in enumerate(pd.date_range('1990-01-01',periods=200,freq='MS').strftime('%Y-%m'))}
    del values['1995-03']
    result=generate({'x':values})
    assert '1995-06' not in result['x:change3']['values']


def test_evaluation_purges_unmatured_outcomes():
    rng=np.random.default_rng(4)
    months=pd.date_range('1990-01-01',periods=300,freq='MS').strftime('%Y-%m')
    x=dict(zip(months,rng.normal(size=300)));c=dict(zip(months,rng.normal(size=300)));y=dict(zip(months,rng.integers(0,2,300)))
    task=SimpleNamespace(features=['x'],known_after=12)
    first=evaluate(task,{'x':x},c,y,'2015-01')
    for m in months[-12:]:y[m]=1-y[m]
    assert evaluate(task,{'x':x},c,y,'2015-01')==first
    assert first['to']<'2014-01'
