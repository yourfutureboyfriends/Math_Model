"""GDP nowcast error band and release-calendar position (api/handlers/dashboard_sections.py)."""
from datetime import datetime

from api.handlers.dashboard_sections import (gdpnow_error_stats, gdpnow_vintage_rows, horizon_error_band,
                                             release_calendar_position)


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


def test_vintage_rows_score_against_the_advance_estimate():
    gdp = [("2024-04-25", "2024-01-01", 1.6), ("2024-05-30", "2024-01-01", 1.3), ("2024-07-25", "2024-04-01", 2.8),
           ("2020-10-29", "2020-07-01", 33.1)]
    now = [("2016-05-17", "2011-07-01", 3.0),                                   # back-filled history: left out
           ("2024-02-01", "2024-01-01", 3.0), ("2024-04-20", "2024-01-01", 2.0),
           ("2024-04-26", "2024-01-01", 1.5),                                   # after the advance estimate: left out
           ("2020-10-20", "2020-07-01", 35.0)]                                  # COVID quarter: left out
    rows = gdpnow_vintage_rows(now, gdp)
    assert [(r["days"], round(r["e_adv"], 2), round(r["e_cur"], 2)) for r in rows] == [(84, 1.4, 1.7), (5, 0.4, 0.7)]


def test_horizon_band_is_bias_adjusted_and_needs_enough_quarters():
    rows = [{"quarter": f"20{10 + i // 4}-{3 * (i % 4) + 1:02d}-01", "days": 60 + (i % 5) - 2, "e_adv": 1.0 + (1 if i % 2 else -1),
             "e_cur": 1.0} for i in range(48)]
    b = horizon_error_band(rows, 60, 2.9)
    assert b["bias_pp"] == 1.0 and b["rmse_pp"] == round(2 ** 0.5, 2)                  # errors 0 and 2: mean 1, RMS √2
    assert b["centre"] == 1.9 and b["low"] == round(1.9 - b["rmse_pp"], 2) and b["quarters"] == 48
    assert horizon_error_band(rows, 120, 2.9) is None                                     # nothing that far out
    assert horizon_error_band(rows[:30], 60, 2.9, min_estimates=40) is None
