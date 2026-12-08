"""Quant Lab HTTP API end to end, offline: synthetic prices, temporary accounts and app DB."""
import sqlite3

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient


def _synthetic_panel(symbols, start=None, end=None):
    rng = np.random.default_rng(abs(hash(tuple(symbols))) % 2**32)
    idx = pd.bdate_range("2004-01-01", "2024-12-31")
    syms = list(dict.fromkeys(symbols))
    r = rng.normal(0.0003, 0.01, size=(len(idx), len(syms)))
    close = pd.DataFrame(100 * np.cumprod(1 + r, axis=0), index=idx, columns=syms)
    if start:
        close = close[close.index >= pd.Timestamp(start)]
    open_ = close.shift(1).bfill()
    return {"close": close, "open": open_, "high": close, "low": close, "volume": close * 0 + 1e6}, []


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import api.core.auth as auth
    from api.core import accounts
    monkeypatch.setattr(auth, "get_db_path", lambda: str(tmp_path / "users.db"))
    accounts.invalidate_cache()
    accounts.migrate()
    accounts.set_password("quant", "Quant-Test-Pass-2026!")
    accounts.set_password("analyst", "Analyst-Test-Pass-2026!")

    def conn():
        c = sqlite3.connect(tmp_path / "app.db")
        c.row_factory = sqlite3.Row
        return c
    from api.quant import data as qdata, store
    monkeypatch.setattr(store, "_conn", conn)
    monkeypatch.setattr(store, "_ready", False)
    monkeypatch.setattr(qdata, "panel", _synthetic_panel)
    from api.main import app
    c = TestClient(app)                     # no lifespan: no scheduler / warm-up
    c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user('quant'))}"
    c.analyst = {"Authorization": f"Bearer {accounts.issue_token(accounts.get_user('analyst'))}"}
    yield c
    accounts.invalidate_cache()


SPEC = {"name": "Test trend", "universe": {"symbols": ["SPY", "TLT", "GLD"]}, "signal": "mom(126)",
        "selection": {"mode": "top_n", "n": 1}, "rebalance": "monthly", "start": "2008-01-01"}


def test_meta_lists_functions_templates_and_universes(client):
    m = client.get("/api/v1/quant/meta").json()
    assert "Returns & momentum" in m["functions"]["functions"]
    assert len(m["templates"]) >= 10 and any(t["id"] == "house_multi_trend" for t in m["templates"])
    assert any(u["id"] == "cross_asset" for u in m["universes"])


def test_validate_reports_errors(client):
    assert client.post("/api/v1/quant/validate", json={"formula": "rank(mom(252, 21))"}).json() == {"ok": True}
    bad = client.post("/api/v1/quant/validate", json={"formula": "__import__('os')"}).json()
    assert bad["ok"] is False and ("not allowed" in bad["error"] or "Unknown" in bad["error"])


def test_backtest_report_and_trial_counting(client):
    r = client.post("/api/v1/quant/backtest", json={"spec": SPEC})
    assert r.status_code == 200, r.text
    j = r.json()
    for k in ("metrics", "curve", "monthly", "robustness", "verdict", "positions", "vs_benchmark"):
        assert k in j
    assert j["robustness"]["deflated_sharpe"]["trials"] == 1
    j2 = client.post("/api/v1/quant/backtest", json={"spec": {**SPEC, "signal": "mom(189)"}}).json()
    assert j2["robustness"]["deflated_sharpe"]["trials"] == 2             # a second variant was tried
    assert client.post("/api/v1/quant/backtest", json={"spec": {**SPEC, "signal": "nope(1)"}}).status_code == 400


def test_save_edit_and_ownership(client):
    s = client.post("/api/v1/quant/strategies", json={"spec": SPEC}).json()
    assert s["name"] == "Test trend" and s["owner"] == "quant"
    up = client.put(f"/api/v1/quant/strategies/{s['id']}", json={"spec": {**SPEC, "name": "Renamed"}})
    assert up.json()["name"] == "Renamed"
    other = client.put(f"/api/v1/quant/strategies/{s['id']}", json={"spec": SPEC}, headers=client.analyst)
    assert other.status_code == 403
    assert len(client.get("/api/v1/quant/strategies").json()["strategies"]) == 1


def test_sweep_and_combine(client):
    sw = client.post("/api/v1/quant/sweep", json={"spec": {**SPEC, "signal": "mom({n})"}, "params": {"n": [63, 126, 252]}})
    assert sw.status_code == 200, sw.text
    assert len(sw.json()["rows"]) == 3 and "interpretation" in sw.json()
    cb = client.post("/api/v1/quant/combine", json={"members": [{"spec": SPEC}, {"spec": {**SPEC, "signal": "-vol(63)"}}],
                                                    "method": "erc"})
    assert cb.status_code == 200, cb.text
    assert set(cb.json()["weights"]) == {"Test trend", "Test trend′"}


