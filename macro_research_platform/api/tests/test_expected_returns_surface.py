"""The expected-return accuracy surface must say why it has nothing to score.

/api/diagnostics/expected-returns/sector-metrics returned a populated-looking body --
eleven sectors, a count, and a metrics dict per sector -- with every metric null, because
expected_returns_history has no automatic writer. The forecasts the dashboard logs and
scores go to forecast_history over five CMA asset classes, not these eleven sector ETFs,
so the zero is structural. "Insufficient data" reads as "not yet"; this says otherwise.
"""
import asyncio

import pytest

import api.diagnostics as diag
from api.services.expected_returns_validation import expected_returns_validator as v


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    """Keep every read and write off the live database/macro_platform.db."""
    import database.db as d
    monkeypatch.setattr(d, "DB_PATH", tmp_path / "er.db")
    yield d


def _log(sector="XLK", n=3, realized=False):
    for i in range(n):
        date = f"2024-{i + 1:02d}-01"
        v.log_forecast(date=date, sector=sector, expected_return=0.05 + i * 0.001,
                       components={"earnings_yield": 0.04}, regime="Goldilocks")
        if realized:
            assert v.update_realized_return(date=date, sector=sector,
                                            realized_return=0.06 + i * 0.002)


def _all():
    return asyncio.run(diag.expected_returns_sector_metrics())


def _one(sector):
    return asyncio.run(diag.expected_returns_sector_metrics(sector=sector))


def test_an_empty_table_reports_unavailable():
    out = _all()
    assert out["available"] is False
    assert out["evaluated"] == 0
    assert "no scored observations" in out["reason"]


def test_logged_but_never_scored_is_unavailable_and_names_the_cause():
    """The live shape: rows exist, none has a realized value. The old body was
    indistinguishable from a validator that had simply not run yet."""
    _log(n=3)
    out = _all()
    assert out["count"] > 0, "the logged sector is present"
    assert out["evaluated"] == 0
    assert out["available"] is False
    assert "manual log-forecast" in out["reason"]
    assert "forecast_history" in out["reason"]

    xlk = out["sectors"]["XLK"]
    assert xlk["n_forecasts"] == 3 and xlk["n_evaluated"] == 0
    # Null, never zero: a zero correlation would read as a measured result.
    for field in ("correlation", "rmse", "mae", "directional_hit_rate", "bias"):
        assert xlk[field] is None, field


def test_scored_observations_report_available_and_carry_no_reason():
    _log(n=12, realized=True)
    out = _all()
    assert out["evaluated"] == 12
    assert out["available"] is True
    assert "reason" not in out
    assert out["sectors"]["XLK"]["correlation"] is not None


def test_the_single_sector_branch_carries_the_same_verdict():
    # Distinct sectors: update_realized_return keys on date+sector, so sharing one would
    # score the unscored rows too and the two verdicts could not be told apart.
    _log(sector="XLK", n=3)
    _log(sector="XLF", n=12, realized=True)

    unscored = _one("XLK")
    assert unscored["available"] is False
    assert "no scored observations" in unscored["reason"]

    scored = _one("XLF")
    assert scored["available"] is True
    assert "reason" not in scored
    assert scored["metrics"]["n_evaluated"] == 12


def test_a_sector_with_no_rows_at_all_is_unavailable():
    """The validator enumerates a fixed sector list, so an unknown sector still yields a
    metrics object -- with every figure null, which the verdict has to agree with."""
    out = _one("XLU")
    assert out["available"] is False
    assert "no scored observations" in out["reason"]
    assert out["metrics"]["n_evaluated"] == 0
    assert out["metrics"]["correlation"] is None
