"""Where shadow scoring and factor research get observed labels (api/ml/research_inputs.py, factor_shadow.py)."""
from types import SimpleNamespace

from api.ml import factor_shadow as S
from api.ml import research_inputs as R


def test_shadow_scoring_looks_targets_up_at_call_time(monkeypatch):
    # factor_shadow used to bind research_inputs.targets at import, keeping whatever function was there then
    monkeypatch.setattr(R, "targets", lambda task, purpose="development": {"2026-01": 1, "purpose": purpose})
    assert S.archived_targets(SimpleNamespace(name="t")) == {"2026-01": 1, "purpose": "collection"}


def test_labels_never_read_the_retired_fixed_name_files(monkeypatch):
    from api.handlers import macro_inputs
    stale = {"data": {"history": {"months": ["2026-06"], "y": [1]}}}
    monkeypatch.setattr(R, "_disk_load", lambda name, *a, **k: stale if name.startswith("ri_ml_bt4_") or name.startswith("ri_ml_bt3_") else None)
    task = SimpleNamespace(name="inflation_up_3m", target=lambda: {"2026-10": 0})
    from api.ml import engine
    monkeypatch.setattr(engine, "cached", lambda name: None)                # nothing published: the target itself
    assert R._labels(task) == {"2026-10": 0}


def test_labels_come_from_the_published_results_backtest(monkeypatch):
    from api.ml import engine
    monkeypatch.setattr(engine, "cached", lambda name: {"backtest_key": "ml_bt7_abc_inflation_up_3m"})
    monkeypatch.setattr(R, "_disk_load", lambda name, *a, **k: {"data": {"history": {"months": ["2026-06", "2026-07"], "y": [1, 0]}}}
                        if name == "ri_ml_bt7_abc_inflation_up_3m" else None)
    task = SimpleNamespace(name="inflation_up_3m", target=lambda: (_ for _ in ()).throw(AssertionError("not called")))
    assert R._labels(task) == {"2026-06": 1, "2026-07": 0}
