"""Execution adapters: simulated fills, paper-only routing (mocked HTTP — nothing is sent)."""
from api import execution


class _Resp:
    def __init__(self, code, payload):
        self.status_code, self._p, self.text = code, payload, str(payload)

    def json(self):
        return self._p


class _Session:
    def __init__(self, post, gets=()):
        self.post_resp, self.gets, self.calls = post, list(gets), []

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw.get("json")))
        return self.post_resp

    def get(self, url, **kw):
        self.calls.append(("GET", url, None))
        return self.gets.pop(0)


def test_mode_defaults_to_local_simulation_and_never_falls_back(monkeypatch):
    from api.oms import adapters, modes
    monkeypatch.delenv("BROKER_ROUTING", raising=False)
    monkeypatch.delenv("EXECUTION_MODE", raising=False)
    assert execution.execution_mode() == "local_simulation"
    monkeypatch.setenv("BROKER_ROUTING", "alpaca_paper")
    monkeypatch.delenv("ALPACA_API_KEY", raising=False)
    monkeypatch.delenv("ALPACA_SECRET_KEY", raising=False)
    assert execution.execution_mode() == "broker_paper"     # requested paper stays paper …
    import pytest
    with pytest.raises(adapters.Unavailable):              # … and is refused without credentials, not simulated
        modes.adapter_for("broker_paper").verify()
    monkeypatch.setenv("EXECUTION_MODE", "live")
    assert execution.execution_mode() == "live_refused"
    with pytest.raises(adapters.Unavailable):
        modes.adapter_for("live")


def test_simulated_fill():
    f = execution.simulated_fill(-100, 250.5)
    assert f.filled and f.price == 250.5 and f.quantity == -100
    assert not execution.simulated_fill(10, None).filled
