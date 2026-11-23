"""GDP nowcast error band and release-calendar position (api/handlers/dashboard_sections.py)."""
from datetime import datetime

from api.handlers.dashboard_sections import gdpnow_error_stats, release_calendar_position


def test_error_stats_exclude_covid_and_need_twelve_quarters():
    pairs = [(f"20{10 + i // 4}Q{i % 4 + 1}", 2.0 + (1 if i % 2 else -1), 2.0) for i in range(12)]
    st = gdpnow_error_stats(pairs)
    assert st["rmse_pp"] == 1.0 and st["bias_pp"] == 0.0 and st["quarters"] == 12
    assert gdpnow_error_stats(pairs[:11]) is None
    assert gdpnow_error_stats(pairs[:11] + [("2020Q2", -30.0, -28.0)]) is None


def test_release_calendar_position():
    p = release_calendar_position("2026Q4", datetime(2026, 11, 23))
    assert p["quarter_start"] == "2026-10-01" and p["quarter_end"] == "2026-12-31"
    assert p["advance_estimate_approx"] == "2027-01-29" and p["days_into_quarter"] == 53
    assert 0 < p["share_of_window_elapsed"] < 1
    assert release_calendar_position(None, datetime(2026, 1, 1)) is None
