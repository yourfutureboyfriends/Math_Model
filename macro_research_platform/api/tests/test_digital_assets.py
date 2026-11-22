from unittest.mock import Mock

import requests

from api.marketdata import flows


def test_perpetuals_keep_other_contract_when_venue_request_fails(monkeypatch):
    monkeypatch.setattr(flows, "_cached", lambda key, ttl, load: load())

    def ticker(url, *, params, timeout):
        if params["instrument_name"] == "BTC-PERPETUAL":
            raise requests.Timeout()
        return Mock(json=lambda: {"result": {"mark_price": 2000, "funding_8h": 0,
                                             "open_interest": 15000, "timestamp": 1800000000000}})

    monkeypatch.setattr(flows, "_get", ticker)
    bitcoin, ether = flows.perpetuals()["rows"]
    assert bitcoin == {"instrument": "BTC-PERPETUAL"}
    assert ether["instrument"] == "ETH-PERPETUAL"
    assert ether["funding"] == 0
    assert ether["interest"] == 15000


def test_dex_volume_keeps_missing_week_distinct_from_zero(monkeypatch):
    monkeypatch.setattr(flows, "_cached", lambda key, ttl, load: load())
    monkeypatch.setattr(flows, "_get", lambda url, **kw: Mock(json=lambda: {"total24h": 0}))
    assert flows.dex_volume("base") == {"day": 0, "week": None}


def test_perpetuals_derivatives_metrics_and_signal(monkeypatch):
    monkeypatch.setattr(flows, "_cached", lambda key, ttl, load: load())

    def ticker(url, *, params, timeout):
        # 8h funding = 0.0002 -> 0.0002 * 3 * 365 * 100 = 21.9% APR -> CASH_AND_CARRY
        return Mock(json=lambda: {"result": {
            "mark_price": 60500.0, "index_price": 60000.0, "funding_8h": 0.0002,
            "open_interest": 500000, "timestamp": 1800000000000
        }})

    monkeypatch.setattr(flows, "_get", ticker)
    rows = flows.perpetuals()["rows"]
    assert len(rows) == 2
    btc = rows[0]
    assert btc["annualized_funding_pct"] == 21.9
    assert btc["basis_usd"] == 500.0
    assert round(btc["basis_pct"], 2) == 0.83
    assert btc["signal"] == "CASH_AND_CARRY"

