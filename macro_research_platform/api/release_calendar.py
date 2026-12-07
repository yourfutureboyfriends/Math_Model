"""
Release-calendar-aware data freshness.

The old check compared an observation's *date* with a fixed max age. FRED dates monthly
data at the first of the month and quarterly data at the first of the quarter, and every
series is published with a lag, so a perfectly current CPI print (August data, out mid-
September, September not due until mid-October) read as "64 days old → STALE".

Here each series has a frequency and a typical publication lag after the period ENDS.
From those we derive the latest period that *should* be published today and grade the
data by how many periods it is behind that:

  CURRENT           has the latest period that is due                      → FRESH
  DUE               one period behind, but within the release-date grace   → FRESH
                    window (releases slip by a few days; holidays)
  LATE              one period behind, past the grace window               → STALE
  MISSING_PERIODS   two or more periods behind                             → CRITICAL

`status` keeps the FRESH/STALE/CRITICAL/UNKNOWN vocabulary the UI already uses.
Lags are typical (BLS/BEA/Fed calendars); exact dates vary, which the grace absorbs.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional


@dataclass(frozen=True)
class SeriesSpec:
    """How a series is published: frequency, publication lag and grace, category, unit and transform."""
    metric: str          # key the UI uses (StaleBadge / Key Metrics)
    name: str
    series_id: str
    frequency: str       # D (business daily) | W (weekly, dated at week end) | M | Q
    lag_days: int        # typical publication lag after the period ends (business days for D)
    grace_days: int      # tolerance for a slipped release before it counts as late
    category: str
    unit: str = ""                 # display unit of the value shown
    transform: str = ""            # FRED units suffix for the displayed value: _PC1 (% YoY), _CHG
    source: str = "FRED"

    @property
    def value_series(self) -> str:
        """The FRED id of the displayed value (series id plus transform suffix)."""
        return self.series_id + self.transform


# Every macro input the models consume. (The jobs report lands on the first Friday, so
# 1-7 days after month end: lag 3 with a 7-day grace.), grouped for the data-quality view.
SERIES: List[SeriesSpec] = [
    # Growth & labour
    SeriesSpec("growth", "Real GDP growth (QoQ saar)", "A191RL1Q225SBEA", "Q", 30, 10, "Growth", unit="% saar"),
    SeriesSpec("indpro", "Industrial production", "INDPRO", "M", 17, 5, "Growth", unit="% YoY", transform="_PC1"),
    SeriesSpec("payrolls", "Nonfarm payrolls", "PAYEMS", "M", 3, 7, "Labour", unit="k jobs m/m", transform="_CHG"),
    SeriesSpec("unemployment", "Unemployment rate", "UNRATE", "M", 3, 7, "Labour", unit="%"),
    SeriesSpec("recession", "Sahm rule (real-time)", "SAHMREALTIME", "M", 3, 7, "Labour", unit="pp"),
    SeriesSpec("claims", "Initial jobless claims", "ICSA", "W", 5, 2, "Labour", unit="claims"),
    # Prices
    SeriesSpec("inflation", "CPI (headline)", "CPIAUCSL", "M", 15, 7, "Inflation", unit="% YoY", transform="_PC1"),
    SeriesSpec("core_pce", "Core PCE price index", "PCEPILFE", "M", 31, 7, "Inflation", unit="% YoY", transform="_PC1"),
    SeriesSpec("breakeven", "10Y breakeven inflation", "T10YIE", "D", 1, 2, "Inflation", unit="%"),
    # Policy, liquidity & rates
    SeriesSpec("fed_funds", "Fed funds rate (monthly avg)", "FEDFUNDS", "M", 2, 5, "Policy & liquidity", unit="%"),
    SeriesSpec("dff", "Effective fed funds (daily)", "DFF", "D", 1, 2, "Policy & liquidity", unit="%"),
    SeriesSpec("m2", "M2 money supply", "M2SL", "M", 27, 7, "Policy & liquidity", unit="% YoY", transform="_PC1"),
    SeriesSpec("liquidity", "10Y Treasury yield", "DGS10", "D", 1, 2, "Rates", unit="%"),
    SeriesSpec("two_year", "2Y Treasury yield", "DGS2", "D", 1, 2, "Rates", unit="%"),
    SeriesSpec("two_ten", "2s10s spread", "T10Y2Y", "D", 1, 2, "Rates", unit="pp"),
    # Credit & risk
    SeriesSpec("hy_spread", "HY credit spread (ICE BofA OAS)", "BAMLH0A0HYM2", "D", 1, 2, "Credit & risk", unit="%"),
    SeriesSpec("risk", "VIX (CBOE close)", "VIXCLS", "D", 1, 2, "Credit & risk", unit="pts"),
]


# The BLS Employment Situation (payrolls, unemployment — and the Sahm rule built on it)
# is published on the first Friday after the reference month ends.
_FIRST_FRIDAY_SERIES = {"PAYEMS", "UNRATE", "SAHMREALTIME"}


def first_friday_after(d: date) -> date:
    """The first Friday strictly after `d`."""
    d += timedelta(days=1)
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month, calendar.monthrange(year, month)[1])
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


def us_federal_holidays(year: int) -> set:
    """US federal holidays (observed dates) — the days federal statistical agencies do not publish."""
    return {
        _observed(date(year, 1, 1)), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
        _last_weekday(year, 5, 0), _observed(date(year, 6, 19)), _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 10, 0, 2), _observed(date(year, 11, 11)),
        _nth_weekday(year, 11, 3, 4), _observed(date(year, 12, 25)),
    }


def is_publication_day(d: date) -> bool:
    """A weekday that is not a US federal holiday."""
    return d.weekday() < 5 and d not in us_federal_holidays(d.year)


def next_publication_day(d: date) -> date:
    """`d`, or the next weekday that is not a US federal holiday (an estimated date never lands on one)."""
    while not is_publication_day(d):
        d += timedelta(days=1)
    return d


def jobs_report_date(period: date) -> date:
    """Expected Employment Situation release for the month starting at `period` (BLS rule): the third Friday after
    the reference week (Sunday–Saturday week containing the 12th). On New Year's Day it moves a week later (as on
    8 Jan 2021); on another holiday to the business day before (as on 2 Jul 2020)."""
    twelfth = period.replace(day=12)
    week_end = twelfth + timedelta(days=(5 - twelfth.weekday()) % 7)        # Saturday of the reference week
    release = first_friday_after(week_end) + timedelta(weeks=2)
    if is_publication_day(release):
        return release
    if release.month == 1 and release.day == 1:
        return release + timedelta(weeks=1)
    d = release - timedelta(days=1)
    while not is_publication_day(d):
        d -= timedelta(days=1)
    return d


# ── Period arithmetic ────────────────────────────────────────────────────────
def _is_bday(d: date) -> bool:
    return d.weekday() < 5


def _add_bdays(d: date, n: int) -> date:
    step = 1 if n >= 0 else -1
    while n:
        d += timedelta(days=step)
        if _is_bday(d):
            n -= step
    return d


def _bdays_between(a: date, b: date) -> int:
    """Business days in (a, b]."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        n += _is_bday(d)
    return n


