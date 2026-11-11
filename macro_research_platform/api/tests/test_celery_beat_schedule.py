"""The Celery beat schedule must point at tasks that actually exist.

A beat entry naming a renamed or deleted task fails only at runtime, in the beat log, long after the
change that broke it — so the mapping is pinned here instead.
"""
import importlib
import types

from api.celery_app import app

_TASK_MODULES = ("api.tasks.pipeline_tasks", "api.tasks.signal_tasks", "api.tasks.report_tasks",
                 "api.tasks.alternative_data_tasks", "api.tasks.llm_tasks")


def _defined_task_names():
    names = set()
    for module in _TASK_MODULES:
        for member in vars(importlib.import_module(module)).values():
            if isinstance(member, types.ModuleType):
                continue
            name = getattr(member, "name", None)
            if isinstance(name, str) and name.startswith("api.tasks."):
                names.add(name)
    return names


def _scheduled_task_names():
    return {entry["task"] for entry in app.conf.beat_schedule.values()}


def test_every_beat_entry_points_at_a_defined_task():
    defined = _defined_task_names()
    assert defined, "no Celery tasks discovered — the introspection itself is broken, not the schedule"
    dangling = {name: task for name, task in
                ((k, v["task"]) for k, v in app.conf.beat_schedule.items()) if task not in defined}
    assert not dangling


def test_jolts_refresh_is_scheduled():
    """BLS publishes JOLTS monthly; the fetch task existed but nothing ever called it."""
    assert "api.tasks.alternative_data_tasks.fetch_jolts_data" in _scheduled_task_names()


def test_the_unimplemented_stub_stays_unscheduled():
    """fetch_credit_card_spending returns status=not_implemented; a beat entry would run a no-op."""
    assert "api.tasks.alternative_data_tasks.fetch_credit_card_spending" not in _scheduled_task_names()


def test_the_scheduled_regime_forecast_says_why_it_cannot_run():
    """forecast-regime-transition is on the daily beat but its feature loader is unimplemented, so it
    can never produce probabilities. That must be the reported reason, not a generic short history."""
    from api.tasks import signal_tasks as st

    assert st.load_regime_features() is None
    result = st.forecast_regime_transition.apply().get()
    assert result["status"] == "feature_loader_unimplemented"
    assert result["transition_probabilities"] == {}
