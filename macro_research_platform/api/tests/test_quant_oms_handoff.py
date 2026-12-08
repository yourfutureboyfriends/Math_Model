"""Research → OMS hand-off (api/quant/oms_handoff.py, docs/QUANT_OMS_HANDOFF_CONTRACT.md): sizing against the OMS
book, whole-intent refusal for research-only instruments, idempotent staging, and nothing executed."""
from __future__ import annotations

import pytest

from api.quant import oms_handoff


def _ident(sym):
    cls = {"SPY": "etf", "AAPL": "equity", "EURUSD=X": "fx", "ZZZZ": "unknown"}.get(sym, "equity")
    return {"symbol": sym, "asset_class": cls, "country": "US", "quantity_increment": 1.0, "unit_divisor": 1.0}


def _support(rec, mode):
    return None if rec["asset_class"] in ("equity", "etf") else f"{rec['symbol']} is {rec['asset_class']}"


DEP = {"id": 7, "capital": 100_000.0, "active": 1}
DEC = {"id": 3, "inputs_asof": "2026-11-20", "weights": {"SPY": 0.6, "AAPL": 0.4}, "weights_hash": "abc"}


def test_plan_sizes_against_oms_positions_with_lot_rounding():
    p = oms_handoff.plan(DEP, DEC, 1_000_000.0, {"SPY": 600.0, "AAPL": 230.0}, {"SPY": 40.0}, identify=_ident,
                         support=_support)
    assert p["available"] and p["sizing_base"] == 100_000.0          # min(capital, NAV)
    rows = {r["symbol"]: r for r in p["intents"]}
    assert rows["SPY"]["target_qty"] == 100 and rows["SPY"]["delta_qty"] == 60 and rows["SPY"]["side"] == "BUY"
    assert rows["AAPL"]["target_qty"] == 173 and rows["AAPL"]["quantity"] == 173      # 40000/230 = 173.9 → 173
    assert rows["SPY"]["intent_id"] == "QNT-7-2026-11-20-SPY"


def test_position_not_in_decision_is_sold_down():
    p = oms_handoff.plan(DEP, {**DEC, "weights": {"SPY": 1.0}}, 1e6, {"SPY": 500.0, "AAPL": 200.0}, {"AAPL": 10.0},
                         identify=_ident, support=_support)
    a = next(r for r in p["intents"] if r["symbol"] == "AAPL")
    assert a["side"] == "SELL" and a["quantity"] == 10


def test_research_only_instrument_blocks_whole_intent():
    p = oms_handoff.plan(DEP, {**DEC, "weights": {"SPY": 0.5, "EURUSD=X": 0.5}}, 1e6, {"SPY": 500.0, "EURUSD=X": 1.1},
                         {}, identify=_ident, support=_support)
    assert not p["available"] and any("EURUSD=X" in r for r in p["reasons"])


def test_unidentified_symbol_missing_price_and_nav_refuse():
    p = oms_handoff.plan(DEP, {**DEC, "weights": {"ZZZZ": 1.0}}, None, {"ZZZZ": None}, {}, identify=_ident,
                         support=_support)
    assert not p["available"]
    joined = " ".join(p["reasons"])
    assert "not identified" in joined and "no price" in joined and "NAV is unavailable" in joined


def test_no_decision_and_live_mode_refuse():
    p = oms_handoff.plan(DEP, None, 1e6, {}, {}, mode="live", identify=_ident, support=_support)
    assert not p["available"] and any("live execution is disabled" in r for r in p["reasons"])


# ── over HTTP ────────────────────────────────────────────────────────────────
@pytest.fixture()
def env(tmp_path, monkeypatch):
    import sqlite3
    from fastapi.testclient import TestClient
    import api.core.auth as auth
    from api import funds
    from api.core import accounts
    from api.quant import store
    path = str(tmp_path / "d.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    monkeypatch.setattr(auth, "get_db_path", lambda: path)

    def conn():
        c = sqlite3.connect(tmp_path / "app.db")
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(store, "_conn", conn)
    monkeypatch.setattr(store, "_ready", False)
    accounts.invalidate_cache()
    accounts.migrate()
    accounts.set_password("quant", "Quant-Test-Pass-2026!")
    from api.handlers import market_handler
    from api.routers import fund as fund_router
    calls = {"pretrade": 0}

    async def pretrade(*a, **k):
        calls["pretrade"] += 1
        return {"decision": "PASS", "reasons": []}

    async def closes(sym):
        return {"SPY": [600.0], "AAPL": [230.0]}.get(sym, [])

    async def book_state(*a, **k):
        return {"nav": 1_000_000.0}
    monkeypatch.setattr(fund_router, "_run_pretrade", pretrade)
    monkeypatch.setattr(fund_router, "_book_state", book_state)
    monkeypatch.setattr(market_handler, "_fetch_closes_literal", closes)
    from api.oms import instruments
    monkeypatch.setattr(instruments, "identify", _ident)
    d = store.deploy("quant", "Test", {"x": 1}, "2026-11-01", 100_000.0, None, {}, book="macro")
    store.log_decision(d["id"], "2026-11-20", {"SPY": 0.6, "AAPL": 0.4}, d.get("spec_hash"), "t")
    from api.main import app
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user('quant'))}"
    yield c, d, calls
    accounts.invalidate_cache()


def test_stage_is_idempotent_and_executes_nothing(env):
    c, d, calls = env
    plan = c.get(f"/api/v1/quant/trader/deployments/{d['id']}/oms-plan")
    assert plan.status_code == 200, plan.text
    p = plan.json()
    assert p["available"] and p["orders"] == 2, p
    r1 = c.post(f"/api/v1/quant/trader/deployments/{d['id']}/oms-intents", json={"weights_hash": p["weights_hash"]})
    assert r1.status_code == 200, r1.text
    assert [i["created"] for i in r1.json()["ideas"]] == [True, True] and calls["pretrade"] == 2
    r2 = c.post(f"/api/v1/quant/trader/deployments/{d['id']}/oms-intents", json={"weights_hash": p["weights_hash"]})
    assert [i["created"] for i in r2.json()["ideas"]] == [False, False] and calls["pretrade"] == 2
    assert {i["idea_id"] for i in r1.json()["ideas"]} == {i["idea_id"] for i in r2.json()["ideas"]}
    from api.oms import service
    assert service.list_orders() == []                                # staged ideas only; no OMS order claimed
    orders = c.get("/api/v1/orders").json()["orders"]
    assert {o["state"] for o in orders} == {"Proposed"} and len(orders) == 2


def test_stale_plan_is_refused(env):
    c, d, _ = env
    r = c.post(f"/api/v1/quant/trader/deployments/{d['id']}/oms-intents", json={"weights_hash": "stale"})
    assert r.status_code == 409