def period_start(d: date, freq: str) -> date:
    """The start of the period containing `d` for a frequency (D, W, M, Q)."""
    if freq == "M":
        return d.replace(day=1)
    if freq == "Q":
        return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)
    return d


def period_end(start: date, freq: str) -> date:
    """The end of the period starting at `start`."""
    if freq == "M":
        return start.replace(day=calendar.monthrange(start.year, start.month)[1])
    if freq == "Q":
        m = start.month + 2
        return date(start.year, m, calendar.monthrange(start.year, m)[1])
    return start                     # D / W observations are dated at their period end


def shift_period(start: date, freq: str, n: int) -> date:
    """The period `n` periods after (or before) `start`."""
    if freq in ("M", "Q"):
        months = n * (3 if freq == "Q" else 1)
        idx = start.year * 12 + start.month - 1 + months
        return date(idx // 12, idx % 12 + 1, 1)
    if freq == "W":
        return start + timedelta(weeks=n)
    return _add_bdays(start, n)


def release_due(start: date, spec: SeriesSpec) -> date:
    """When the data for the period starting at `start` is expected to be published."""
    end = period_end(start, spec.frequency)
    return _add_bdays(end, spec.lag_days) if spec.frequency == "D" else end + timedelta(days=spec.lag_days)


def _grace_end(due: date, spec: SeriesSpec) -> date:
    return _add_bdays(due, spec.grace_days) if spec.frequency == "D" else due + timedelta(days=spec.grace_days)


def expected_latest(spec: SeriesSpec, today: date, anchor: Optional[date] = None) -> date:
    """The most recent period (by its FRED observation date) whose release is due by today.
    Weekly series step from `anchor` (their last observation) so the weekday matches."""
    f = spec.frequency
    if f == "D":
        d = today if _is_bday(today) else _add_bdays(today, -1)     # last business day
        return _add_bdays(d, -spec.lag_days)
    p = period_start(today, f) if f != "W" else (anchor or today)
    if f == "W" and anchor:
        while release_due(shift_period(p, f, 1), spec) <= today:
            p = shift_period(p, f, 1)
    while release_due(p, spec) > today:
        p = shift_period(p, f, -1)
    return p


def periods_behind(last: date, expected: date, freq: str) -> int:
    """How many periods the last observation is behind the expected one (0 when up to date)."""
    if last >= expected:
        return 0
    if freq in ("M", "Q"):
        months = (expected.year - last.year) * 12 + expected.month - last.month
        return max(1, months // (3 if freq == "Q" else 1))
    if freq == "W":
        return max(1, round((expected - last).days / 7))
    return _bdays_between(last, expected)


def assess(spec: SeriesSpec, last_obs: Optional[date], today: date) -> Dict:
    """Grade one series. Pure — no I/O — so it is unit-testable for any date."""
    base = {"metric": spec.metric, "name": spec.name, "series_id": spec.series_id, "unit": spec.unit,
            "frequency": spec.frequency, "category": spec.category, "source": spec.source,
            "publication_lag_days": spec.lag_days}
    if last_obs is None:
        return {**base, "status": "UNKNOWN", "state": "UNAVAILABLE", "last_observation_date": None,
                "age_days": None, "max_lag_days": None, "expected_period": None,
                "periods_behind": None, "next_expected_release": None}
    f = spec.frequency
    last = period_start(last_obs, f)
    expected = expected_latest(spec, today, anchor=last)
    behind = periods_behind(last, expected, f)
    # For daily data, "one period" is one business day: give the grace in business days.
    if f == "D":
        state = ("CURRENT" if behind == 0 else "DUE" if behind <= spec.grace_days
                 else "LATE" if behind <= spec.grace_days + 3 else "MISSING_PERIODS")
    elif behind == 0:
        state = "CURRENT"
    elif behind == 1:
        state = "DUE" if today <= _grace_end(release_due(expected, spec), spec) else "LATE"
    else:
        state = "MISSING_PERIODS"
    status = {"CURRENT": "FRESH", "DUE": "FRESH", "LATE": "STALE", "MISSING_PERIODS": "CRITICAL"}[state]
    nxt = shift_period(last, f, 1)
    nxt_release = release_due(nxt, spec)
    if spec.series_id in _FIRST_FRIDAY_SERIES:
        nxt_release = jobs_report_date(nxt)
    elif f != "D":
        nxt_release = next_publication_day(nxt_release)
    # Age tolerance in calendar days from the observation date (for older consumers).
    tol = (_grace_end(release_due(nxt, spec), spec) - last).days
    return {**base, "status": status, "state": state,
            "last_observation_date": last_obs.isoformat(),
            "age_days": (today - last_obs).days, "max_lag_days": tol,
            "expected_period": expected.isoformat(), "periods_behind": behind,
            "next_expected_release": nxt_release.isoformat()}


# FOMC policy decisions (second day of each scheduled meeting), per the Federal Reserve's
# published 2026 calendar. Update annually.
FOMC_DECISIONS = ["2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29",
                  "2026-09-16", "2026-10-28", "2026-12-09"]

_IMPORTANCE = {"fed_funds": "Low", "inflation": "High", "core_pce": "High", "payrolls": "High", "unemployment": "High",
               "growth": "High", "claims": "Medium", "indpro": "Medium", "m2": "Low", "recession": "Medium"}


def upcoming_releases(freshness_rows: List[Dict], today: date, horizon_days: int = 45) -> List[Dict]:
    """Scheduled data releases in the next `horizon_days`, from each series' release calendar
    (expected dates — typical lags, not the agencies' exact timetables), plus FOMC decisions."""
    end = today + timedelta(days=horizon_days)
    out = []
    for r in freshness_rows:
        nxt = r.get("next_expected_release")
        if r.get("frequency") in ("M", "Q", "W") and nxt and today.isoformat() <= nxt <= end.isoformat():
            out.append({"indicator": r["name"], "frequency": {"M": "Monthly", "Q": "Quarterly", "W": "Weekly"}[r["frequency"]],
                        "nextRelease": nxt, "dateBasis": r.get("release_date_basis", "estimated"), "importance": _IMPORTANCE.get(r["metric"], "Medium"),
                        "seriesId": r.get("series_id")})
    for d in FOMC_DECISIONS:
        if today.isoformat() <= d <= end.isoformat():
            out.append({"indicator": "FOMC rate decision", "frequency": "8 per year", "nextRelease": d,
                        "dateBasis": "scheduled", "importance": "High", "seriesId": "DFEDTARU"})
    # Weekly series: keep only the next print.
    seen, dedup = set(), []
    for row in sorted(out, key=lambda x: x["nextRelease"]):
        if row["indicator"] in seen:
            continue
        seen.add(row["indicator"])
        dedup.append(row)
    return dedup
