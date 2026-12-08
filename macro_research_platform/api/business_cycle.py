"""
Global business cycle — the survey and leading-indicator view a macro desk reads from PMIs, built from free official
data for every market the platform covers (api.markets.COUNTRIES).

Source: the OECD's monthly indicators (SDMX dataflow OECD.SDD.STES,DSD_STES@DF_CLI, amplitude-adjusted, long-run
average = 100), one request per indicator for every economy the OECD publishes:

  cli  Composite leading indicator (LI)        turning points ~6-9 months ahead of activity
  bci  Business confidence (BCICP)             the national manufacturing survey (ISM, Ifo/PMI-type questions)
  cci  Consumer confidence (CCICP)             the national household survey

PMIs themselves (S&P Global, ISM) are licensed, so the business-confidence survey stands in for them; it is labelled
as such everywhere. Above 100 = better than the series' long-run average, the same reading as a PMI above 50.

Per economy each indicator carries its latest value, the month it refers to, the 1- and 3-month change, a 24-month
history and a freshness grade by how many months the observation lags the current month (the OECD publishes about
five to eight weeks after the month ends):

  FRESH    ≤ 2 months behind      LAGGING  3 months      STALE  ≥ 4 months

Cycle phase follows the OECD's own convention for its leading indicator (business confidence where there is no
CLI): expansion (≥ 100, rising), downturn (≥ 100, falling), slowdown (< 100, falling), recovery (< 100, rising).

World diffusion is computed across countries only (aggregates such as the euro area or G20 are shown, not counted):
the share with business confidence rising on the month and above 100 — the breadth readings desks take from the
global PMI. Markets the OECD does not cover are listed, never filled in.

`build(raw, today)` is pure (no I/O) and unit-tested; `business_cycle()` fetches and caches (12 h, last good copy
served when a refresh fails — api.model.sources._cached).
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

FLOW = "OECD.SDD.STES,DSD_STES@DF_CLI,"
INDICATORS: Dict[str, Dict[str, str]] = {
    "cli": {"code": "LI", "label": "Composite leading indicator",
            "short": "CLI", "what": "OECD composite leading indicator (amplitude adjusted, long-run average = 100)"},
    "bci": {"code": "BCICP", "label": "Business confidence (PMI proxy)",
            "short": "Business conf.", "what": "OECD business confidence — the national manufacturing survey (amplitude adjusted, long-run average = 100)"},
    "cci": {"code": "CCICP", "label": "Consumer confidence",
            "short": "Consumer conf.", "what": "OECD consumer confidence — the national household survey (amplitude adjusted, long-run average = 100)"},
}
START = "2022-01"
HISTORY_MONTHS = 24

# ISO2 (api.markets.COUNTRIES) → ISO3 (OECD REF_AREA)
ISO3: Dict[str, str] = {
    "AR": "ARG", "AT": "AUT", "AU": "AUS", "BE": "BEL", "BR": "BRA", "CA": "CAN", "CH": "CHE", "CL": "CHL",
    "CN": "CHN", "CZ": "CZE", "DE": "DEU", "DK": "DNK", "EE": "EST", "EG": "EGY", "ES": "ESP", "FI": "FIN",
    "FR": "FRA", "GB": "GBR", "GR": "GRC", "HK": "HKG", "HU": "HUN", "ID": "IDN", "IE": "IRL", "IL": "ISR",
    "IN": "IND", "IS": "ISL", "IT": "ITA", "JP": "JPN", "KR": "KOR", "KW": "KWT", "LT": "LTU", "MX": "MEX",
    "MY": "MYS", "NL": "NLD", "NO": "NOR", "NZ": "NZL", "PH": "PHL", "PL": "POL", "PT": "PRT", "QA": "QAT",
    "RO": "ROU", "SA": "SAU", "SE": "SWE", "SG": "SGP", "TH": "THA", "TR": "TUR", "TW": "TWN", "US": "USA",
    "VN": "VNM", "ZA": "ZAF",
}
# Aggregates shown above the country table (not counted in diffusion). The euro aggregate is EA20 in this flow.
AGGREGATES: Dict[str, str] = {"OECD": "OECD total", "G20": "G20", "G7": "G7", "EA20": "Euro area", "A5M": "Major five Asia"}


def _month_index(period: str) -> int:
    y, m = int(period[:4]), int(period[5:7])
    return y * 12 + m - 1


def _grade(period: str, today: date) -> Dict[str, Any]:
    behind = today.year * 12 + today.month - 1 - _month_index(period)
    status = "FRESH" if behind <= 2 else "LAGGING" if behind == 3 else "STALE"
    return {"months_behind": behind, "status": status}


def _indicator(obs: Dict[str, float], today: date, source: str = "OECD") -> Optional[Dict[str, Any]]:
    """Latest value, month, 1m/3m change, history and freshness for one {YYYY-MM: value} series."""
    pts = sorted((p[:7], float(v)) for p, v in (obs or {}).items() if v is not None and v == v)
    if not pts:
        return None
    period, value = pts[-1]
    by = dict(pts)
    def back(n: int) -> Optional[float]:
        i = _month_index(period) - n
        return by.get(f"{i // 12:04d}-{i % 12 + 1:02d}")
    p1, p3 = back(1), back(3)
    return {"value": round(value, 2), "period": period,
            "change_1m": round(value - p1, 2) if p1 is not None else None,
            "change_3m": round(value - p3, 2) if p3 is not None else None,
            "history": [{"period": p, "value": round(v, 2)} for p, v in pts[-HISTORY_MONTHS:]],
            "source": source, **_grade(period, today)}


def phase(level: Optional[float], change: Optional[float]) -> Optional[str]:
    """OECD cycle phase from a leading indicator's level (vs 100) and its month-on-month change."""
    if level is None or change is None:
        return None
    if level >= 100:
        return "expansion" if change >= 0 else "downturn"
    return "recovery" if change >= 0 else "slowdown"


