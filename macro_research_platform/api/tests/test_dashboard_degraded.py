"""A dashboard built without any live quote (start-up contention) is retried soon and never saved as a snapshot."""
from types import SimpleNamespace as NS

from api.handlers import dashboard_handler as dh


def _data(prob=0.07, **km):
    base = {"ndxLevel": 26895.0, "eurusd": 1.08, "gold": 3783.0, "oil": 83.2}
    return NS(recession=NS(logisticProb=prob), keyMetrics=NS(**{**base, **km}))


def test_no_live_quote_at_all_is_degraded_but_one_missing_quote_is_not():
    assert not dh._degraded(_data())
    assert not dh._degraded(_data(oil=None))                           # one source down: a real, partial build
    assert dh._degraded(_data(ndxLevel=None, eurusd=None, gold=None, oil=None))
    assert dh._degraded(_data(prob=None))                              # the recession model fell back


def test_a_degraded_build_expires_early_and_is_not_saved(monkeypatch):
    saved = []
    monkeypatch.setattr(dh, "_save_snapshot", lambda *a: saved.append(a))
    monkeypatch.setattr(dh, "_capture_macro_snapshot", lambda d: saved.append(d))
    monkeypatch.setattr(dh, "_DASHBOARD_CACHE", {})
    dh._store("live", _data(ndxLevel=None, eurusd=None, gold=None, oil=None))
    assert saved == []
    assert dh._dash_time.time() - dh._DASHBOARD_CACHE["live"][0] >= dh._DASHBOARD_TTL - 31
    dh._store("live", _data())
    assert len(saved) == 2
