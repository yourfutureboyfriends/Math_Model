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
            proxy=f["proxy"],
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
        assert stored["proxy"] == f["proxy"], "the row must name what gets scored"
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
            proxy=f["proxy"],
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
            proxy=f["proxy"],
        )
    assert t.get_history() == []


WEIGHTS = {"stocks": 0.42, "bonds": 0.38, "commodities": 0.20}


def test_allocation_records_the_method_that_produced_it(db):
    """The method was hardcoded to "risk_parity" while the producer is inverse 60d-vol
    weighting, which ignores correlation and so is not risk parity."""
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    assert t.log_portfolio_allocation(
        forecast_date="2026-01-01", weights=WEIGHTS, method="inverse_vol",
        regime="Reflation",
    ) > 0

    row = t.get_history(model_name=t.PORTFOLIO_ALLOCATION)[0]
    params = row["model_params"]
    assert params["method"] == "inverse_vol"
    assert params["method"] != "risk_parity", "the producer does not balance risk contributions"
    assert params["weights"] == WEIGHTS
    assert params["regime"] == "Reflation"
    assert row["features_used"] == sorted(WEIGHTS)


def test_allocation_is_a_state_not_a_prediction(db):
    """It logged horizon "1M" with predicted_class "rebalance", a claim that a rebalance
    happens within a month that no producer computes."""
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    t.log_portfolio_allocation(forecast_date="2026-01-01", weights=WEIGHTS,
                               method="inverse_vol")
    row = t.get_history(model_name=t.PORTFOLIO_ALLOCATION)[0]
    assert row["horizon"] == "current"
    assert row["predicted_class"] is None
    assert row["predicted_value"] is None


def test_allocation_omits_metrics_no_producer_supplied(db):
    """An absent risk figure stays absent rather than becoming a zero or a guess."""
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    t.log_portfolio_allocation(forecast_date="2026-01-01", weights=WEIGHTS,
                               method="inverse_vol")
    params = t.get_history(model_name=t.PORTFOLIO_ALLOCATION)[0]["model_params"]
    for absent in ("risk_contributions", "target_volatility", "actual_volatility",
                   "diversification_ratio", "regime"):
        assert absent not in params, f"{absent} was invented"

    t.log_portfolio_allocation(forecast_date="2026-01-02", weights=WEIGHTS,
                               method="inverse_vol", actual_volatility=9.4)
    kept = t.get_history(model_name=t.PORTFOLIO_ALLOCATION, horizon="current")
    assert any(r["model_params"].get("actual_volatility") == 9.4 for r in kept), \
        "a metric the producer did supply must be kept"


def test_allocation_keeps_one_row_per_day(db):
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    for _ in range(3):
        t.log_portfolio_allocation(forecast_date="2026-01-01", weights=WEIGHTS,
                                   method="inverse_vol")
    assert len(t.get_history(model_name=t.PORTFOLIO_ALLOCATION)) == 1


def test_matured_expected_return_is_scored_against_the_proxy(db):
    """A forecast whose year has closed is scored, on the same annualized basis."""
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    t.log_expected_returns(
        forecast_date="2025-01-02", asset_class="US Large Cap", expected_return=6.3,
        components={"earnings_yield": 4.0, "inflation": 2.3}, proxy="SPY",
    )
    # The window runs to the first trading day on or after 2026-01-02, so 368 days.
    prices = {"SPY": {"2025-01-02": 100.0, "2025-06-30": 104.0, "2026-01-05": 110.0}}

    assert t.backfill_expected_returns_realized(prices, as_of="2026-01-05") == 1

    row = t.get_history()[0]
    raw = (110.0 / 100.0 - 1.0) * 100.0               # 10% over 368 days
    assert row["realized_value"] < raw, "a 368-day return must be annualized down"
    assert 9.8 < row["realized_value"] < raw
    assert round(row["forecast_error"], 4) == round(row["realized_value"] - 6.3, 4)
    assert row["directional_hit"] == 1, "both figures are positive returns"

    acc = t.get_model_accuracy("expected_returns_us_large_cap")
    assert acc.evaluated == 1 and acc.mae is not None and acc.bias is not None


def test_immature_expected_return_is_left_unscored(db):
    """Nothing is scored before its year closes, even with prices already spanning it."""
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    t.log_expected_returns(
        forecast_date="2026-01-02", asset_class="US Large Cap", expected_return=6.3,
        components={"earnings_yield": 4.0, "inflation": 2.3}, proxy="SPY",
    )
    # The whole window is supplied, so only the maturity rule can be holding this back.
    # Ten months in, a partial return could otherwise be filed as though it were the
    # year the CMA was making a claim about.
    prices = {"SPY": {"2026-01-02": 100.0, "2026-11-01": 112.0, "2027-01-05": 118.0}}

    assert t.backfill_expected_returns_realized(prices, as_of="2026-11-12") == 0
    row = t.get_history()[0]
    assert row["realized_value"] is None and row["forecast_error"] is None
    assert t.get_model_accuracy("expected_returns_us_large_cap").evaluated == 0

    # The same row, from the same prices, scores once the year has actually closed --
    # so the wait defers the measurement rather than losing it.
    assert t.backfill_expected_returns_realized(prices, as_of="2027-01-05") == 1
    assert t.get_history()[0]["realized_value"] is not None


def test_backfill_survives_a_missing_proxy_and_scores_once(db):
    """An absent proxy is skipped, not fatal; a scored row is never scored twice."""
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    for asset_class, proxy in (("US Large Cap", "SPY"), ("US Bonds", "AGG")):
        t.log_expected_returns(
            forecast_date="2025-01-02", asset_class=asset_class, expected_return=5.0,
            components={"earnings_yield": 4.0, "inflation": 2.3}, proxy=proxy,
        )
    prices = {"SPY": {"2025-01-02": 100.0, "2026-01-05": 110.0}}   # no AGG at all

    assert t.backfill_expected_returns_realized(prices, as_of="2026-01-05") == 1
    assert t.backfill_expected_returns_realized(prices, as_of="2026-01-06") == 0, \
        "a scored row is not scored again, and an unscorable one is not forced"

    scored = {r["model_name"]: r["realized_value"] for r in t.get_history()}
    assert scored["expected_returns_us_bonds"] is None
    assert scored["expected_returns_us_large_cap"] is not None


def test_backfill_touches_no_other_model(db):
    """Only CMA rows may be selected; every other forecast keeps its realized fields."""
    from api.services.forecast_tracker import ForecastTracker

    t = ForecastTracker()
    t.log_expected_returns(
        forecast_date="2025-01-02", asset_class="US Large Cap", expected_return=6.3,
        components={"earnings_yield": 4.0, "inflation": 2.3}, proxy="SPY",
    )
    t.log_regime_forecast("Reflation", 0.6, 0.9, 0.5)
    t.log_forecast("recession_probit", "2025-01-02", "12M", predicted_value=0.3)
    prices = {"SPY": {"2025-01-02": 100.0, "2026-01-05": 110.0}}

    assert t.backfill_expected_returns_realized(prices, as_of="2026-01-05") == 1
    for row in t.get_history():
        if not row["model_name"].startswith("expected_returns_"):
            assert row["realized_value"] is None, f"{row['model_name']} was scored"
            assert row["realized_class"] is None, f"{row['model_name']} was classified"

