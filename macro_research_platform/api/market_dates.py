"""
Trading-date alignment for Yahoo daily bars.

Yahoo dates spot-FX daily bars (tickers ending "=X") one day AFTER the New-York session
they belong to: the bar labelled D+1 tracks the FRED noon rate of day D (daily-change
correlation 0.69-0.77 vs 0.2-0.3 same-day) and moves against DXY on day D (corr -0.79 vs
-0.16 same-day). Aligned naively by date, FX was a day out of step with equities, rates
and DXY — wrong daily changes (DXY -0.17% next to EUR/USD -0.62%) and biased correlations.

`align_daily(ticker, dates)` returns, per bar, the NY trading date it belongs to, or None
to drop it: FX bars are moved to the previous business day, and the bar dated today (still
forming) and weekend-dated bars (partial Sunday-evening sessions) are dropped. Every other
asset class keeps its dates. Crypto ("-USD") trades weekends and is left alone.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, List, Optional, Sequence, Tuple, TypeVar

T = TypeVar("T")


def is_spot_fx(ticker: str) -> bool:
    """Whether a Yahoo ticker is a spot FX pair ("…=X")."""
    return str(ticker).upper().endswith("=X")


def previous_business_day(d: date) -> date:
    """The weekday before `d`."""
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _as_date(x) -> date:
    if isinstance(x, date):
        return x if type(x) is date else date(x.year, x.month, x.day)
    return date.fromisoformat(str(x)[:10])


def align_daily(ticker: str, dates: Iterable, today: Optional[date] = None) -> List[Optional[date]]:
    """The NY session date each daily bar belongs to (None = drop the bar)."""
    ds = [_as_date(d) for d in dates]
    if not is_spot_fx(ticker):
        return ds
    today = today or date.today()
    out: List[Optional[date]] = []
    for d in ds:
        out.append(None if d >= today or d.weekday() >= 5 else previous_business_day(d))
    return out


def align_pairs(ticker: str, dates: Sequence, values: Sequence[T],
                today: Optional[date] = None) -> List[Tuple[str, T]]:
    """[(iso_date, value)] after alignment, dropped bars removed, later duplicates win."""
    merged = {}
    for d, v in zip(align_daily(ticker, dates, today), values):
        if d is not None:
            merged[d.isoformat()] = v
    return sorted(merged.items())


# ── exchange holidays and placeholder bars ───────────────────────────────────
def _nth_weekday(y: int, m: int, wd: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(wd - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(y: int, m: int, wd: int) -> date:
    d = date(y, m + 1, 1) - timedelta(days=1) if m < 12 else date(y, 12, 31)
    return d - timedelta(days=(d.weekday() - wd) % 7)


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * l_) // 433
    month = (h + l_ - 7 * m + 90) // 25
    return date(y, month, (h + l_ - 7 * m + 33 * month + 19) % 32)


def _observed(d: date) -> Optional[date]:
    if d.weekday() == 5:
        return None if (d.month, d.day) == (1, 1) else d - timedelta(days=1)   # NYSE: no Friday close for Jan 1 on Sat
    return d + timedelta(days=1) if d.weekday() == 6 else d


def nyse_holidays(year: int) -> set:
    """NYSE full-day closures under the current rules (not special closures such as national days of mourning)."""
    days = [_observed(date(year, 1, 1)), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
            _easter(year) - timedelta(days=2), _last_weekday(year, 5, 0),
            _observed(date(year, 6, 19)) if year >= 2022 else None, _observed(date(year, 7, 4)),
            _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 11, 3, 4), _observed(date(year, 12, 25))]
    return {d for d in days if d is not None}


def us_session(ticker: str) -> bool:
    """A ticker that trades on the US cash-equity calendar (no exchange suffix; US indices like ^GSPC, ^VIX)."""
    t = str(ticker).upper()
    if is_spot_fx(t) or t.endswith("-USD") or "=F" in t:
        return False
    return "." not in t


_EXCLUDED: dict = {}


def excluded_bars(ticker: str) -> List[dict]:
    """Bars removed from `ticker`'s last aligned history, with the reason (holiday / placeholder)."""
    return list(_EXCLUDED.get(str(ticker).upper(), []))


