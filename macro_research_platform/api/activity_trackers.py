"""
Weekly activity trackers — the high-frequency nowcasts central banks publish for free, beside the Fed nowcasts on the
GDP Nowcast panel:

  US  Weekly Economic Index (Lewis–Mertens–Stock, Dallas Fed; FRED WEI) — scaled to four-quarter real GDP growth, %
  DE  Bundesbank Weekly Activity Index (WAI) — trend activity over the last 13 weeks vs the preceding 13 weeks,
      approximately quarter-on-quarter real GDP growth at quarter ends, %
  CZ  Czech National Bank Rushin index — standardised weekly activity index (0 = average; not a CNB forecast)

Each tracker carries its latest week, the change over 4 and 13 weeks, a one-year weekly history, its unit and definition
(they are on different scales and must not be compared level-to-level) and a freshness grade by weeks since the last
observation (FRESH ≤ 3, LAGGING 4–6, STALE beyond). Other published trackers were checked and left out: the OECD
Weekly Tracker is under revision (no data since 2023) and WIFO's weekly index file stops in July 2026.

`build(series, today)` is pure and tested; fetchers are cached by the caller's TTL.
"""
from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36"}

TRACKERS: Dict[str, Dict[str, str]] = {
    "US": {"name": "United States", "tracker": "Weekly Economic Index (Lewis–Mertens–Stock)",
           "unit": "% (scaled to 4-quarter real GDP growth)", "source": "Dallas Fed via FRED (WEI)",
           "definition": "Ten weekly indicators combined into one index, scaled to four-quarter real GDP growth."},
    "DE": {"name": "Germany", "tracker": "Bundesbank Weekly Activity Index (WAI)",
           "unit": "% (13 weeks vs the preceding 13 weeks ≈ q/q real GDP)", "source": "Deutsche Bundesbank SDMX API (BBDE1 WAI)",
           "definition": "Trend-adjusted activity over the past 13 weeks against the preceding 13 weeks; at quarter ends roughly the q/q GDP growth rate."},
    "CZ": {"name": "Czech Republic", "tracker": "Rushin index (Czech National Bank research)",
           "unit": "standardised index (0 = average activity)", "source": "Czech National Bank (rushin.xlsx)",
           "definition": "Weekly index of Czech economic activity from high-frequency data; a research index, not a CNB forecast."},
}


def _get(url: str, params: Optional[dict] = None, timeout: float = 60):
    import requests
    r = requests.get(url, params=params, headers=UA, timeout=timeout)
    r.raise_for_status()
    return r


def iso_week_monday(label: str) -> Optional[str]:
    """'2026-W48' → the Monday of that ISO week, 'YYYY-MM-DD'."""
    try:
        y, w = label.split("-W")
        return date.fromisocalendar(int(y), int(w), 1).isoformat()
    except (ValueError, AttributeError):
        return None


def parse_bundesbank_csv(text: str) -> Dict[str, float]:
    """Bundesbank BBK CSV (';'-separated, decimal comma) → {week Monday: value}; header and comment lines skipped."""
    out = {}
    for line in text.splitlines():
        parts = line.split(";")
        if len(parts) >= 2 and "-W" in parts[0]:
            d = iso_week_monday(parts[0].strip())
            v = parts[1].strip().replace(",", ".")
            if d and v not in ("", "."):
                try:
                    out[d] = float(v)
                except ValueError:
                    continue
    return out


def parse_rushin(rows: List[tuple]) -> Dict[str, float]:
    """CNB rushin.xlsx first sheet rows ('dd.mm.yyyy', value, …) → {YYYY-MM-DD: value}."""
    out = {}
    for r in rows:
        if not r or r[0] is None or r[1] is None:
            continue
        d = r[0]
        if isinstance(d, datetime):
            key = d.date().isoformat()
        else:
            try:
                key = datetime.strptime(str(d).strip(), "%d.%m.%Y").date().isoformat()
            except ValueError:
                continue
        try:
            out[key] = float(r[1])
        except (TypeError, ValueError):
            continue
    return out


def _wai() -> Dict[str, float]:
    start = (date.today() - timedelta(days=430)).isocalendar()
    text = _get("https://api.statistiken.bundesbank.de/rest/data/BBDE1/W.DE.Y.WAI.A2N400000.A.N.R00.A",
                {"format": "csv", "startPeriod": f"{start[0]}-W{start[1]:02d}"}).text
    return parse_bundesbank_csv(text)


def _rushin() -> Dict[str, float]:
    import openpyxl
    raw = _get("https://www.cnb.cz/export/sites/cnb/cs/ekonomicky-vyzkum/.galleries/rushin_index/rushin.xlsx").content
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    return parse_rushin(list(wb.worksheets[0].iter_rows(values_only=True)))


async def _wei() -> Dict[str, float]:
    from api.handlers.macro_inputs import load_fred_series
    s = (await load_fred_series(["WEI"], days=430)).get("WEI")
    return dict(zip(s.dates, s.values)) if s else {}


def _change(pts: List[Tuple[str, float]], weeks: int) -> Optional[float]:
    return round(pts[-1][1] - pts[-1 - weeks][1], 2) if len(pts) > weeks else None


def build(series: Dict[str, Dict[str, float]], today: date, errors: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """The tracker board from {code: {YYYY-MM-DD: value}}. Pure."""
    rows = []
    for code, meta in TRACKERS.items():
        pts = sorted((d, v) for d, v in (series.get(code) or {}).items() if v == v)
        if not pts:
            rows.append({"code": code, **meta, "available": False,
                         "reason": (errors or {}).get(code) or "no observations"})
            continue
        last_d, last_v = pts[-1]
        weeks = (today - date.fromisoformat(last_d)).days // 7
        status = "FRESH" if weeks <= 3 else "LAGGING" if weeks <= 6 else "STALE"
        rows.append({"code": code, **meta, "available": True, "value": round(last_v, 2), "week": last_d,
                     "weeks_old": weeks, "status": status,
                     "change_4w": _change(pts, 4), "change_13w": _change(pts, 13),
                     "history": [{"date": d, "value": round(v, 3)} for d, v in pts[-52:]]})
    return {"available": any(r["available"] for r in rows), "checked": today.isoformat(), "trackers": rows,
            "freshness_rule": "FRESH ≤ 3 weeks since the last observation, LAGGING 4–6, STALE beyond.",
            "note": "Each tracker has its own scale and definition — read direction and change, not level, across countries. "
                    "The Atlanta Fed and New York Fed GDP nowcasts are on the GDP Nowcast panel.",
            "not_included": "OECD Weekly Tracker (under revision, no data since 2023); WIFO weekly index (file ends July 2026)."}


async def activity_trackers(today: Optional[date] = None) -> Dict[str, Any]:
    import asyncio
    series: Dict[str, Dict[str, float]] = {}
    errors: Dict[str, str] = {}
    try:
        series["US"] = await _wei()
    except Exception as e:                                         # noqa: BLE001 — one tracker failing is reported
        errors["US"] = str(e)[:160]
    for code, fn in (("DE", _wai), ("CZ", _rushin)):
        try:
            series[code] = await asyncio.to_thread(fn)
        except Exception as e:                                     # noqa: BLE001
            logger.warning("[activity-trackers] %s: %s", code, e)
            errors[code] = str(e)[:160]
    return build(series, today or date.today(), errors)
