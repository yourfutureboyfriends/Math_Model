"""
Official monetary-policy meeting schedules of the ECB, the Bank of England and the Bank of Japan — the decision day of
each meeting, read from each bank's own public calendar page (published about a year ahead). The free weekly calendar
feed lists one week at a time, so without these the next decision date of every bank but the Fed was blank (§132).

  decision_dates(bank) -> sorted ISO dates; [] when the page can't be read (the caller then says the date is unknown)

Pages are fetched at most every 12 hours. The Bank of Canada's page refuses automated requests (403), so it is not
read. Parsing is strict: anything not recognised is skipped, never guessed.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

PAGES = {
    "ECB": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
    "Bank of England": "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates",
    "Bank of Japan": "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm",
}
TTL_S = 12 * 3600
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_cache: Dict[str, Tuple[float, List[str]]] = {}
_lock = threading.Lock()


def _month(word: str) -> Optional[int]:
    return _MONTHS.get(word.strip(". ").lower()[:3])


def _text(html: str):
    from bs4 import BeautifulSoup
    return BeautifulSoup(html, "html.parser")


def parse_ecb(html: str) -> List[str]:
    """Decision day of each ECB monetary-policy meeting: day 2 of a two-day meeting (or the only day), never the
    non-monetary meetings or the press-conference rows."""
    out = set()
    for node in _text(html).find_all(string=re.compile(r"^\s*\d\d/\d\d/20\d\d\s*$")):
        nxt = node.parent.find_next_sibling()
        what = nxt.get_text(" ", strip=True) if nxt else ""
        if not re.search(r"(?<!non-)monetary policy meeting", what, re.I) or "(Day 1)" in what:
            continue
        d, m, y = node.strip().split("/")
        out.add(f"{y}-{m}-{d}")
    # a two-day meeting whose first day lacks its "(Day 1)" label (11/10/2028 on the page): keep only the later day
    days = sorted(out)
    return [d for i, d in enumerate(days)
            if not (i + 1 < len(days) and (date.fromisoformat(days[i + 1]) - date.fromisoformat(d)).days == 1)]


def parse_boe(html: str) -> List[str]:
    """MPC announcement days under each "<year> confirmed dates" heading."""
    lines = [ln.strip() for ln in _text(html).get_text("\n", strip=True).split("\n")]
    out, year = set(), None
    for ln in lines:
        h = re.match(r"^(20\d\d) (confirmed|provisional) dates$", ln, re.I)
        if h:                                   # report links sit between the dates; a new heading ends a year's list
            year = int(h.group(1)) if h.group(2).lower() == "confirmed" else None
            continue
        m = re.match(r"^(Monday|Tuesday|Wednesday|Thursday|Friday)\s+(\d{1,2})\s+([A-Za-z]+)$", ln)
        if year and m and _month(m.group(3)):
            out.add(date(year, _month(m.group(3)), int(m.group(2))).isoformat())
    return sorted(out)


def parse_boj(html: str) -> List[str]:
    """Decision day (the last day) of each Monetary Policy Meeting in the "Table : <year>" tables."""
    out = set()
    for tb in _text(html).find_all("table"):
        cap = tb.find("caption")
        y = re.search(r"(20\d\d)", cap.get_text(" ", strip=True)) if cap else None
        if not y:
            continue
        year = int(y.group(1))
        for tr in tb.find_all("tr"):
            cells = tr.find_all("td")
            if not cells:
                continue
            first = re.sub(r"\[PDF[^\]]*\]", "", cells[0].get_text(" ", strip=True))
            m = re.match(r"^([A-Za-z]+)\.?\s+(\d{1,2})\s*\([^)]*\)(?:\s*,\s*(?:([A-Za-z]+)\.?\s+)?(\d{1,2})\s*\([^)]*\))?", first)
            if not m or not _month(m.group(1)):
                continue
            mon = _month(m.group(3)) if m.group(3) else _month(m.group(1))
            day = int(m.group(4) or m.group(2))
            if mon is None:
                continue
            out.add(date(year, mon, day).isoformat())
    return sorted(out)


_PARSERS: Dict[str, Callable[[str], List[str]]] = {"ECB": parse_ecb, "Bank of England": parse_boe, "Bank of Japan": parse_boj}


def _fetch(url: str) -> str:
    import requests
    r = requests.get(url, timeout=(5, 20), headers={"User-Agent": "Mozilla/5.0 (Macintosh) research-terminal"})
    r.raise_for_status()
    return r.text


def decision_dates(bank: str, fetch: Callable[[str], str] = _fetch) -> List[str]:
    """Sorted ISO decision dates for `bank` from its official page (cached 12 h); [] if unknown or unreadable."""
    if bank not in PAGES:
        return []
    with _lock:
        hit = _cache.get(bank)
        if hit and time.time() - hit[0] < TTL_S:
            return hit[1]
    try:
        dates = _PARSERS[bank](fetch(PAGES[bank]))
    except Exception as e:                                       # noqa: BLE001 — a missing date, never an error
        logger.info("[cb-schedule] %s schedule unavailable: %s", bank, e)
        dates = hit[1] if hit else []
    with _lock:
        _cache[bank] = (time.time(), dates)
    return dates


def next_decision(bank: str, today: Optional[str] = None, fetch: Callable[[str], str] = _fetch) -> Optional[str]:
    """The next decision date on or after `today` (ISO), or None."""
    today = today or date.today().isoformat()
    return next((d for d in decision_dates(bank, fetch) if d >= today), None)
