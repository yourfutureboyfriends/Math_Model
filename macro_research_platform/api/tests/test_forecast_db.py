"""Lazy schema creation and the forecast log.

Tables are created on the first connection to any database file — a fresh install or a
test DB must serve empty reads, not "no such table" (13 diagnostics routes 500'd that way)."""
import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    import database.db as d
    monkeypatch.setattr(d, "DB_PATH", tmp_path / "fresh.db")
    yield d


def test_fresh_db_has_every_table_and_reads_are_empty(db):
    from api.services.expected_returns_validation import expected_returns_validator
    df = expected_returns_validator.get_forecast_history()
    assert df.empty and {"expected_return", "realized_return"} <= set(df.columns)
    with db.get_db() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"forecast_history", "regime_history", "conviction_history", "production_predictions",
            "recession_forecast_history", "signal_stack_history", "nowcast_history"} <= tables


def test_tracker_round_trip_on_fresh_db(db):
    from api.services.forecast_tracker import ForecastTracker
    t = ForecastTracker()
    assert t.get_unrealized() == [] and t.get_history() == []
    fid = t.log_regime_forecast("Reflation", 0.6, 0.9, 0.5)
    assert fid > 0
    t.log_regime_forecast("Reflation", 0.7, 0.9, 0.5)
    assert len(t.get_history(model_name=t.REGIME_THRESHOLD)) == 1, "one forecast per model per day"
    assert t.backfill_regime_realized(t.get_history()[0]["forecast_date"], "Reflation") == 1
    assert t.get_regime_comparison() is not None
    pid = t.log_forecast("recession_probit", "2026-01-01", "12M", predicted_value=0.3)
    assert t.update_realized(pid, realized_value=0.0)
    assert t.get_model_accuracy("recession_probit").evaluated == 1


def test_registered_schema_applies_to_new_db(db, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_SCHEMAS", list(db._SCHEMAS))       # keep the probe out of the real registry
    monkeypatch.setattr(db, "_ENSURED", set())
    db.register_schema("CREATE TABLE IF NOT EXISTS probe_table (id INTEGER PRIMARY KEY);")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "second.db")
    with db.get_db() as conn:
        assert conn.execute("SELECT count(*) FROM probe_table").fetchone()[0] == 0


def test_expected_returns_logs_the_decomposition_the_cma_produces(db):
    """Every component the tracker stores must be one api.calculations.cma computed.

    log_expected_returns used to require a regime_premium no producer supplied — the CMA
    decomposes equities as earnings yield + 10Y breakeven inflation over 5 asset classes,
    while the never-read REGIME_PREMIUMS table keyed 11 sectors — so filling the field
    meant attributing an assumption to observed data. The method takes the CMA's own
    components dict instead."""
    from datetime import datetime
    from api.calculations.cma import longterm_forecasts
    from api.services.forecast_tracker import ForecastTracker

    out = longterm_forecasts(
        4.6, datetime(2026, 1, 1), risk_free=3.9, breakeven=2.3,
        earnings_yields={"SPY": 4.0, "IWM": 3.0, "EFA": 5.0, "EEM": 6.0},
        vols={"SPY": 15.0, "IWM": 18.0, "EFA": 16.0, "EEM": 20.0, "AGG": 5.0},
    )
    assert out["available"] and len(out["forecasts"]) == 5

    t = ForecastTracker()
    for f in out["forecasts"]:
        fid = t.log_expected_returns(
            forecast_date="2026-01-01", asset_class=f["assetClass"],
            expected_return=f["expectedReturn"], components=f["components"],
            volatility=f.get("volatility"), sharpe_ratio=f.get("sharpeRatio"),
        )
        assert fid > 0

    by_model = {r["model_name"]: r for r in t.get_history()}
    assert len(by_model) == 5, "one tracked model per asset class"

    for f in out["forecasts"]:
        row = by_model["expected_returns_" + f["assetClass"].lower().replace(" ", "_")]
        stored = row["model_params"]                  # get_forecast_history deserialises
        assert row["horizon"] == "longterm"
        assert stored["components"] == f["components"]
        assert stored["volatility"] == f["volatility"]
        assert stored["sharpe_ratio"] == f["sharpeRatio"]
        assert "regime_premium" not in stored, "the CMA models no regime premium"
        assert row["features_used"] == sorted(f["components"])
        # No producer models forecast uncertainty, so no bounds may be invented.
        assert row["confidence_lower"] is None and row["confidence_upper"] is None
        # Components must actually add up to the logged return (equity = earnings yield +
        # inflation, bond = the 10Y yield), within the rounding cma.py applies.
        assert abs(sum(stored["components"].values()) - row["predicted_value"]) <= 0.051

    for f in out["forecasts"]:                        # a second request the same day
        t.log_expected_returns(
            forecast_date="2026-01-01", asset_class=f["assetClass"],
            expected_return=f["expectedReturn"], components=f["components"],
        )
    assert len(t.get_history()) == 5, "one row per asset per day, not per request"


def test_unavailable_cma_logs_nothing_and_raises_nothing(db):
    """A CMA with no observed inputs must cost the dashboard nothing.

    dashboard_handler iterates the payload's forecasts inline while rendering, so the
    unavailable shape has to yield an empty list rather than an absent key."""
    from api.calculations.cma import longterm_forecasts
    from api.services.forecast_tracker import ForecastTracker

    out = longterm_forecasts(None)
    assert out["available"] is False
    assert "forecasts" in out and out["forecasts"] == [], "the loop must find nothing to log"

    t = ForecastTracker()
    for f in out.get("forecasts", []):                # the handler's own iteration
        t.log_expected_returns(
            forecast_date="2026-01-01", asset_class=f["assetClass"],
            expected_return=f["expectedReturn"], components=f["components"],
        )
    assert t.get_history() == []

