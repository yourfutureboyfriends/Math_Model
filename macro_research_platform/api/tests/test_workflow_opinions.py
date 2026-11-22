from datetime import date, timedelta

from api.ml.workflow_opinions import estimate


def test_prequential_estimate_does_not_use_future_or_duplicate_days():
    cutoff = date(2026, 11, 21)
    rows = [((cutoff - timedelta(days=30-i)).isoformat(), (-1)**i) for i in range(30)]
    expected = estimate(rows, cutoff)
    assert expected["days"] == 30 and expected["evaluated"] == 22
    assert expected["forecast"] is not None and expected["mae"] < expected["baseline_mae"]
    assert estimate(rows + rows + [(cutoff.isoformat(), 10000)], cutoff) == expected


def test_zero_and_missing_history_are_distinct():
    assert estimate([])["latest"] is None
    row = estimate([("2020-01-01", 0)])
    assert row["latest"] == 0 and row["forecast"] is None
