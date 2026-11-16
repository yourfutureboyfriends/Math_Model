"""
Economic-data unit contract for the Macro workspace.

Every value the Macro panels compare carries a small descriptor:

    units           pct            a percentage LEVEL (an interest rate, an unemployment rate)
                    pct_change     a percentage CHANGE of a level (CPI y/y, GDP q/q)
                    pp             a percentage-POINT change of a percentage (a rate moved 4.25% → 4.50% = +0.25 pp)
                    bp             basis points (1 pp = 100 bp)
                    index          an index level (CPI index, equity index)
                    count_k        thousands of persons / units
    transformation  level | mom | yoy | qoq | qoq_saar | diff
    adjustment      sa (seasonally adjusted) | nsa | sca (seasonally and calendar adjusted) | n/a
    basis           real | nominal | n/a
    currency        local | usd | n/a   (returns only)

`compatible(a, b)` says whether two descriptors can be compared directly and, if not, why. `convert` performs only
the conversions that are exact identities (pp ↔ bp, q/q ↔ annualised q/q by compounding); anything else raises,
so a panel cannot quietly turn a y/y rate into a q/q one.

The arithmetic here is deliberately small and pure so it can be checked against hand-computed fixtures
(api/tests/test_macro_units.py).
"""
from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

UNITS = {
    "pct": "% (level)",
    "pct_change": "% change",
    "pp": "percentage points",
    "bp": "basis points",
    "index": "index level",
    "count_k": "thousands",
}
TRANSFORMATIONS = {
    "level": "level",
    "mom": "month-on-month",
    "yoy": "year-on-year",
    "qoq": "quarter-on-quarter (not annualised)",
    "qoq_saar": "quarter-on-quarter, seasonally adjusted annualised rate",
    "diff": "change in level",
}
ADJUSTMENTS = {"sa": "seasonally adjusted", "nsa": "not seasonally adjusted",
               "sca": "seasonally and calendar adjusted", "n/a": "not applicable"}


def descriptor(units: str, transformation: str = "level", adjustment: str = "n/a", basis: str = "n/a",
               currency: str = "n/a", measure: Optional[str] = None) -> Dict[str, Optional[str]]:
    """A validated unit descriptor (raises on unknown vocabulary)."""
    if units not in UNITS:
        raise ValueError(f"Unknown units {units!r}")
    if transformation not in TRANSFORMATIONS:
        raise ValueError(f"Unknown transformation {transformation!r}")
    if adjustment not in ADJUSTMENTS:
        raise ValueError(f"Unknown seasonal adjustment {adjustment!r}")
    if basis not in ("real", "nominal", "n/a"):
        raise ValueError(f"Unknown basis {basis!r}")
    if currency not in ("local", "usd", "n/a"):
        raise ValueError(f"Unknown currency basis {currency!r}")
    return {"units": units, "transformation": transformation, "adjustment": adjustment, "basis": basis,
            "currency": currency, "measure": measure, "label": label(units, transformation)}


def label(units: str, transformation: str) -> str:
    """Short display label, e.g. '% y/y', '% q/q saar', 'pp', 'bp', '%'."""
    if units == "pct_change":
        return {"mom": "% m/m", "yoy": "% y/y", "qoq": "% q/q", "qoq_saar": "% q/q saar"}.get(transformation, "% chg")
    return {"pct": "%", "pp": "pp", "bp": "bp", "index": "index", "count_k": "k"}[units]


