"""Reconcile the two pilot books against immutable, fund-linked quant closes."""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import config, portfolio_store
from api.quant import store
from api.routers.macro_studio import router


def test_linked_gilt_retried_trade(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path}/pilot.db")
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    path = "/api/v1/macro-studio/uk-events"
    dep = store.deploy("pm", "UK model", {}, "2026-01-01", 100000, None, {})
    did = dep["id"]
    store.link_deployment(did, "main", None)
    store.log_decision(
        did,
        "2026-01-02",
        {},
        None,
        None,
        "2026-01-02T12:00:00+00:00",
        {
            "account_currency": "GBP",
            "calendar_group": "LSE",
            "execution": {"convention": "next_open"},
            "costs": {"cost_bps": 10},
        },
    )
    for day, nav in [("2026-01-05", 100000), ("2026-01-07", 100150)]:
        store.ledger_insert(
            did,
            day,
            {
                "status": "final",
                "nav": nav,
                "holdings": {"IGLT.L": 100},
                "valuation": {
                    "IGLT.L": {"close_account": 12 if day.endswith("05") else 11}
                },
            },
            day,
        )
    event = dict(event="Bank of England", release="2026-01-06T12:00:00Z")

    class Clock(datetime):
        instant = "2026-01-05T17:00:00+00:00"

        @classmethod
        def now(cls, tz=timezone.utc):
            return datetime.fromisoformat(cls.instant).astimezone(tz)

    from api.macro_studio import pilot

    monkeypatch.setattr(pilot, "datetime", Clock)

    snapshots = client.get("/api/v1/macro-studio/uk-opening-snapshots").json()
    assert snapshots[0]["id"] == did and snapshots[0]["holdings"]["IGLT.L"] == 100

    def post(kind, token=None, **fields):
        response = client.post(
            f"{path}/{token or uuid4()}", json=dict(event, kind=kind, **fields)
        )
        assert response.status_code == 200, response.text

    def record():
        return client.get(path).json()[0]

    post(
        "forecast",
        deployment_id=did,
        symbol="IGLT.L",
        baseline=100,
        tilt=-10,
        source="Test close",
        observed="2026-01-05T16:30:00Z",
        cost_bps=10,
        forecast=4,
        duration=7,
        price=12,
        capital=100000,
        invalidation="New inflation high",
        baseline_source="Frozen quant ledger",
        market_pricing="Test curve",
    )
    version = record()["history"][0]["id"]
    token = uuid4()
    for _ in range(2):
        post(
            "decision",
            token,
            version=version,
            action="trade",
            rationale="Reduce duration",
        )
    assert len(portfolio_store.list_trade_ideas()) == 1
    Clock.instant = "2026-01-06T08:01:00+00:00"
    post("fill", observed="2026-01-06T08:00:00Z", value=12, source="Test open")
    assert record()["review"]["increment_gbp"] is None
    assert portfolio_store.list_trade_ideas()[0]["state"] == "Closed"
    Clock.instant = "2026-01-07T17:00:00+00:00"
    post("mark", observed="2026-01-07T16:30:00Z", value=11, source="Test close")
    review = record()["review"]
    assert round(review["increment_gbp"], 2) == 9.88
    assert review["quant_book_gbp"] == 150
    assert round(review["combined_book_gbp"], 2) == 159.88


def test_sourced_gilt_marks(monkeypatch):
    from api.macro_studio import gilt_marks
    from datetime import timedelta

    close = datetime(2026, 1, 5, 16, 30, tzinfo=timezone.utc)
    future = datetime.now(timezone.utc) + timedelta(days=2)
    daily = {
        "meta": {
            "currency": "GBp",
            "regularMarketPrice": 1255,
            "regularMarketTime": close.timestamp(),
        },
        "timestamp": [close.timestamp(), future.timestamp()],
        "indicators": {"quote": [{"close": [1250, 9999]}]},
    }
    calendar = {
        "meta": {
            "tradingPeriods": [
                [{"end": close.timestamp()}],
                [{"end": future.timestamp()}],
            ]
        }
    }
    monkeypatch.setattr(
        gilt_marks, "_chart", lambda interval: daily if interval == "1d" else calendar
    )
    assert gilt_marks.gilt_mark()["value"] == 12.55
    bar = gilt_marks.gilt_mark(closing=True)
    assert bar["value"] == 12.50
    assert bar["observed"] == close.isoformat()