def drop_bad_bars(ticker: str, hist):
    """Drop bars dated on an NYSE holiday and placeholder bars (zero volume, open = high = low = close = the previous
    close) from a US-session history; records what was dropped. Other calendars are left untouched."""
    if hist is None or getattr(hist, "empty", True) or not us_session(ticker):
        return hist
    import pandas as pd
    idx = [_as_date(d) for d in hist.index]
    hol = set()
    for y in {d.year for d in idx}:
        hol |= nyse_holidays(y)
    reasons = {}
    for i, d in enumerate(idx):
        if d in hol:
            reasons[i] = "NYSE holiday"
    cols = set(hist.columns)
    if {"Open", "High", "Low", "Close", "Volume"} <= cols:
        vol = hist["Volume"].fillna(0)
        trades = float(vol.median()) > 0                        # indices (^VIX) have no volume: skip the rule
        if trades:
            prev = hist["Close"].shift(1)
            flat = ((hist["Open"] == hist["High"]) & (hist["High"] == hist["Low"]) & (hist["Low"] == hist["Close"])
                    & (vol == 0) & (hist["Close"] == prev))
            for i, f in enumerate(flat.tolist()):
                if f and i not in reasons:
                    reasons[i] = "placeholder bar (flat, zero volume, unchanged close)"
    _EXCLUDED[str(ticker).upper()] = [{"date": idx[i].isoformat(), "reason": r} for i, r in sorted(reasons.items())]
    if not reasons:
        return hist
    keep = [i not in reasons for i in range(len(idx))]
    return hist.loc[pd.Series(keep, index=hist.index)]


def align_frame(ticker: str, hist, today: Optional[date] = None):
    """Same alignment for a yfinance history DataFrame (returns a new frame); US-session histories also lose holiday
    and placeholder bars (drop_bad_bars)."""
    if hist is None or getattr(hist, "empty", True):
        return hist
    if not is_spot_fx(ticker):
        return drop_bad_bars(ticker, hist)
    import pandas as pd
    new = align_daily(ticker, hist.index, today)
    keep = [d is not None for d in new]
    out = hist.loc[keep].copy()
    out.index = pd.DatetimeIndex([pd.Timestamp(d) for d in new if d is not None])
    return out[~out.index.duplicated(keep="last")]


def ny_fx_closes(hourly, now=None) -> dict:
    """{iso_date: close} at the 5pm New York FX cutoff, from hourly bars (completed sessions only).

    Daily Yahoo FX bars lag a session (see above) and the newest one is overwritten with the
    live price, so on a Monday evening the latest complete daily bar is Thursday's. Hourly bars
    give each weekday's close directly: the close of the last bar starting before 17:00 NY.
    A session counts once 17:00 NY has passed (or a later bar exists)."""
    if hourly is None or getattr(hourly, "empty", True):
        return {}
    import pandas as pd
    idx = hourly.index
    idx = idx.tz_convert("America/New_York") if idx.tz is not None else idx.tz_localize("UTC").tz_convert("America/New_York")
    closes = pd.Series(hourly["Close"].to_numpy(), index=idx).dropna()
    now_ny = (pd.Timestamp.now(tz="America/New_York") if now is None
              else pd.Timestamp(now).tz_convert("America/New_York"))
    out = {}
    for day, grp in closes.groupby(closes.index.date):
        if pd.Timestamp(day).weekday() >= 5:
            continue
        cutoff = pd.Timestamp(day, tz="America/New_York") + pd.Timedelta(hours=17)
        before = grp[grp.index < cutoff]
        complete = now_ny >= cutoff or (grp.index >= cutoff).any()
        if complete and not before.empty:
            out[day.isoformat()] = float(before.iloc[-1])
    return out


def weekly_last(obj, how: str = "last"):
    """Weekly (Friday) resample whose final label is the last real observation, not the coming Friday — a week in
    progress must not be dated in the future ("as of 2026-10-23" on a Monday). how: last | prod."""
    r = obj.resample("W-FRI")
    out = r.last() if how == "last" else r.prod()
    return clip_week_labels(out, obj.index.max())


def clip_week_labels(obj, last_obs):
    """Relabel the last bar of a weekly series to the last observation date when the label is in the future."""
    import pandas as pd
    if len(obj) and obj.index[-1] > last_obs:
        idx = list(obj.index)
        idx[-1] = pd.Timestamp(last_obs)
        obj = obj.copy()
        obj.index = pd.DatetimeIndex(idx, name=obj.index.name)
    return obj
