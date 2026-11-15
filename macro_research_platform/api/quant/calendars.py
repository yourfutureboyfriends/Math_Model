"""
Exchange session times for local paper decisions and their execution (docs/QUANT_PAPER_OPERATIONS.md).

A UTC date is not a market session. Each supported venue group has a time zone and regular open / close times;
instants are computed with zoneinfo, so daylight-saving changes are handled per date. Holidays are NOT predicted:
the trading days of a group are the dates its price data actually contains (`sessions` arguments), and a weekday
estimate is used only to schedule the next capture window, never to prove anything.

Supported groups (symbol convention of the platform / Yahoo):
  US        no suffix, .US                    America/New_York   09:30–16:00
  LSE       .L                                Europe/London      08:00–16:30
  XETRA     .DE                               Europe/Berlin      09:00–17:30
  EURONEXT  .PA .AS .BR                       Europe/Paris       09:00–17:30
  TSE       .T                                Asia/Tokyo         09:00–15:30
  HKEX      .HK                               Asia/Hong_Kong     09:30–16:00
  ASX       .AX                               Australia/Sydney   10:00–16:00
  TSX       .TO                               America/Toronto    09:30–16:00
  CRYPTO    -USD -USDT -USDC -EUR -GBP        UTC, continuous: the "session" of date D is 00:00–24:00 UTC
Anything else (FX "=X", futures "=F", indices "^", unknown suffixes) is unsupported for paper decisions, and a strategy
whose instruments span more than one group is rejected as a mixed calendar: its decision would have different
execution instants per instrument, which this local paper model does not support.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

GROUPS: Dict[str, Tuple[str, time, time]] = {
    "US": ("America/New_York", time(9, 30), time(16, 0)),
    "LSE": ("Europe/London", time(8, 0), time(16, 30)),
    "XETRA": ("Europe/Berlin", time(9, 0), time(17, 30)),
    "EURONEXT": ("Europe/Paris", time(9, 0), time(17, 30)),
    "TSE": ("Asia/Tokyo", time(9, 0), time(15, 30)),
    "HKEX": ("Asia/Hong_Kong", time(9, 30), time(16, 0)),
    "ASX": ("Australia/Sydney", time(10, 0), time(16, 0)),
    "TSX": ("America/Toronto", time(9, 30), time(16, 0)),
    "CRYPTO": ("UTC", time(0, 0), time(0, 0)),
}
SUFFIX = {"L": "LSE", "DE": "XETRA", "PA": "EURONEXT", "AS": "EURONEXT", "BR": "EURONEXT", "T": "TSE", "HK": "HKEX",
          "AX": "ASX", "TO": "TSX", "US": "US"}
CONVENTIONS = ("next_open", "next_close")


class CalendarError(ValueError):
    """An instrument or a combination of instruments this paper model cannot schedule or execute."""


def group_of(symbol: str) -> str:
    """The venue group of one symbol, or CalendarError."""
    s = symbol.upper().strip()
    if not s or s.startswith("^") or s.endswith("=X") or s.endswith("=F"):
        raise CalendarError(f"{symbol}: indices, FX and futures are not supported for paper decisions")
    if "-" in s and s.rsplit("-", 1)[1] in ("USD", "USDT", "USDC", "EUR", "GBP"):
        return "CRYPTO"
    if "." in s:
        suf = s.rsplit(".", 1)[1]
        if suf in SUFFIX:
            return SUFFIX[suf]
        raise CalendarError(f"{symbol}: exchange suffix .{suf} has no supported session calendar")
    return "US"


def group_for(symbols: Iterable[str]) -> str:
    """The single venue group of a set of instruments; CalendarError for none, unsupported or mixed calendars."""
    groups = {group_of(s) for s in symbols if s}
    if not groups:
        raise CalendarError("no instruments")
    if len(groups) > 1:
        raise CalendarError("mixed calendars (" + ", ".join(sorted(groups)) + "): one decision would execute at different "
                            "instants per instrument — not supported for local paper decisions")
    return groups.pop()


def _at(group: str, d: date, t: time) -> datetime:
    tz, _, _ = GROUPS[group]
    return datetime.combine(d, t, ZoneInfo(tz)).astimezone(timezone.utc)


def open_utc(group: str, d: date) -> datetime:
    """Regular-session open of date `d` in UTC (crypto: 00:00 UTC of d)."""
    return _at(group, d, GROUPS[group][1])


def close_utc(group: str, d: date) -> datetime:
    """Regular-session close of date `d` in UTC (crypto: 24:00 UTC of d, i.e. 00:00 UTC of d + 1)."""
    if group == "CRYPTO":
        return datetime.combine(d + timedelta(days=1), time(0, 0), timezone.utc)
    return _at(group, d, GROUPS[group][2])


def execution_instant(group: str, d: date, convention: str) -> datetime:
    """When a decision executed on session `d` is assumed to trade: the open (next_open) or the close (next_close)."""
    if convention not in CONVENTIONS:
        raise CalendarError(f"unknown execution convention {convention!r}")
    return open_utc(group, d) if convention == "next_open" else close_utc(group, d)


def return_start(group: str, d: date, convention: str) -> datetime:
    """When the return attributed to the decision begins: at its execution instant (the fill price is the base)."""
    return execution_instant(group, d, convention)


def next_session(d: date, sessions: Sequence[date]) -> Optional[date]:
    """The first trading day after `d` in a group's observed calendar (its price data), or None if not yet known."""
    later = [s for s in sessions if s > d]
    return min(later) if later else None


def weekday_after(group: str, d: date) -> date:
    """A scheduling ESTIMATE of the next session (next weekday; every day for crypto). Holidays are not predicted, so
    this is used only to plan a capture window, never as evidence."""
    n = d + timedelta(days=1)
    if group == "CRYPTO":
        return n
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n


def last_closed_session(group: str, now: datetime, delay: timedelta) -> date:
    """The latest weekday (any day for crypto) whose close + `delay` has passed at `now` — the estimate of which
    session's inputs a decision taken now can use."""
    d = now.astimezone(ZoneInfo(GROUPS[group][0])).date() if group != "CRYPTO" else now.date()
    for _ in range(10):
        if (group == "CRYPTO" or d.weekday() < 5) and close_utc(group, d) + delay <= now:
            return d
        d -= timedelta(days=1)
    raise CalendarError("no closed session found in the last 10 days")


def describe() -> List[Dict[str, str]]:
    """The supported groups, for documentation and the UI."""
    return [{"group": g, "timezone": tz, "open": o.strftime("%H:%M"), "close": c.strftime("%H:%M") if g != "CRYPTO" else "24:00"}
            for g, (tz, o, c) in GROUPS.items()]