def test_deploy_to_quant_trader_and_stop(client):
    d = client.post("/api/v1/quant/trader/deploy", json={"spec": SPEC, "capital": 250000})
    assert d.status_code == 200, d.text
    book = client.get("/api/v1/quant/trader?refresh=true").json()
    assert book["capital"] == 250000 and book["deployments"][0]["status"] == "too early"
    assert client.post("/api/v1/quant/trader/deploy", json={"spec": SPEC}, headers=client.analyst).status_code == 403
    assert client.delete(f"/api/v1/quant/trader/deployments/{d.json()['id']}").status_code == 200
    assert client.get("/api/v1/quant/trader?refresh=true").json()["deployments"] == []


def test_the_traders_are_separate(client, monkeypatch):
    from api.quant import trader
    d = client.post("/api/v1/quant/trader/deploy", json={"spec": SPEC, "capital": 100000})
    assert d.status_code == 200, d.text
    natural = d.json()["book"]
    other = "technical" if natural == "macro" else "macro"
    assert len(client.get(f"/api/v1/quant/trader?refresh=true&book={natural}").json()["deployments"]) == 1
    assert client.get(f"/api/v1/quant/trader?refresh=true&book={other}").json()["deployments"] == []
    # asking for the wrong trader is refused rather than mixing the books
    wrong = client.post("/api/v1/quant/trader/deploy", json={"spec": SPEC, "capital": 100000, "book": other})
    assert wrong.status_code in (400, 422)
    client.delete(f"/api/v1/quant/trader/deployments/{d.json()['id']}")


def test_classify_by_universe_and_fundamentals():
    from api.quant import trader
    assert trader.classify({"universe": {"preset": "cross_asset"}, "signal": "mom(252)"}) == "macro"
    assert trader.classify({"universe": {"preset": "us_megacaps"}, "signal": "mom(252)"}) == "technical"
    assert trader.classify({"universe": {"preset": "us_megacaps"}, "signal": "rank(book_to_price)"}) == "fundamental"
    assert trader.classify({"universe": {"preset": "cross_asset"}, "signal": "close / sma(close, 200) - 1"}) == "macro"
    assert trader.classify({"universe": {"preset": "us_sectors"}, "signal": "rank(earnings_yield)"}) == "fundamental"


def test_only_the_owner_stops_a_deployment_and_handoff_is_frozen(client):
    from api.core import accounts
    accounts.set_password("pm", "Pm-Test-Pass-2026!")
    pm = {"Authorization": f"Bearer {accounts.issue_token(accounts.get_user('pm'))}"}
    d = client.post("/api/v1/quant/trader/deploy", json={"spec": SPEC, "capital": 100000})
    assert d.status_code == 200, d.text
    h = d.json()["handoff"]
    assert h["mode"] == "paper_simulation" and h["live_execution"] == "disabled" and h["broker_orders"] == "none"
    assert h["strategy"]["spec_hash"] and h["strategy"]["version"] == 1
    assert client.delete(f"/api/v1/quant/trader/deployments/{d.json()['id']}", headers=pm).status_code == 403
    assert client.delete(f"/api/v1/quant/trader/deployments/{d.json()['id']}").status_code == 200
    # a result id that is not yours is refused before anything is deployed
    bad = client.post("/api/v1/quant/trader/deploy", json={"spec": SPEC, "capital": 100000, "result_id": 999})
    assert bad.status_code == 404


def test_run_store_pin_protect_bundle_and_retention(client):
    res = {"dates": ["2024-01-02", "2024-01-03"], "returns": [0.01, -0.005], "metrics": {"sharpe": 1.0},
           "provenance": {"code_hash": __import__("hashlib").sha256(b"print(1)").hexdigest()[:16], "engine_version": "x",
                          "record_type": "walk-forward (selection out-of-sample)"}}
    rid = client.post("/api/v1/quant/code/runs", json={"label": "A", "result": res, "code": "print(1)"}).json()["id"]
    lst = client.get("/api/v1/quant/code/runs").json()
    assert lst["retention"]["keep_latest"] >= 1 and "pinned results" in lst["retention"]["never_pruned"]
    assert lst["runs"][0]["evidence"] == "historical_oos"
    assert client.put(f"/api/v1/quant/code/runs/{rid}/pin", json={"pinned": True}).status_code == 200
    assert client.delete(f"/api/v1/quant/code/runs/{rid}").status_code == 409          # pinned: refused
    b = client.get(f"/api/v1/quant/code/runs/{rid}/bundle").json()
    assert b["code_hash"]["matches"] and b["data"]["snapshot_stored"] is False and b["evidence"]["category"] == "historical_oos"
    chk = client.post(f"/api/v1/quant/code/runs/{rid}/reproduce-check").json()
    assert chk["status"] == "cannot_verify"                                             # no component hashes recorded
    assert client.get(f"/api/v1/quant/code/runs/{rid}/bundle", headers=client.analyst).status_code == 404   # other account
    client.put(f"/api/v1/quant/code/runs/{rid}/pin", json={"pinned": False})
    assert client.delete(f"/api/v1/quant/code/runs/{rid}").json() == {"deleted": True}


