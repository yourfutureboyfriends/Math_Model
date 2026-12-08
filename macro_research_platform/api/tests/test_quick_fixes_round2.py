"""Quick fixes, round 2: the recession ensemble survives a restart; Bulgaria is in the euro; a month in progress is
never dated in the future."""
from __future__ import annotations

import json
import time
from datetime import date

import pytest


@pytest.fixture()
def ensemble(tmp_path, monkeypatch):
    from api.models_ml import recession_ensemble as re_
    monkeypatch.setattr(re_, "SAVED", tmp_path / "recession_ensemble.json")
    re_._mem.update(ts=0.0, data=None)
    re_._refreshing.clear()
    yield re_
    re_._mem.update(ts=0.0, data=None)


def test_saved_ensemble_is_served_after_a_restart(ensemble, monkeypatch):
    calls = []

    def slow():
        calls.append(1)
        time.sleep(0.05)
        return {"available": True, "probability": 0.31, "n": len(calls)}
    monkeypatch.setattr(ensemble, "compute", slow)
    first = ensemble.get_recession_ensemble()                       # no saved copy: computed now, and saved
    assert first["probability"] == 0.31 and json.loads(ensemble.SAVED.read_text())["available"]
    ensemble._mem.update(ts=0.0, data=None)                          # "restart"
    served = ensemble.get_recession_ensemble()
    assert served["saved_copy"] is True and served["probability"] == 0.31   # at once, from disk
    for _ in range(100):                                             # a fresh one builds in the background
        if not ensemble._refreshing.is_set() and len(calls) == 2:
            break
        time.sleep(0.02)
    assert len(calls) == 2 and "saved_copy" not in ensemble.get_recession_ensemble()


def test_a_failed_build_never_replaces_a_good_copy(ensemble, monkeypatch):
    monkeypatch.setattr(ensemble, "compute", lambda: {"available": True, "probability": 0.2})
    ensemble.get_recession_ensemble()
    monkeypatch.setattr(ensemble, "compute", lambda: (_ for _ in ()).throw(RuntimeError("Fed file down")))
    assert ensemble.get_recession_ensemble(force=True)["probability"] == 0.2
    assert json.loads(ensemble.SAVED.read_text())["probability"] == 0.2


def test_old_saved_copies_are_ignored(ensemble):
    import os
    ensemble.SAVED.write_text(json.dumps({"available": True, "probability": 0.9}))
    old = time.time() - ensemble.SAVED_MAX_AGE - 60
    os.utime(ensemble.SAVED, (old, old))
    assert ensemble._load_saved() is None


def test_bulgaria_is_in_the_euro():
    from api.marketdata import countries
    bg = next(c for c in countries.COUNTRIES if c["iso2"] == "BG")
    assert bg["currency"] == "EUR"


def test_months_in_progress_are_not_dated_ahead():
    from api.source_monitor import _d
    this_month = date.today().strftime("%Y-%m")
    assert _d(this_month) == date.today().isoformat()
    assert _d("2020-02") == "2020-02-29"