def compatible(a: Dict, b: Dict) -> Tuple[bool, Optional[str]]:
    """Whether two values can be compared (ranked, differenced) as they stand."""
    for key, what in (("units", "units"), ("transformation", "transformation"), ("basis", "real/nominal basis"),
                      ("currency", "currency basis")):
        if (a.get(key) or "n/a") != (b.get(key) or "n/a"):
            return False, f"Different {what}: {a.get(key)} vs {b.get(key)}"
    # y/y rates are robust to seasonal adjustment; period-on-period changes are not.
    if a.get("transformation") in ("mom", "qoq", "qoq_saar") and (a.get("adjustment") or "n/a") != (b.get("adjustment") or "n/a"):
        return False, f"Different seasonal adjustment for a period-on-period change: {a.get('adjustment')} vs {b.get('adjustment')}"
    if a.get("measure") and b.get("measure") and a["measure"] != b["measure"]:
        return True, f"Comparable units, different measure definitions ({a['measure']} vs {b['measure']})"
    return True, None


# ── Exact conversions ────────────────────────────────────────────────────────
def finite(x) -> Optional[float]:
    """A finite float or None (bools, NaN, ±inf, strings that are not numbers → None). Zero is kept."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def pp_to_bp(pp: Optional[float]) -> Optional[float]:
    v = finite(pp)
    return None if v is None else v * 100.0


def bp_to_pp(bp: Optional[float]) -> Optional[float]:
    v = finite(bp)
    return None if v is None else v / 100.0


def annualise_qoq(qoq_pct: Optional[float]) -> Optional[float]:
    """Compound a q/q % change to an annualised rate: ((1 + q)^4 − 1)."""
    v = finite(qoq_pct)
    return None if v is None else ((1 + v / 100.0) ** 4 - 1) * 100.0


def deannualise_saar(saar_pct: Optional[float]) -> Optional[float]:
    v = finite(saar_pct)
    if v is None or v <= -100:
        return None
    return ((1 + v / 100.0) ** 0.25 - 1) * 100.0


def pct_change(new: Optional[float], old: Optional[float]) -> Optional[float]:
    n, o = finite(new), finite(old)
    if n is None or o is None or o == 0:
        return None
    return (n / o - 1) * 100.0


def pp_change(new_pct: Optional[float], old_pct: Optional[float]) -> Optional[float]:
    """Change between two percentages in percentage points (NOT a percent change)."""
    n, o = finite(new_pct), finite(old_pct)
    return None if n is None or o is None else n - o


def yoy_by_date(levels: Dict[str, float], period: str) -> Optional[float]:
    """y/y % change matching the same period a year earlier BY DATE ('YYYY-MM' or 'YYYY-MM-DD' keys), so a missing
    month (e.g. the unpublished Oct-2025 US CPI) never makes a 13-month comparison."""
    prior = f"{int(period[:4]) - 1}{period[4:]}"
    return pct_change(levels.get(period), levels.get(prior))


def common_currency_return(local_pct: Optional[float], fx_pct: Optional[float]) -> Optional[float]:
    """Local-currency return converted to USD, both in %: (1 + l)(1 + f) − 1. None if either is missing."""
    lv, fv = finite(local_pct), finite(fx_pct)
    if lv is None or fv is None:
        return None
    return ((1 + lv / 100.0) * (1 + fv / 100.0) - 1) * 100.0


def convert(value: Optional[float], src: Dict, dst: Dict) -> Optional[float]:
    """Convert only along exact identities; anything else raises ValueError."""
    if (src["units"], src["transformation"]) == (dst["units"], dst["transformation"]):
        return finite(value)
    pair = ((src["units"], src["transformation"]), (dst["units"], dst["transformation"]))
    table = {
        (("pp", "diff"), ("bp", "diff")): pp_to_bp, (("bp", "diff"), ("pp", "diff")): bp_to_pp,
        (("pp", "level"), ("bp", "level")): pp_to_bp, (("bp", "level"), ("pp", "level")): bp_to_pp,
        (("pct_change", "qoq"), ("pct_change", "qoq_saar")): annualise_qoq,
        (("pct_change", "qoq_saar"), ("pct_change", "qoq")): deannualise_saar,
    }
    fn = table.get(pair)
    if fn is None:
        raise ValueError(f"No valid conversion from {label(*pair[0])} to {label(*pair[1])}")
    return fn(value)
