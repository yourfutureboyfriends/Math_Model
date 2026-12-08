"""Release-calendar freshness: grade data against when it is actually published."""
from datetime import date

import pytest

from api.release_calendar import SERIES, assess

SPEC = {s.series_id: s for s in SERIES}
SUN = date(2026, 10, 4)            # a Sunday
assert SUN.weekday() == 6


def _state(series_id, last, today):
    r = assess(SPEC[series_id], last, today)
    return r["state"], r["status"]


def test_monthly_cpi_is_current_between_releases():
    # The old fixed-age check called this STALE (64 days "old"); Sept CPI isn't out until mid-Oct.
    r = assess(SPEC["CPIAUCSL"], date(2026, 8, 1), SUN)
    assert (r["state"], r["status"]) == ("CURRENT", "FRESH")
    assert r["next_expected_release"] == "2026-10-15"


@pytest.mark.parametrize("today,expected", [
    (date(2026, 10, 18), ("DUE", "FRESH")),          # Sept CPI due Oct 15: within grace
    (date(2026, 10, 25), ("LATE", "STALE")),         # past the grace window
])
def test_monthly_release_window(today, expected):
    assert _state("CPIAUCSL", date(2026, 8, 1), today) == expected


def test_two_missing_months_is_critical():
    assert _state("CPIAUCSL", date(2026, 7, 1), date(2026, 10, 25)) == ("MISSING_PERIODS", "CRITICAL")
    assert _state("M2SL", date(2026, 8, 1), SUN) == ("CURRENT", "FRESH")   # was CRITICAL before


def test_quarterly_gdp():
    assert _state("A191RL1Q225SBEA", date(2026, 4, 1), SUN)[0] == "CURRENT"
    assert _state("A191RL1Q225SBEA", date(2026, 4, 1), date(2026, 11, 3))[0] == "DUE"
    assert _state("A191RL1Q225SBEA", date(2026, 4, 1), date(2026, 11, 20))[0] == "LATE"


def test_daily_series_respect_weekends_and_publication_lag():
    # Sunday: Friday's close publishes Monday, so Thursday's is the latest due.
    assert _state("DGS10", date(2026, 10, 1), SUN)[0] == "CURRENT"
    assert _state("DGS10", date(2026, 10, 2), SUN)[0] == "CURRENT"
    assert _state("DGS10", date(2026, 9, 29), SUN)[0] == "DUE"             # 2 bdays: holiday slack
    assert _state("DGS10", date(2026, 9, 25), SUN) == ("LATE", "STALE")
    assert _state("DGS10", date(2026, 9, 1), SUN) == ("MISSING_PERIODS", "CRITICAL")


def test_weekly_claims():
    last = date(2026, 9, 26)                                                # week ending Saturday
    assert _state("ICSA", last, SUN)[0] == "CURRENT"
    assert _state("ICSA", last, date(2026, 10, 9))[0] == "DUE"
    assert _state("ICSA", last, date(2026, 10, 20))[1] == "CRITICAL"


def test_jobs_report_published_days_after_month_end():
    assert _state("PAYEMS", date(2026, 9, 1), SUN)[0] == "CURRENT"
    assert _state("PAYEMS", date(2026, 8, 1), SUN)[0] == "DUE"              # Sept report due ~Oct 3


def test_unavailable_series_is_unknown_not_fresh():
    r = assess(SPEC["CPIAUCSL"], None, SUN)
    assert r["status"] == "UNKNOWN" and r["state"] == "UNAVAILABLE"


def test_ui_metric_keys_are_covered():
    keys = {s.metric for s in SERIES}
    # Key Metrics cards and StaleBadges reference these.
    assert {"growth", "inflation", "liquidity", "risk", "recession", "hy_spread", "two_ten", "m2",
            "fed_funds"} <= keys
    assert len(keys) == len(SERIES)


def test_jobs_report_is_first_friday():
    r = assess(SPEC["PAYEMS"], date(2026, 9, 1), SUN)
    assert r["next_expected_release"] == "2026-11-06"          # first Friday after October ends
    assert assess(SPEC["UNRATE"], date(2026, 8, 1), date(2026, 9, 20))["next_expected_release"] == "2026-10-02"


def test_upcoming_releases_include_fomc_and_skip_daily():
    from api.release_calendar import upcoming_releases
    rows = [assess(s, date(2026, 8, 1) if s.frequency in "MQ" else date(2026, 10, 1), SUN) for s in SERIES]
    up = upcoming_releases(rows, SUN)
    names = [u["indicator"] for u in up]
    assert "FOMC rate decision" in names and all(u["nextRelease"] >= "2026-10-04" for u in up)
    assert not any(u["frequency"] == "Daily" for u in up)
    assert up == sorted(up, key=lambda u: u["nextRelease"])


# ── Estimated release dates are publication days (macro page audit 2026-12) ─────────────────────────────────
from api.release_calendar import jobs_report_date, next_publication_day, us_federal_holidays  # noqa: E402


@pytest.mark.parametrize("period,expected", [
    (date(2026, 10, 1), date(2026, 11, 6)),
    (date(2026, 11, 1), date(2026, 12, 4)),
    (date(2026, 12, 1), date(2027, 1, 8)),       # third Friday is New Year's Day → a week later
    (date(2020, 12, 1), date(2021, 1, 8)),       # BLS published the Dec-2020 report on 8 Jan 2021
    (date(2020, 6, 1), date(2020, 7, 2)),        # 3 Jul 2020 observed Independence Day → Thursday 2 Jul
    (date(2027, 1, 1), date(2027, 2, 5)),
])
def test_jobs_report_follows_the_bls_rule(period, expected):
    assert jobs_report_date(period) == expected


def test_december_jobs_report_is_not_on_new_years_day():
    r = assess(SPEC["PAYEMS"], date(2026, 11, 1), date(2026, 12, 7))
    assert r["next_expected_release"] == "2027-01-08"


def test_estimated_monthly_dates_skip_weekends_and_holidays():
    assert next_publication_day(date(2027, 1, 2)) == date(2027, 1, 4)        # Saturday → Monday
    assert next_publication_day(date(2026, 12, 25)) == date(2026, 12, 28)    # Christmas (Fri) → Monday
    assert next_publication_day(date(2026, 12, 8)) == date(2026, 12, 8)
    r = assess(SPEC["FEDFUNDS"], date(2026, 11, 1), date(2026, 12, 7))
    d = date.fromisoformat(r["next_expected_release"])
    assert d.weekday() < 5 and d not in us_federal_holidays(d.year)


def test_federal_holidays_observed_dates():
    h = us_federal_holidays(2026)
    assert date(2026, 7, 3) in h and date(2026, 7, 4) not in h               # 4 July 2026 is a Saturday
    assert date(2026, 11, 26) in h and date(2026, 1, 19) in h                # Thanksgiving, MLK day