# Leading indicators from national agencies on the same basis as the OECD CLI (trend removed, 100 = trend): used as the
# CLI for an economy the OECD does not cover.
NATIONAL_CLI = {"TW": "National Development Council (Taiwan) leading index, trend removed"}


def _row(code: str, name: str, region: Optional[str], raw: Dict[str, Dict[str, Dict[str, float]]], area: str,
         today: date, national_cli: Optional[Dict[str, Dict[str, float]]] = None) -> Dict[str, Any]:
    ind = {k: _indicator(raw.get(k, {}).get(area, {}), today) for k in INDICATORS}
    if ind["cli"] is None and (national_cli or {}).get(code):
        ind["cli"] = _indicator(national_cli[code], today, source=NATIONAL_CLI.get(code, "national"))
    usable = [k for k in ("cli", "bci") if ind[k] and ind[k]["change_1m"] is not None and ind[k]["status"] != "STALE"]
    basis = usable[0] if usable else None
    ph = phase(ind[basis]["value"], ind[basis]["change_1m"]) if basis else None
    return {"code": code, "oecd_code": area, "name": name, "region": region, **ind,
            "phase": ph, "phase_basis": INDICATORS[basis]["short"] if basis else None}


def _share(rows: List[Dict[str, Any]], key: str, test) -> Dict[str, Any]:
    vals = [r[key] for r in rows if r.get(key)]
    n = len(vals)
    hits = sum(1 for v in vals if test(v))
    return {"pct": round(100 * hits / n, 1) if n else None, "n": n, "count": hits}


