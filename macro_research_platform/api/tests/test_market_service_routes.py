"""The price and regime service methods must be reachable through a route, and a route
with no data behind it must say so rather than return a success-shaped empty answer."""
import pytest
from fastapi.testclient import TestClient

from api.repository.market_repository import market_repository
from api.services.price_service import price_service


@pytest.fixture(scope="module")
def client():
    from api.main import app

    with TestClient(app) as c:
        yield c


def test_price_with_change_delegates_to_get_change_pct(monkeypatch):
    # get_price_with_change used to reach into the repository directly, leaving
    # get_change_pct with no caller at all.
    called = []
    monkeypatch.setattr(market_repository, "get_price", lambda s: 100.0)
    monkeypatch.setattr(price_service, "get_change_pct", lambda s: called.append(s) or 2.0)

    out = price_service.get_price_with_change("SPY")

    assert called == ["SPY"]
    assert out["change_pct"] == 2.0
    assert out["change_abs"] == pytest.approx(2.0)


def test_market_summary_reports_breadth_from_the_repository(client, monkeypatch):
    monkeypatch.setattr(market_repository, "get_all_prices",
                        lambda: {"SPY": 100.0, "QQQ": 200.0, "TLT": 50.0})
    monkeypatch.setattr(market_repository, "get_changes",
                        lambda: {"SPY": 1.0, "QQQ": -2.0, "TLT": None})
    monkeypatch.setattr(market_repository, "is_fresh", lambda: True)

    r = client.get("/api/market/summary")
    assert r.status_code == 200
    body = r.json()

    assert body["available"] is True
    assert body["symbols_tracked"] == 3
    # A None change is neither an advancer nor a decliner, and must not skew the average.
    assert body["advancers"] == 1
    assert body["decliners"] == 1
    assert body["avg_change_pct"] == pytest.approx(-0.5)
    assert isinstance(body["market_open"], bool)


def test_market_summary_says_when_there_is_no_price_data(client, monkeypatch):
    monkeypatch.setattr(market_repository, "get_all_prices", lambda: {})

    body = client.get("/api/market/summary").json()

    assert body["available"] is False
    assert body["reason"]
    assert "advancers" not in body, "an empty summary must not invent breadth numbers"


def test_symbol_analytics_computes_percentile_and_volatility(client, monkeypatch):
    from api import market_bars as mb

    closes = [100.0, 110.0, 105.0, 120.0]
    bars = [{"t": f"2026-01-0{i + 1}", "o": c, "h": c, "l": c, "c": c, "v": 1.0}
            for i, c in enumerate(closes)]
    monkeypatch.setattr(mb, "bars", lambda *a, **k: {
        "symbol": "SPY", "interval": "1d", "period": "1y", "currency": "USD", "bars": bars})
    monkeypatch.setattr(market_repository, "get_price", lambda s: 120.0)

    body = client.get("/api/market/SPY/analytics").json()

    assert body["bars"] == 4
    assert body["last_close"] == 120.0
    # three of the four closes sit below the tracked price
    assert body["percentile_in_range"] == pytest.approx(75.0)
    assert body["percentile_basis"] == "tracked_price"
    assert body["realized_volatility_pct"] is not None
    assert body["realized_volatility_pct"] > 0


def test_symbol_analytics_names_an_untracked_symbol_instead_of_guessing(client, monkeypatch):
    from api import market_bars as mb

    closes = [10.0, 11.0, 12.0]
    bars = [{"t": f"2026-01-0{i + 1}", "o": c, "h": c, "l": c, "c": c, "v": 1.0}
            for i, c in enumerate(closes)]
    monkeypatch.setattr(mb, "bars", lambda *a, **k: {
        "symbol": "ZZZZ", "interval": "1d", "period": "1y", "currency": "USD", "bars": bars})
    monkeypatch.setattr(market_repository, "get_price", lambda s: None)

    body = client.get("/api/market/ZZZZ/analytics").json()

    assert body["percentile_in_range"] is None
    assert "not tracked" in body["percentile_basis"]
    # volatility needs no repository price, so it must still be computed
    assert body["realized_volatility_pct"] is not None


def test_symbol_analytics_returns_null_volatility_when_bars_are_too_few(client, monkeypatch):
    from api import market_bars as mb

    # Two closes yield one daily change; realized volatility is undefined on a single
    # observation, so it must come back null rather than as a fabricated zero.
    bars = [{"t": f"2026-01-0{i + 1}", "o": c, "h": c, "l": c, "c": c, "v": 1.0}
            for i, c in enumerate([10.0, 11.0])]
    monkeypatch.setattr(mb, "bars", lambda *a, **k: {
        "symbol": "SPY", "interval": "1d", "period": "1y", "currency": "USD", "bars": bars})
    monkeypatch.setattr(market_repository, "get_price", lambda s: 11.0)

    body = client.get("/api/market/SPY/analytics").json()

    assert body["bars"] == 2
    assert body["realized_volatility_pct"] is None


def test_regime_playbook_answers_for_the_current_regime(client):
    body = client.get("/api/v1/regime-playbook").json()

    if not body["available"]:
        pytest.skip(f"regime classification unavailable: {body.get('reason')}")
    assert body["sector_recommendations"]
    assert body["factor_bias"] is not None
    assert body["factor_bias_note"] is None


def test_regime_playbook_answers_for_an_explicit_regime(client):
    body = client.get("/api/v1/regime-playbook", params={"regime": "recession"}).json()

    assert body["available"] is True
    assert body["regime"] == "Recession"
    assert {r["sector"] for r in body["sector_recommendations"]} >= {"Utilities", "Consumer Staples"}
    # Factor bias describes the CURRENT regime, so it must not be shown as Recession's
    # unless Recession is current.
    current = (body["current"] or {}).get("current")
    if current != "Recession":
        assert body["factor_bias"] is None
        assert body["factor_bias_note"]


def test_regime_playbook_rejects_an_unknown_regime(client):
    body = client.get("/api/v1/regime-playbook", params={"regime": "nope"}).json()

    assert body["available"] is False
    assert "Recession" in body["allowed"]
