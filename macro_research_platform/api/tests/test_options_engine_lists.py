"""Options engine listing: each user sees their own configurations and books; an admin sees all; nobody unauthenticated."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.quant.optengine import EngineConfig
from api.quant.optengine.quantlab import config_export
from api.quant.optengine.registry import Registry


def _client(tmp_path, monkeypatch):
    from api.routers import options_engine as endpoint
    reg = Registry(tmp_path / "registry.sqlite")
    monkeypatch.setattr(endpoint, "registry", lambda: reg)
    app = FastAPI()
    app.include_router(endpoint.router)

    @app.middleware("http")
    async def fixture_auth(request, call_next):
        request.state.user = ({"username": request.headers["fixture-user"], "role": request.headers.get("fixture-role", "quant")}
                              if request.headers.get("fixture-user") else None)
        return await call_next(request)
    return TestClient(app), "/api/v1/quant/options-engine"


def test_lists_are_owner_scoped(tmp_path, monkeypatch):
    client, base = _client(tmp_path, monkeypatch)
    alice, bob, admin = {"fixture-user": "alice"}, {"fixture-user": "bob"}, {"fixture-user": "root", "fixture-role": "admin"}
    assert client.get(base + "/configs").status_code == 401
    assert client.get(base + "/books").status_code == 401
    cfg = EngineConfig()
    assert client.post(base + "/configs", json={"export": config_export(cfg)}, headers=alice).status_code == 200
    book = client.post(base + "/books", json={"config_id": cfg.config_id, "capital": 250000, "mode": "research"}, headers=alice).json()

    mine = client.get(base + "/configs", headers=alice).json()["configs"]
    assert [c["config_id"] for c in mine] == [cfg.config_id] and mine[0]["status"] == "research"
    assert mine[0]["strategies"]                                          # enabled strategies are summarised
    books = client.get(base + "/books", headers=alice).json()["books"]
    assert books[0]["id"] == book["id"] and books[0]["capital"] == 250000 and books[0]["mode"] == "research"
    assert books[0]["positions"] == 0 and books[0]["stopped"] is False

    assert client.get(base + "/configs", headers=bob).json()["configs"] == []
    assert client.get(base + "/books", headers=bob).json()["books"] == []
    assert len(client.get(base + "/books", headers=admin).json()["books"]) == 1
