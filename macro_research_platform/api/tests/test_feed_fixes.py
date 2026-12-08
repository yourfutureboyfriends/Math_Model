"""The broken feeds seen failing in the live log (Nov 2026): Portugal's dead country ETF, AAII's bot check, Kalshi's
rate limit, the single aisstream connection taken by test copies, and dead symbols re-asked of Yahoo every refresh."""
from __future__ import annotations

import time

import pandas as pd
import pytest


def test_portugal_uses_its_index_in_usd(monkeypatch):
    from api.marketdata import core, monitors
    assert "PT" not in monitors.COUNTRY_ETFS and monitors.INDEX_IN_USD["PT"][0] == "PSI20.LS"
    days = pd.bdate_range("2025-10-01", periods=300)
    cols = {}
    for sym in sorted({v[0] for v in monitors.COUNTRY_ETFS.values()} | {"PSI20.LS", "EURUSD=X"}):
        cols[(sym, "Close")] = [100.0] * 300
    cols[("PSI20.LS", "Close")] = [5000.0] * 299 + [5100.0]       # +2% in euros on the last day
    cols[("EURUSD=X", "Close")] = [1.10] * 299 + [1.122]           # and the euro +2% against the dollar
    df = pd.DataFrame(cols, index=days)
    df.columns = pd.MultiIndex.from_tuples(df.columns)
    import yfinance as yf
    monkeypatch.setattr(yf, "download", lambda *a, **k: df)
    core._cache.pop("worldmap", None)
    monkeypatch.setattr(core, "_disk_load", lambda key: None)
    out = monitors.world_map_markets()["countries"]
    pt = out["PT"]
    assert pt["proxy"] == "PSI20.LS × EURUSD=X" and pt["price"] == pytest.approx(5100 * 1.122)
    assert pt["change_1d"] == pytest.approx(1.02 * 1.02 - 1)         # both moves, in dollars
    assert out["US"]["proxy"] is None
    core._cache.pop("worldmap", None)


class _Resp:
    def __init__(self, status, content=b"", headers=None, payload=None):
        self.status_code, self.content, self.headers, self._payload = status, content, headers or {}, payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_aaii_bot_check_is_reported_and_not_retried(monkeypatch, tmp_path):
    import requests
    from api import aaii_store
    from api.core import app_db
    from api.marketdata import core, freedata
    monkeypatch.setattr(app_db, "app_db_path", lambda: str(tmp_path / "app.db"))      # never the real database
    aaii_store._ready.clear()
    from api.marketdata.core import Upstream
    assert freedata.is_spreadsheet(b"\xd0\xcf\x11\xe0rest") and freedata.is_spreadsheet(b"PK\x03\x04")
    assert not freedata.is_spreadsheet(b"<html style=")
    calls = []
    monkeypatch.setattr(requests, "get", lambda *a, **k: calls.append(1) or _Resp(200, b"<html>bot check</html>"))
    monkeypatch.setattr(core, "_disk_load", lambda key: None)
    core._cache.pop("free:aaii", None)
    freedata._aaii_blocked_at.clear()
    with pytest.raises(Upstream, match="refuses automated downloads.*by hand"):
        freedata.aaii_sentiment()
    with pytest.raises(Upstream, match="next try"):
        freedata.aaii_sentiment()
    assert len(calls) == 1                                           # backed off: not asked again
    freedata._aaii_blocked_at.clear()
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(403, b"<html>"))
    with pytest.raises(Upstream, match="HTTP 403"):
        freedata.aaii_sentiment()
    freedata._aaii_blocked_at.clear()


def test_kalshi_backs_off_and_keeps_last_events(monkeypatch):
    import requests
    from api.marketdata import edge
    edge._kalshi.update(until=0.0, events=[], at=None)
    good = {"events": [{"title": "Fed decision", "markets": [{"yes_sub_title": "Hold", "last_price_dollars": "0.8",
                                                             "previous_price_dollars": "0.7", "volume_24h": 10, "close_time": "2026-12-10"}]}]}
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(200, payload=good))
    ev, note = edge.kalshi_events(pause=0)
    assert note is None and len(ev) == len(edge.KALSHI_SERIES) and ev[0]["markets"][0]["yes"] == 0.8
    calls = []
    monkeypatch.setattr(requests, "get", lambda *a, **k: calls.append(1) or _Resp(429, headers={"Retry-After": "60"}))
    ev2, note2 = edge.kalshi_events(pause=0)
    assert len(calls) == 1 and "slow down" in note2 and ev2 == ev                  # stopped at once, last good events
    assert edge._kalshi["until"] - time.time() > 800                               # at least 15 minutes
    edge.kalshi_events(pause=0)
    assert len(calls) == 1                                                         # still backing off
    edge._kalshi.update(until=0.0, events=[], at=None)


def test_test_copies_leave_the_single_ais_connection_alone(monkeypatch):
    from api.marketdata import tracking
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "x")
    monkeypatch.delenv("AIS_COLLECTOR", raising=False)
    assert tracking._collector_allowed() is False
    monkeypatch.setenv("AIS_COLLECTOR", "1")
    assert tracking._collector_allowed() is True
    monkeypatch.delenv("AIS_COLLECTOR")
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    monkeypatch.setenv("MACRO_NO_BACKGROUND", "1")
    assert tracking._collector_allowed() is False
    monkeypatch.delenv("MACRO_NO_BACKGROUND")
    assert tracking._collector_allowed() is True
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    monkeypatch.setenv("MACRO_NO_BACKGROUND", "1")
    monkeypatch.setattr(tracking, "_collector", None)
    assert tracking.ais_collector() is None                                        # no connection opened


def test_dead_symbols_are_not_asked_again(monkeypatch):
    from api.marketdata import core
    from api.marketdata.core import NotFound, Upstream
    calls = []
    monkeypatch.setattr(core, "yahoo_call", lambda fn: calls.append(1) or {})
    monkeypatch.setattr(core, "_disk_load", lambda key: None)
    core._not_found.pop("ZZDEAD", None)
    core._cache.pop("info:ZZDEAD", None)
    with pytest.raises(NotFound):
        core._info("ZZDEAD")
    with pytest.raises(NotFound):
        core._info("ZZDEAD")
    assert len(calls) == 1
    # a temporary failure is not remembered
    def busy(fn):
        calls.append(1)
        raise Upstream("busy")
    monkeypatch.setattr(core, "yahoo_call", busy)
    core._cache.pop("info:ZZBUSY", None)
    for _ in range(2):
        with pytest.raises(Upstream):
            core._info("ZZBUSY")
    assert len(calls) == 3 and "ZZBUSY" not in core._not_found
    core._not_found.pop("ZZDEAD", None)
