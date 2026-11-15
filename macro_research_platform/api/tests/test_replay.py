"""Historical bar replay: no look-ahead, deterministic rebuild, documented fills and the stop-first ambiguity rule."""
import pytest

from api.oms.replay import Params, Replay, rebuild

B = [{"t": f"2026-01-{i + 1:02d}", "o": o, "h": h, "l": l, "c": c} for i, (o, h, l, c) in enumerate([
    (100, 101, 99, 100), (100, 102, 99, 101), (101, 103, 100, 102), (102, 110, 90, 100), (100, 101, 95, 96)])]
P = Params(cash=10_000, half_spread_bps=0, slippage_bps=0, fee_bps=0)


def test_no_future_bars_and_fills_start_next_bar():
    r = Replay(B, P, start=1)
    assert len(r.visible()) == 2 and r.visible()[-1]["t"] == "2026-01-02"
    r.place("BUY", 10)
    assert r.snapshot()["position"] == 0                     # nothing fills on the bar it was placed
    f = r.step()
    assert f[0]["price"] == 101 and f[0]["bar"] == "2026-01-03" and len(r.visible()) == 3


def test_limit_gap_fills_at_open_and_stop_is_not_guaranteed():
    r = Replay(B, P, start=0)
    r.place("BUY", 1, "limit", limit=101.5)
    assert r.step()[0]["price"] == 100                        # open below the limit: the open
    r2 = Replay(B, Params(cash=1e4, half_spread_bps=0, slippage_bps=10, fee_bps=0), start=3)
    r2.place("SELL", 1, "stop", stop=99.0)
    assert r2.step()[0]["price"] == pytest.approx(99.0 * 0.999)   # stop price plus slippage, not the stop


def test_same_bar_stop_and_target_is_stop_first_and_flagged():
    r = Replay(B, P, start=1)
    r.place("BUY", 10, take_profit=108, stop_loss=92)
    r.step()                                                  # entry fills on bar 3 at 101
    f = r.step()                                              # bar 4: range 90–110 contains both
    assert len(f) == 1 and f[0]["role"] == "stop_loss" and f[0]["ambiguous"] and f[0]["price"] == 92
    s = r.snapshot()
    assert s["position"] == 0 and s["realized"] == pytest.approx(10 * (92 - 101))
    assert any(o["role"] == "take_profit" and o["state"] == "cancelled" for o in s["orders"])


def test_rebuild_is_deterministic():
    r = Replay(B, Params(), start=0)
    r.place("BUY", 5)
    r.step(2)
    r.place("SELL", 5, "limit", limit=103)
    r.step(2)
    again = rebuild(B, Params(), 0, r.log)
    assert again.snapshot() == r.snapshot()


def test_fees_and_spread_are_explicit():
    r = Replay(B, Params(cash=10_000, half_spread_bps=10, slippage_bps=0, fee_bps=5, fee_per_order=1), start=0)
    r.place("BUY", 10)
    f = r.step()[0]
    assert f["price"] == pytest.approx(100 * 1.001) and f["fee"] == pytest.approx(10 * 100.1 * 5e-4 + 1)
    with pytest.raises(ValueError):
        r.place("BUY", 1, "stop_limit")


def test_replay_over_http_is_isolated_and_never_returns_future_bars(tmp_path, monkeypatch):
    """A replay session places and fills orders only in its own account: no OMS intents, no blotter trades, no
    positions; every response carries bars up to the cursor only."""
    from fastapi.testclient import TestClient
    import api.core.auth as auth
    from api import blotter_store, funds, market_bars, portfolio_store
    from api.core import accounts
    from api.oms import service
    path = str(tmp_path / "r.db")
    monkeypatch.setattr(funds, "db_path", lambda fund_id=None: path)
    monkeypatch.setattr(auth, "get_db_path", lambda: path)
    accounts.invalidate_cache(); accounts.migrate()
    accounts.set_password("analyst", "Replay-analyst-Pass-2026!x")
    bars = [{"t": f"2026-02-{i + 1:02d}", "o": 100 + i, "h": 101 + i, "l": 99 + i, "c": 100.5 + i, "v": 1000} for i in range(20)]
    monkeypatch.setattr(market_bars, "bars", lambda s, i="1d", p="1y", **k: {"symbol": s, "bars": bars, "adjusted": True})
    from api.main import app
    c = TestClient(app); c.headers["Authorization"] = f"Bearer {accounts.issue_token(accounts.get_user('analyst'))}"
    s = c.post("/api/v1/replay", json={"symbol": "SPY", "start_index": 5}).json()
    assert len(s["visible_bars"]) == 6 and s["visible_bars"][-1]["t"] == "2026-02-06" and s["adjusted"] is True
    s = c.post(f"/api/v1/replay/{s['id']}/act", json={"a": "place", "side": "BUY", "quantity": 10}).json()
    s = c.post(f"/api/v1/replay/{s['id']}/act", json={"a": "step", "n": 3}).json()
    assert len(s["visible_bars"]) == 9 and all(b["t"] <= s["state"]["bar"]["t"] for b in s["visible_bars"])
    assert s["state"]["position"] == 10 and s["state"]["fills"][0]["bar"] == "2026-02-07"
    again = c.get(f"/api/v1/replay/{s['id']}").json()
    assert again["state"] == s["state"] and len(again["visible_bars"]) == 9
    assert "2026-02-20" not in str(again)                                          # no future bar anywhere in the payload
    blotter_store.init_db(); service.init_db()
    assert service.list_orders() == [] and blotter_store.list_trades() == [] and portfolio_store.list_positions(None) == []
    accounts.invalidate_cache()


def test_replay_module_has_no_route_to_brokers_or_the_fund_ledger():
    import ast, inspect
    from api.oms import replay
    tree = ast.parse(inspect.getsource(replay))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m and ("adapters" in m or "service" in m or "blotter" in m or "brokerage" in m or "execution" in m)
                   for m in imported), imported
