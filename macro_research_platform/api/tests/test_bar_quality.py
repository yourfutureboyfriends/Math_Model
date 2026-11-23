"""Holiday and placeholder bars are excluded from US-session histories (api/market_dates.py)."""
from datetime import date

import pandas as pd

from api import market_dates as md


def test_nyse_holidays_2026():
    h = md.nyse_holidays(2026)
    for d in ("2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
              "2026-09-07", "2026-11-26", "2026-12-25"):
        assert date.fromisoformat(d) in h, d
    assert len(h) == 10 and date(2026, 10, 12) not in h          # Columbus Day: markets open


def test_new_year_on_saturday_is_not_observed_on_friday():
    assert date(2021, 12, 31) not in md.nyse_holidays(2022) and date(2021, 12, 31) not in md.nyse_holidays(2021)


def _frame(rows):
    idx = pd.DatetimeIndex([r[0] for r in rows])
    return pd.DataFrame([r[1:] for r in rows], index=idx, columns=["Open", "High", "Low", "Close", "Volume"])


def test_holiday_and_placeholder_bars_dropped_with_reasons():
    h = _frame([("2026-11-24", 10, 11, 9, 10.5, 100), ("2026-11-25", 10.5, 11, 10, 10.8, 120),
                ("2026-11-26", 10.8, 10.8, 10.8, 10.8, 0),           # Thanksgiving
                ("2026-11-27", 10.8, 10.8, 10.8, 10.8, 0),           # placeholder
                ("2026-11-30", 10.8, 11.2, 10.7, 11.0, 90)])
    out = md.align_frame("SPY", h)
    assert [d.strftime("%Y-%m-%d") for d in out.index] == ["2026-11-24", "2026-11-25", "2026-11-30"]
    assert [x["reason"][:7] for x in md.excluded_bars("spy")] == ["NYSE ho", "placeho"]


def test_indices_keep_zero_volume_bars_but_lose_holidays():
    h = _frame([("2026-11-25", 15, 16, 14, 15.5, 0), ("2026-11-26", 15.5, 15.5, 15.5, 15.5, 0),
                ("2026-11-27", 15.5, 16, 15, 15.2, 0)])
    out = md.align_frame("^VIX", h)
    assert len(out) == 2 and md.excluded_bars("^VIX")[0]["date"] == "2026-11-26"


def test_non_us_listing_untouched():
    h = _frame([("2026-11-26", 1, 1, 1, 1, 0), ("2026-11-27", 1, 1, 1, 1, 0)])
    assert len(md.align_frame("BP.L", h)) == 2