def national_row(code: str, name: str, indicators: List[Dict[str, Any]], today: date) -> Optional[Dict[str, Any]]:
    """A national-indicators row: each {label, unit, points {period: value}, note} → latest, changes, grade. Pure."""
    out = []
    for ind in indicators:
        pts = sorted((p, v) for p, v in (ind.get("points") or {}).items() if v is not None and v == v)
        if not pts:
            continue
        period, value = pts[-1]
        quarterly = "-Q" in period
        prev = pts[-2][1] if len(pts) > 1 else None
        behind = ((today.year * 12 + today.month - 1) - (int(period[:4]) * 12 + (int(period[-1]) * 3 if quarterly else int(period[5:7])) - 1))
        status = ("FRESH" if behind <= (4 if quarterly else 2) else "LAGGING" if behind <= (6 if quarterly else 3) else "STALE")
        out.append({"label": ind["label"], "unit": ind["unit"], "source": ind["source"], "note": ind.get("note"),
                    "value": round(value, 2), "period": period, "change": round(value - prev, 2) if prev is not None else None,
                    "change_label": "vs previous quarter" if quarterly else "vs previous month", "months_behind": behind,
                    "status": status, "history": [{"period": p, "value": round(v, 2)} for p, v in pts[-HISTORY_MONTHS:]]})
    return {"code": code, "name": name, "indicators": out} if out else None


