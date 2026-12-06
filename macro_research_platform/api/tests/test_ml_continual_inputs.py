"""Automatic learning check (api/ml/continual.py): missing data is a transient state retried at the normal interval,
named in the status, never a 24-hour block; a real fault still blocks."""
import pytest

from api.ml import continual as C


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "STATE", tmp_path / "ml_continual.json")
    monkeypatch.setenv("ML_AUTO_LEARN", "1")
    from api.ml import deep
    monkeypatch.setattr(deep, "status", lambda: {"training": False})
    return deep


def test_an_empty_input_series_is_named_and_retried_at_the_normal_interval(state, monkeypatch):
    def crash():
        raise ValueError("min() iterable argument is empty")        # what assemble raises on an empty series
    monkeypatch.setattr(state, "load_frame", crash)
    monkeypatch.setattr(C, "missing_inputs", lambda: ["sahm", "t10y3m"])
    out = C.cycle(now=1_000_000.0)
    assert out["action"] == "inputs_unavailable"
    assert "empty or missing inputs: sahm, t10y3m" in out["error"] and "retrying" in out["error"]
    assert out["next_check_eligible_at"] == 1_000_000.0 + 6 * 3600          # not the 24 h block
    assert C.cycle(now=1_000_000.0 + 6 * 3600 + 1)["action"] == "inputs_unavailable"   # checked again after 6 h


def test_load_frames_own_data_messages_are_transient_too(state, monkeypatch):
    def thin():
        raise ValueError("Insufficient macro-panel coverage")
    monkeypatch.setattr(state, "load_frame", thin)
    monkeypatch.setattr(C, "missing_inputs", lambda: [])
    assert C.cycle(now=2_000_000.0)["action"] == "inputs_unavailable"


def test_a_real_fault_still_blocks_for_a_day(state, monkeypatch):
    def bug():
        raise ValueError("operands could not be broadcast together")
    monkeypatch.setattr(state, "load_frame", bug)
    monkeypatch.setattr(C, "missing_inputs", lambda: [])
    out = C.cycle(now=3_000_000.0)
    assert out["action"] == "blocked" and out["next_check_eligible_at"] == 3_000_000.0 + 24 * 3600
