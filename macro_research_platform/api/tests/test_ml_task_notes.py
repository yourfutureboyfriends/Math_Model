"""Task notes explain a task and are served from its current definition, so a new note shows without a refit."""
from api.ml import engine, native_results as NR
from api.ml.tasks import TASKS


def test_cached_result_carries_current_task_notes(monkeypatch):
    stale = {"available": True, "task": "yields_up_3m", "notes": [], "models": {},
             "signal": {"model": "champion", "probability": 0.48, "skill_vs_base_rate": -0.05, "useful": False},
             "promotion": {"promoted": None}}
    monkeypatch.setattr(NR, "read", lambda task: {"data": stale, "state": "fresh", "meta": {}})
    monkeypatch.setattr(engine, "promoted", lambda name: None)
    monkeypatch.setattr(engine, "_autonomous_result", lambda d: d)
    out = engine.cached("yields_up_3m")
    assert out["notes"] == TASKS["yields_up_3m"].notes
    assert any("No stable predictor" in n for n in out["notes"])
    assert stale["notes"] == []                     # the published result is not mutated


def test_yields_task_is_quoted_only_with_skill():
    assert "only while it shows out-of-sample skill" in TASKS["yields_up_3m"].used_for