def build(raw: Dict[str, Dict[str, Dict[str, float]]], today: date,
          countries: Optional[Dict[str, Dict[str, Any]]] = None, national_cli: Optional[Dict[str, Dict[str, float]]] = None,
          national: Optional[Dict[str, List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """The business-cycle board from raw OECD observations {indicator: {REF_AREA: {YYYY-MM: value}}}, plus national
    leading indicators on the CLI basis (`national_cli`) and other national indicators (`national`). Pure."""
    if countries is None:
        from api.markets import COUNTRIES as countries
    rows, uncovered = [], []
    for code, meta in countries.items():
        area = ISO3.get(code)
        row = _row(code, meta.get("name", code), meta.get("region"), raw, area, today, national_cli) if area else None
        if row and any(row[k] for k in INDICATORS):
            rows.append(row)
        else:
            uncovered.append({"code": code, "name": meta.get("name", code)})
    aggregates = [r for r in (_row(a, n, None, raw, a, today) for a, n in AGGREGATES.items())
                  if any(r[k] for k in INDICATORS)]

    fresh_bci = [r for r in rows if r["bci"] and r["bci"]["status"] != "STALE"]
    fresh_cli = [r for r in rows if r["cli"] and r["cli"]["status"] != "STALE"]
    diffusion = {
        "bci_rising_1m": _share(fresh_bci, "bci", lambda v: v["change_1m"] is not None and v["change_1m"] > 0),
        "bci_above_100": _share(fresh_bci, "bci", lambda v: v["value"] >= 100),
        "cci_above_100": _share([r for r in rows if r["cci"] and r["cci"]["status"] != "STALE"], "cci",
                                lambda v: v["value"] >= 100),
        "cli_rising_1m": _share(fresh_cli, "cli", lambda v: v["change_1m"] is not None and v["change_1m"] > 0),
        "cli_above_100": _share(fresh_cli, "cli", lambda v: v["value"] >= 100),
        "basis": "Countries only (aggregates excluded); observations graded STALE (≥ 4 months behind) are left out.",
    }
    phases: Dict[str, int] = {}
    for r in rows:
        if r["phase"]:
            phases[r["phase"]] = phases.get(r["phase"], 0) + 1
    national_rows = [r for r in (national_row(c, (countries.get(c) or {}).get("name", c), inds, today)
                                 for c, inds in (national or {}).items()) if r]
    nat_codes = {r["code"] for r in national_rows}
    uncovered = [u for u in uncovered if u["code"] not in nat_codes]
    periods = [r[k]["period"] for r in rows for k in INDICATORS if r[k]]
    return {
        "available": bool(rows),
        "as_of": max(periods) if periods else None,
        "checked": today.isoformat(),
        "indicators": [{"key": k, **{kk: v for kk, v in m.items() if kk != "code"}, "oecd_measure": m["code"]}
                       for k, m in INDICATORS.items()],
        "aggregates": aggregates,
        "economies": rows,
        "diffusion": diffusion,
        "phases": phases,
        "national": national_rows,
        "coverage": {"covered": len(rows), "national_only": len(national_rows), "universe": len(countries),
                     "uncovered": uncovered},
        "freshness_rule": "FRESH ≤ 2 months behind the current month, LAGGING 3, STALE ≥ 4 (OECD publishes ~5–8 weeks after the month).",
        "phase_rule": "OECD convention on the leading indicator (business confidence where no CLI): expansion ≥ 100 and rising, "
                      "downturn ≥ 100 and falling, slowdown < 100 and falling, recovery < 100 and rising (month-on-month).",
        "source": "OECD Main Economic Indicators — composite leading indicators, business and consumer confidence (SDMX DF_CLI)",
        "note": "PMIs are licensed; the OECD business-confidence survey stands in for them (above 100 = better than its long-run average, as a PMI above 50).",
    }


def _fetch_all() -> Dict[str, Dict[str, Dict[str, float]]]:
    from api.model import sources as src
    raw: Dict[str, Dict[str, Dict[str, float]]] = {}
    for key, meta in INDICATORS.items():
        try:
            # empty REF_AREA = every economy the OECD publishes, one request per indicator
            data = src._cached(f"oecd_bc_{meta['code']}_{START}",
                               lambda c=meta["code"]: src._oecd_fetch(FLOW, f".M.{c}...AA...H", START))
            raw[key] = data or {}
        except Exception as e:                                       # noqa: BLE001 — one indicator failing is reported, not fatal
            logger.warning("[business-cycle] %s: %s", key, e)
            raw[key] = {}
    return raw


def _national() -> Tuple[Dict[str, Dict[str, float]], Dict[str, List[Dict[str, Any]]], Dict[str, str]]:
    """National leading indicators on the CLI basis, other national indicators, and per-source errors (cached 12 h)."""
    from api.marketdata import national_stats as ns
    from api.model import sources as src
    cli, nat, errors = {}, {}, {}
    try:
        tw = src._cached("bc_tw_ndc", ns.taiwan_leading)
        if tw:
            cli["TW"] = tw
    except Exception as e:                                         # noqa: BLE001 — reported, not fatal
        errors["TW"] = str(e)[:160]
    try:
        my = src._cached("bc_my_dosm", ns.malaysia_leading)
        nat["MY"] = [{"label": "Leading index (DOSM)", "unit": "% y/y", "source": "DOSM via OpenDOSM API",
                      "points": my.get("leading_yoy") or {}},
                     {"label": "Leading diffusion index", "unit": "% of components rising (50 = neutral)",
                      "source": "DOSM via OpenDOSM API", "points": my.get("leading_diffusion") or {}}]
    except Exception as e:                                         # noqa: BLE001
        errors["MY"] = str(e)[:160]
    try:
        sg = src._cached("bc_sg_bes", ns.singapore_business_expectations)
        nat["SG"] = [{"label": "Manufacturing business expectations, next 6 months", "unit": "net weighted balance, %",
                      "source": "SingStat (EDB survey)", "points": sg.get("manufacturing") or {}},
                     {"label": "Services business outlook, next 6 months", "unit": "net weighted balance, %",
                      "source": "SingStat (DOS survey)", "points": sg.get("services") or {}}]
    except Exception as e:                                         # noqa: BLE001
        errors["SG"] = str(e)[:160]
    return cli, nat, errors


def business_cycle(today: Optional[date] = None) -> Dict[str, Any]:
    """Fetch (cached) and build the global business-cycle board."""
    raw = _fetch_all()
    cli, nat, nat_errors = _national()
    out = build(raw, today or date.today(), national_cli=cli, national=nat)
    out["national_errors"] = nat_errors
    out["unavailable_indicators"] = [k for k in INDICATORS if not raw.get(k)]
    if not out["available"]:
        out["reason"] = "The OECD indicators could not be loaded and no cached copy exists."
    return out
