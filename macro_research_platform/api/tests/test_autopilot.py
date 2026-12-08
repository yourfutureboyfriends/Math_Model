"""ML autopilot (api/ml/autopilot.py): rule table, CUSUM decay alarm, modes, and a full pass with the engine stubbed."""
from datetime import datetime, timezone

import pytest

from api.ml import autopilot as A
from api.ml import research_ledger as ledger

POL = {**A.DEFAULT_POLICY}


def ev(**kw):
    base = {"task": "t", "title": "T", "served": "champion", "champion_serving": True, "probability": 0.2, "fresh": True,
            "inputs_ok": True, "data_flags": [], "eligible": [], "blockers": ["live 3/24 months"], "live_months": 3,
            "cusum": None, "promoted": None}
    return {**base, **kw}


def test_rule_table():
    assert A.decide(ev(), POL, 0, None)["action"] == "hold"
    assert A.decide(ev(), POL, 0, None)["needs"] == ["live 3/24 months"]
    assert A.decide(ev(eligible=["top5", "forest"]), POL, 0, None) == {"action": "promote", "model": "top5", "reason": "top5 passed every gate", "needs": []}
    assert A.decide(ev(eligible=["top5"]), POL, 2, None)["action"] == "hold"                 # monthly cap
    assert "cooldown" in A.decide(ev(eligible=["top5"]), POL, 0, 10)["reason"]
    assert A.decide(ev(fresh=False, eligible=["top5"]), POL, 0, None)["action"] == "refit"
    assert A.decide(ev(inputs_ok=False, eligible=["top5"]), POL, 0, None)["action"] == "hold"  # never promote on bad data
    served = dict(served="top5", champion_serving=False)
    assert A.decide(ev(**served, inputs_ok=False), POL, 0, None)["action"] == "rollback"
    assert A.decide(ev(**served, cusum={"alarm": True, "statistic": 5.1}), POL, 0, None)["action"] == "rollback"
    assert A.decide(ev(**served, cusum={"alarm": False, "statistic": 1.0}), POL, 0, None)["action"] == "hold"
    # a stale fit does not stop a needed rollback
    assert A.decide(ev(**served, fresh=False, cusum={"alarm": True, "statistic": 6}), POL, 0, None)["action"] == "rollback"


def test_cusum_false_alarms_are_rare_and_decay_is_caught():
    import numpy as np
    k, h = POL["cusum"]["k"], POL["cusum"]["h"]
    rng = np.random.default_rng(0)
    # 60 months of pure noise: false rollbacks should be rare (in-control ARL ≈ 465 months at k=0.5, h=5)
    false = np.mean([A.cusum(list(rng.normal(0, 1, 60)), 1.0, k, h)["alarm"] for _ in range(400)])
    assert false < 0.2
    # a 1.5σ decay after 20 calm months is caught, after it starts, in nearly every history
    hits = [A.cusum(list(rng.normal(0, 1, 20)) + list(rng.normal(1.5, 1, 24)), 1.0, k, h) for _ in range(400)]
    caught = [r for r in hits if r["alarm"]]
    assert len(caught) / len(hits) > 0.95
    assert np.median([r["alarm_at"] for r in caught]) > 20
    assert A.cusum([], 1.0, k, h) == {"statistic": 0.0, "alarm": False, "alarm_at": None, "path": []}


def test_mode_change_is_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "POLICY_PATH", tmp_path / "p.json")
    assert A.policy()["mode"] == "advise"
    p = A.set_mode("auto", "risk1", "approved at committee")
    assert p["mode"] == "auto" and p["changed_by"] == "risk1" and A.policy()["mode"] == "auto"
    assert any(e["to"] == "auto" and e["by"] == "risk1" for e in ledger.events("autopilot_mode"))
    with pytest.raises(ValueError):
        A.set_mode("yolo", "x")


@pytest.fixture
def stub(monkeypatch, tmp_path):
    from api.ml import engine as E
    from api.ml import tasks as T
    monkeypatch.setattr(A, "POLICY_PATH", tmp_path / "p.json")
    calls = {"promote": [], "demote": [], "run_all": 0}
    monkeypatch.setattr(T, "TASKS", {"a": object(), "b": object()})
    evs = {"a": ev(task="a", eligible=["top5"]), "b": ev(task="b", served="forest", champion_serving=False,
                                                          cusum={"alarm": True, "statistic": 5.0, "months": 12})}
    monkeypatch.setattr(A, "evidence", lambda n: evs[n])
    monkeypatch.setattr(A, "_days_since_change", lambda n, now: None)
    monkeypatch.setattr(E, "promote", lambda task, user, model, note="": calls["promote"].append((task, user, model)))
    monkeypatch.setattr(E, "demote", lambda task: calls["demote"].append(task))
    monkeypatch.setattr(E, "run_all", lambda: calls.__setitem__("run_all", calls["run_all"] + 1))
    return calls


def test_advise_mode_records_but_changes_nothing(stub):
    out = A.run(datetime(2027, 1, 5, 8, tzinfo=timezone.utc))
    assert out["mode"] == "advise" and out["applied"] == 0
    assert {r["task"]: r["action"] for r in out["tasks"]} == {"a": "promote", "b": "rollback"}
    assert stub["promote"] == [] and stub["demote"] == []


def test_auto_mode_applies_through_the_engine(stub):
    A.set_mode("auto", "pm1")
    out = A.run(datetime(2027, 1, 6, 8, tzinfo=timezone.utc))
    assert out["applied"] == 2
    assert stub["promote"] == [("a", "autopilot", "top5")] and stub["demote"] == ["b"]
    logged = [e for e in ledger.events("autopilot_decision") if e["at"].startswith("2027-01-06")]
    assert {e["task"] for e in logged if e["applied"]} == {"a", "b"}


def test_a_gate_refusal_is_recorded_not_raised(stub, monkeypatch):
    from api.ml import engine as E
    A.set_mode("auto", "pm1")
    monkeypatch.setattr(E, "promote", lambda *a, **k: (_ for _ in ()).throw(ValueError("Not eligible: live 3/24 months")))
    out = A.run(datetime(2027, 1, 7, 8, tzinfo=timezone.utc))
    row = next(r for r in out["tasks"] if r["task"] == "a")
    assert row["applied"] is False and "Not eligible" in row["error"]
