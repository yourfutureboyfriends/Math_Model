"""Sentiment (sent_d6) gap diagnosis: the transform and publication lag are correct, the pre-1978 gaps are genuine
source gaps (quarterly survey), and they stay visible — never filled, never excused by a lower threshold."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from api.ml import data_contracts as DC


def umcsent_like():
    """Quarterly observations (Feb/May/Aug/Nov) until 1977, monthly from 1978-01 — the shape FRED serves."""
    q = pd.date_range('1960-02-01', '1977-11-01', freq='3MS')
    m = pd.date_range('1978-01-01', '2026-09-01', freq='MS')
    s = pd.Series(np.r_[np.linspace(80, 90, len(q)), 85 + np.sin(np.arange(len(m)) / 7) * 10], index=q.append(m))
    return s.resample('MS').mean()                      # what features._fred_monthly returns: NaN for unpublished months


def test_sentiment_transform_keeps_source_gaps_and_applies_the_publication_lag(monkeypatch):
    from api.ml import features as F
    raw = umcsent_like()
    monkeypatch.setattr(F, '_fred_monthly', lambda sid: raw)
    out = F._build_fred()['sent_d6']
    # value at month M is the 6-month change through M-1 (one-month publication lag)
    assert out['1990-07'] == raw['1990-06-01'] - raw['1989-12-01']
    # quarterly era: only months whose level and 6-month-earlier level both exist, shifted one month — nothing filled
    assert '1970-06' in out and '1970-04' not in out and '1970-05' not in out
    # the switch to monthly publication: the 6-month change becomes continuous once 6 monthly levels exist
    assert all(f'1979-{m:02d}' in out for m in range(1, 13))
    assert not any(np.isnan(v) for v in out.values())


def test_genuine_gaps_fail_quality_with_an_explanatory_profile_and_unchanged_threshold(monkeypatch):
    from api.ml import features as F
    monkeypatch.setattr(F, '_fred_monthly', lambda sid: umcsent_like())
    values = F._build_fred()['sent_d6']
    q = DC.quality(values, datetime(2026, 11, 13, tzinfo=timezone.utc))
    assert q['passed'] is False and q['interior_gap_share'] > DC.MAX_INTERIOR_GAP == 0.05
    gp = q['gap_profile']
    assert gp['last_missing'] < gp['contiguous_since'] and gp['contiguous_since'].startswith('1978')
    assert sum(gp['missing_by_decade'].values()) == gp['missing_months'] > 0
    # a later run of the same series in its monthly era alone would pass — the verdict depends only on the data used
    recent = {m: v for m, v in values.items() if m >= gp['contiguous_since']}
    assert DC.quality(recent, datetime(2026, 11, 13, tzinfo=timezone.utc))['passed'] is True


def test_readiness_explains_genuine_gaps_and_keeps_the_task_blocked(tmp_path, monkeypatch):
    from api.ml import research_ledger as L
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    from api.ml import features as F
    monkeypatch.setattr(F, '_fred_monthly', lambda sid: umcsent_like())
    sent = F._build_fred()['sent_d6']
    full = {m: 1.0 for m in pd.date_range('1960-01-01', '2026-09-01', freq='MS').strftime('%Y-%m')}
    series = {'sent_d6': sent, **{k: dict(full) for k in ('unemp_d6', 'pay6', 'ts', 'ebp', 'spx6')}}
    DC.record(series, 'gap-test', today=datetime(2026, 11, 13, tzinfo=timezone.utc))
    tasks = {t['task']: t for t in DC.task_readiness(datetime(2026, 11, 13, tzinfo=timezone.utc))['tasks']}
    for name in ('spx_drawdown_6m', 'unemployment_up_6m'):
        t = tasks[name]
        assert t['supports']['development'] is False and t['supports']['production'] is False
        [b] = [b for b in t['blocking']['development'] if b['input'] == 'sent_d6']
        assert 'genuine source gaps' in b['action'] and 'never substituted' in b['action'] and 'never filled' in b['action']
        assert b['gap_profile']['contiguous_since'].startswith('1978')