def test_job_queue_endpoints(client):
    q = client.get("/api/v1/quant/code/jobs").json()
    assert isinstance(q["jobs"], list) and q["worker_model"]["per_user_active"] == 2
    assert client.post("/api/v1/quant/code/jobs/nope/resubmit", json={}).status_code == 404
    assert client.delete("/api/v1/quant/code/jobs/nope").json()["cancelled"] is False


def test_capabilities_matrix(client, monkeypatch):
    from api.quant import leanrun
    monkeypatch.setattr(leanrun, "status", lambda refresh=False: {"available": False, "reason": "no Docker"})
    m = client.get("/api/v1/quant/capabilities").json()
    ids = {e["id"]: e for e in m["engines"]}
    assert ids["lean"]["status"] == "unsupported" and "no Docker" in ids["lean"]["detail"]
    assert ids["broker"]["status"] == "unsupported"
    assert any(d["capability"] == "Options" and d["status"] == "modelled" for d in m["data"])


def test_reading_the_paper_account_never_records_a_decision(client, monkeypatch):
    from api.core import accounts
    from api.quant import paper_schedule, store
    d = client.post("/api/v1/quant/trader/deploy", json={"spec": SPEC, "capital": 100000}).json()
    monkeypatch.setattr(paper_schedule, "build_ledger", lambda dep, market=None: {"rows": [], "status": "ok", "pending_reason": None,
                                                                                    "capital": dep["capital"], "account_currency": "USD"})
    for _ in range(2):
        r = client.get(f"/api/v1/quant/trader/deployments/{d['id']}/paper")
        assert r.status_code == 200, r.text
    client.get("/api/v1/quant/trader?refresh=true")                     # opening the book records nothing either
    assert store.decisions(d["id"]) == {}
    accounts.set_password("pm", "Pm-Test-Pass-2026!")
    pm = {"Authorization": f"Bearer {accounts.issue_token(accounts.get_user('pm'))}"}
    assert client.put(f"/api/v1/quant/trader/deployments/{d['id']}/capture", json={"enabled": True}, headers=pm).status_code == 403
    ok = client.put(f"/api/v1/quant/trader/deployments/{d['id']}/capture", json={"enabled": True})
    assert ok.status_code == 200 and ok.json()["enabled"] is True and ok.json()["calendar_group"] == "US"
    assert client.put(f"/api/v1/quant/trader/deployments/{d['id']}/capture", json={"convention": "midday"}).status_code == 400
    client.delete(f"/api/v1/quant/trader/deployments/{d['id']}")


def test_notebooks_are_saved_per_user_and_private(client):
    assert client.get("/api/v1/quant/notebooks").json()["notebooks"] == []
    nb = client.post("/api/v1/quant/notebooks", json={"name": " Momentum study ", "cells": ["qb = QuantBook()", "1 + 1"]}).json()
    assert nb["name"] == "Momentum study" and nb["cells"] == ["qb = QuantBook()", "1 + 1"] and nb["n_cells"] == 2
    listed = client.get("/api/v1/quant/notebooks").json()["notebooks"]
    assert [n["id"] for n in listed] == [nb["id"]] and "cells" not in listed[0]
    up = client.put(f"/api/v1/quant/notebooks/{nb['id']}", json={"name": "Renamed", "cells": ["2"]}).json()
    assert up["name"] == "Renamed" and up["cells"] == ["2"] and up["created_at"] == nb["created_at"]
    # another user can neither see, change nor delete it
    assert client.get("/api/v1/quant/notebooks", headers=client.analyst).json()["notebooks"] == []
    for call in (client.get, client.delete):
        assert call(f"/api/v1/quant/notebooks/{nb['id']}", headers=client.analyst).status_code == 404
    assert client.put(f"/api/v1/quant/notebooks/{nb['id']}", json={"cells": ["x"]}, headers=client.analyst).status_code == 404
    assert client.post("/api/v1/quant/notebooks", json={"cells": []}).status_code == 400
    assert client.post("/api/v1/quant/notebooks", json={"cells": ["x" * 600_000]}).status_code == 400
    assert client.post("/api/v1/quant/notebooks", json={"cells": ["1"]}).json()["name"] == "Untitled notebook"
    assert client.delete(f"/api/v1/quant/notebooks/{nb['id']}").json() == {"deleted": nb["id"]}
    assert client.get(f"/api/v1/quant/notebooks/{nb['id']}").status_code == 404
