"""Task notes explain a task and are served from its current definition, so a new note shows without a refit."""
from api.ml import engine, native_results as NR
from api.ml.tasks import TASKS
from api.ml import task_text as TT


def test_cached_result_carries_current_task_notes(monkeypatch):
    stale = {"available": True, "task": "yields_up_3m", "notes": [], "models": {},
             "signal": {"model": "champion", "probability": 0.48, "skill_vs_base_rate": -0.05, "useful": False},
             "promotion": {"promoted": None}}
    monkeypatch.setattr(NR, "read", lambda task: {"data": stale, "state": "fresh", "meta": {}})
    monkeypatch.setattr(engine, "promoted", lambda name: None)
    monkeypatch.setattr(engine, "_autonomous_result", lambda d: d)
    out = engine.cached("yields_up_3m")
    assert out["notes"] == TT.notes(TASKS["yields_up_3m"])
    assert "only while it shows" in out["used_for"]
    assert any("No stable predictor" in n for n in out["notes"])
    assert stale["notes"] == []                     # the published result is not mutated


def test_descriptive_text_does_not_change_the_compatibility_hash():
    from api.ml import native_results as NR
    assert "api/ml/task_text.py" not in NR.CODE      # editing a note must not unserve every task


def test_both_no_skill_tasks_carry_a_note():
    for name in ("yields_up_3m", "oil_up_3m"):
        notes = TT.notes(TASKS[name])
        assert any("No stable predictor" in n and "coin flip" in n for n in notes), name
        assert "only while it shows" in TT.used_for(TASKS[name])
