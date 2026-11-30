"""Regime classification and characteristics - comprehensive, no hardcoding."""
from typing import Optional, Dict, Tuple, List
from dataclasses import dataclass


@dataclass
class RegimeCharacteristics:
    """Complete characteristics for each regime type."""
    name: str
    description: str
    equity_bias: str  # overweight, neutral, underweight
    duration_bias: str  # long, neutral, short
    commodity_bias: str
    quality_bias: str
    value_bias: str
    risk_appetite: str  # high, medium, low
    typical_sectors: List[str]
    themes: List[str]
    position_modifier: float  # 0.5 = half size, 1.0 = full, 1.5 = increased
    rotation_signal: str = "neutral"  # momentum, value, quality, neutral


# Comprehensive regime definitions - ALL regimes covered
REGIME_CHARACTERISTICS = {
    "goldilocks": RegimeCharacteristics(
        name="Goldilocks",
        description="Moderate growth, low inflation - ideal for risk assets",
        equity_bias="overweight",
        duration_bias="neutral",
        commodity_bias="neutral",
        quality_bias="neutral",
        value_bias="growth",
        risk_appetite="high",
        typical_sectors=["Technology", "Consumer Discretionary", "Industrials"],
        themes=[
            "Growth supports risk assets",
            "Stable inflation benefits quality",
            "Overweight equities, neutral duration"
        ],
        position_modifier=1.0,
        rotation_signal="momentum"
    ),
    "reflation": RegimeCharacteristics(
        name="Reflation",
        description="Strong growth with rising inflation",
        equity_bias="overweight",
        duration_bias="short",
        commodity_bias="overweight",
        quality_bias="neutral",
        value_bias="value",
        risk_appetite="high",
        typical_sectors=["Materials", "Energy", "Financials", "Industrials"],
        themes=[
            "Cyclicals outperform",
            "Commodity exposure as inflation hedge",
            "Short duration, value over quality"
        ],
        position_modifier=1.1,
        rotation_signal="value"
    ),
    "stagflation": RegimeCharacteristics(
        name="Stagflation",
        description="Slowing growth with high inflation",
        equity_bias="underweight",
        duration_bias="short",
        commodity_bias="overweight",
        quality_bias="quality",
        value_bias="neutral",
        risk_appetite="low",
        typical_sectors=["Healthcare", "Utilities", "Consumer Staples", "Gold"],
        themes=[
            "Defensive positioning required",
            "Commodity/gold as inflation hedge",
            "Quality over cyclicals"
        ],
        position_modifier=0.7,
        rotation_signal="quality"
    ),
    "slowdown": RegimeCharacteristics(
        name="Slowdown",
        description="Decelerating growth with cooling inflation",
        equity_bias="neutral",
        duration_bias="long",
        commodity_bias="underweight",
        quality_bias="quality",
        value_bias="neutral",
        risk_appetite="medium",
        typical_sectors=["Healthcare", "Utilities", "Technology", "Bonds"],
        themes=[
            "Flight to quality",
            "Long duration benefits",
            "Defensive sectors outperform"
        ],
        position_modifier=0.8,
        rotation_signal="quality"
    ),
    "contraction": RegimeCharacteristics(
        name="Contraction",
        description="Tight liquidity with elevated recession risk",
        equity_bias="underweight",
        duration_bias="long",
        commodity_bias="underweight",
        quality_bias="quality",
        value_bias="neutral",
        risk_appetite="low",
        typical_sectors=["Utilities", "Consumer Staples", "Healthcare", "Long Bonds"],
        themes=[
            "Capital preservation mode",
            "Maximum defensive positioning",
            "Underweight risk assets"
        ],
        position_modifier=0.5,
        rotation_signal="quality"
    ),
    "expansion": RegimeCharacteristics(
        name="Expansion",
        description="Strong growth with stable inflation",
        equity_bias="overweight",
        duration_bias="short",
        commodity_bias="neutral",
        quality_bias="neutral",
        value_bias="value",
        risk_appetite="high",
        typical_sectors=["Cyclicals", "Small Cap", "Technology", "Materials"],
        themes=[
            "Full risk-on positioning",
            "Cyclicals lead",
            "Growth and value both work"
        ],
        position_modifier=1.2,
        rotation_signal="momentum"
    ),
    "recovery": RegimeCharacteristics(
        name="Recovery",
        description="Rebounding from recession, policy support",
        equity_bias="overweight",
        duration_bias="neutral",
        commodity_bias="overweight",
        quality_bias="neutral",
        value_bias="value",
        risk_appetite="medium",
        typical_sectors=["Small Cap", "Cyclicals", "Financials", "Materials"],
        themes=[
            "Early cycle positioning",
            "Small cap recovery",
            "Policy tailwinds"
        ],
        position_modifier=1.1,
        rotation_signal="value"
    ),
}


# Previous regime's side of each axis, for the dead band below: (growth up, inflation up)
_SIDES = {"goldilocks": (True, False), "reflation": (True, True), "stagflation": (False, True), "slowdown": (False, False)}
DEAD_BAND = 0.05


def classify_regime(growth: float, inflation: float, liquidity: float, previous: Optional[str] = None) -> Tuple[str, float, None]:
    """
    Classify macro regime from signal scores.

    Args:
        growth: Growth signal 0-1 (higher = stronger growth)
        inflation: Inflation signal 0-1 (higher = higher inflation)
        liquidity: Liquidity signal 0-1 (higher = looser conditions)

    Returns:
        Tuple of (regime_name, confidence, None). The third slot used to be a "duration"
        computed as 6 + confidence*18 months — not a measurement — so it is no longer
        produced; callers measure duration from the regime's actual history.
    """
    # Define regime boundaries
    g_strong = growth > 0.6
    g_weak = growth < 0.4
    i_high = inflation > 0.6
    i_low = inflation < 0.4
    l_tight = liquidity < 0.3
    l_loose = liquidity > 0.6

    # Classify based on signal combinations
    if g_strong and i_low and l_loose:
        regime = "goldilocks"
        confidence = 0.75 + (growth - 0.6) * 0.5 + (liquidity - 0.6) * 0.3
    elif g_strong and i_high:
        regime = "reflation"
        confidence = 0.70 + (growth - 0.6) * 0.4 + (inflation - 0.6) * 0.3
    elif g_weak and i_high:
        regime = "stagflation"
        confidence = 0.70 + max((0.4 - growth), 0) * 0.5 + (inflation - 0.6) * 0.3
    elif g_weak and i_low:
        regime = "slowdown"
        confidence = 0.65 + max((0.4 - growth), 0) * 0.4
    elif l_tight and not g_strong:
        # Tight liquidity only signals contraction when growth isn't strong; strong
        # growth + low inflation + tight liquidity falls through to "expansion".
        regime = "contraction"
        confidence = 0.70 + max((0.3 - liquidity), 0) * 0.5
    elif g_strong and i_low:
        regime = "expansion"
        confidence = 0.75 + (growth - 0.6) * 0.4
    elif g_weak and l_loose:
        regime = "recovery"
        confidence = 0.70 + (liquidity - 0.6) * 0.4
    else:
        # Mixed signals - use closest match
        # Split at the 0.5 midpoints; ties go to the growth-up / inflation-down side
        # consistently so e.g. growth=0.5, inflation=0.45 is goldilocks, not reflation.
        # Within DEAD_BAND of a midpoint the axis is a coin flip: keep the previous regime's side so one day's market
        # move (growth here is S&P momentum) doesn't relabel the economy, and report lower confidence.
        g_up, i_up = growth >= 0.5, inflation >= 0.5
        prev = _SIDES.get((previous or "").lower())
        undecided = False
        if abs(growth - 0.5) < DEAD_BAND:
            undecided = True
            if prev:
                g_up = prev[0]
        if abs(inflation - 0.5) < DEAD_BAND:
            undecided = True
            if prev:
                i_up = prev[1]
        regime = {(True, False): "goldilocks", (True, True): "reflation", (False, True): "stagflation", (False, False): "slowdown"}[(g_up, i_up)]
        confidence = 0.50 if undecided else 0.60

    confidence = min(max(confidence, 0.0), 0.95)
    return regime, confidence, None


# A new label must hold this many trading days in a row before the headline switches to it. Replayed daily since 2000
# (S&P, DXY, 10Y, 3M bill, CPI as released), the bare daily rule changed label 9.3 times a year, 149 times for 10 days
# or less; with 5-day confirmation 2.9 times a year and 3 such whipsaws, with slightly better agreement with the
# economy's growth direction (57.0% vs 56.0%) and a wider forward 3-month S&P gap between the playbook's overweight
# and underweight calls (5.6 vs 5.2 pp). A momentum dip of a few days no longer relabels the economy.
CONFIRM_DAYS = 5


def confirmed_regime(raw_labels: List[str], confirm: int = CONFIRM_DAYS) -> Dict[str, Optional[object]]:
    """Run the confirmation rule over daily raw labels (oldest first, the last one is today).

    Returns the confirmed current label, the label it has held since the start of the window, and — when today's raw
    label differs — the pending candidate and how many consecutive days it has held (so the desk sees a switch coming).
    """
    cur: Optional[str] = None
    cand: Optional[str] = None
    n = 0
    for raw in raw_labels:
        if raw is None:
            continue
        if cur is None or raw == cur:
            cur, cand, n = raw, None, 0
            continue
        n = n + 1 if raw == cand else 1
        cand = raw
        if n >= confirm:
            cur, cand, n = raw, None, 0
    return {"current": cur, "pending": cand, "pending_days": n if cand else 0, "confirm_days": confirm}


# Commodity call. The regime's static commodity bias (overweight in reflation / stagflation / recovery) pointed the
# wrong way: replayed daily 2004–26, its overweight periods trailed its underweight ones by 4.7 pp of S&P GSCI
# return over the next 3 months, in both halves of the sample. Following the inflation *direction* instead
# (signals.calculate_inflation_direction: breakevens and commodities over ~3 months) netted +0.6 pp. Weak and
# sample-dependent, but no longer systematically wrong — so the commodity call follows direction when it is known.
DIRECTION_BAND = (0.45, 0.55)


def commodity_tilt(regime: str, inflation_direction: Optional[float] = None) -> str:
    """'overweight' / 'neutral' / 'underweight' for commodities: from the inflation direction when available,
    else the regime's static bias."""
    if inflation_direction is not None:
        lo, hi = DIRECTION_BAND
        return "overweight" if inflation_direction > hi else "underweight" if inflation_direction < lo else "neutral"
    rc = REGIME_CHARACTERISTICS.get((regime or "").strip().lower())
    return rc.commodity_bias if rc else "neutral"


# Duration call. The regime's static duration bias was wrong-way in three of four decades (1990–2026, next-3-month
# 10Y yield move: −17.8, −4.6, −0.7, +19.6 bp per call; −2.5 bp overall). Growth momentum alone (strong → yields up →
# short duration) was +4.2 bp overall but −0.8 in the 1990s and +0.2 in the 2010s. Growth momentum minus carry (the
# 10Y–3M spread against its 5-year norm: a steep curve pays to hold duration) was right-way in every decade
# (+0.2, +5.5, +3.5, +3.7; +3.3 bp overall) — a smaller but consistent edge, so it is the call when both are known.
# Carry alone, yield trends, inflation direction and the policy gap were not consistent.
GROWTH_BAND = (0.4, 0.6)


def duration_tilt(regime: str, growth: Optional[float] = None, carry_z: Optional[float] = None) -> str:
    """'short' / 'neutral' / 'long' duration: growth momentum minus carry when both are known, growth momentum alone
    when only it is, else the regime's static bias."""
    if growth is not None and carry_z is not None:
        score = (growth - 0.5) / 0.2 - carry_z
        return "short" if score > 0 else "long" if score < 0 else "neutral"
    if growth is not None:
        lo, hi = GROWTH_BAND
        return "short" if growth > hi else "long" if growth < lo else "neutral"
    rc = REGIME_CHARACTERISTICS.get((regime or "").strip().lower())
    return rc.duration_bias if rc else "neutral"


# How much each playbook call has been worth, stated next to the call (measured as described above).
CALL_EVIDENCE = {
    "duration": "small edge: right way in each decade since 1990, about 3 bp a call",
    "duration_growth_only": "small edge: right way in 3 of 4 decades since 1990",
    "commodity": "weak edge: positive overall, not every decade",
}


# What the ML forecasts quoted beside a playbook call have been worth for that call (out-of-sample walk-forward
# probabilities, 1990–2026, 3-month holding periods; measured Nov 2026 — docs/UPGRADE_ROUND_2026-11-23.md §74).
ML_CALL_EVIDENCE = {
    "commodity": ("as a commodity signal: +43 bp a quarter over always long 1990–2026, but no better than always long "
                  "since 2004; combining it with the call above was not reliably better"),
    "equity": "out of equities when above 50%: about the same return as always long with less exposure; helped in the 2000s",
    "fed_cut": "information, not a duration signal: going long duration on it lost 17 bp a quarter (cuts are priced)",
}


def commodity_agreement(tilt: str, p_cpi_up: Optional[float]) -> Optional[str]:
    """Whether the ML CPI forecast points the same way as the commodity call (above 50% = inflation up = overweight).
    They agreed in 49% of months 2004–26, so a disagreement is common and is said, not hidden."""
    if p_cpi_up is None or tilt not in ("overweight", "underweight"):
        return None
    return "agrees with the call" if (p_cpi_up > 0.5) == (tilt == "overweight") else "points the other way"


def with_ml(line: str, evidence: Optional[str], key: str) -> str:
    """A playbook line with the ML forecast and what it has been worth for this call — unchanged when the forecast
    has no out-of-sample skill (evidence is None)."""
    return f"{line} — {evidence}; {ML_CALL_EVIDENCE[key]}" if evidence else line


def get_regime_characteristics(regime: str) -> RegimeCharacteristics:
    """Get characteristics for a regime."""
    normalized = regime.lower().strip() if regime else "goldilocks"
    return REGIME_CHARACTERISTICS.get(normalized, REGIME_CHARACTERISTICS["goldilocks"])


def get_all_regimes() -> Dict[str, RegimeCharacteristics]:
    """Get all regime definitions."""
    return REGIME_CHARACTERISTICS.copy()


# ── Regime transition (Phase 6B) ──────────────────────────────────────────────
def empirical_transition_matrix(regimes: List[str]) -> Dict:
    """Count-based P(next | current) from an ordered sequence of regime labels.

    Returns {states, matrix: {from: {to: prob}}, counts, observations, transitions}.
    Pure — the caller supplies the (real, historically-classified) regime series.
    """
    seq = [r for r in regimes if r]
    states = sorted(set(seq))
    counts = {a: {b: 0 for b in states} for a in states}
    for a, b in zip(seq[:-1], seq[1:]):
        counts[a][b] += 1
    matrix: Dict[str, Dict[str, float]] = {}
    for a in states:
        tot = sum(counts[a].values())
        matrix[a] = {b: (round(counts[a][b] / tot, 3) if tot else 0.0) for b in states}
    return {"states": states, "matrix": matrix, "counts": counts,
            "observations": len(seq), "transitions": max(0, len(seq) - 1)}


def forward_outlook(matrix: Dict, current: str) -> Dict:
    """From the transition matrix, the forward (next-period) probabilities for `current`,
    ranked, plus the stay probability and implied expected persistence (1/(1-p_stay))."""
    row = (matrix.get("matrix") or {}).get(current, {})
    ranked = sorted(row.items(), key=lambda kv: kv[1], reverse=True)
    stay = float(row.get(current, 0.0))
    expected = round(1.0 / (1.0 - stay), 1) if 0.0 <= stay < 1.0 else None
    # Most likely change (highest-probability non-stay target)
    change = next(({"to": t, "prob": p} for t, p in ranked if t != current), None)
    return {
        "current": current,
        "ranked": [{"regime": t, "prob": p} for t, p in ranked],
        "stay_prob": round(stay, 3),
        "expected_persistence_periods": expected,
        "most_likely_change": change,
    }


# ── Monthly quadrant regime history (from real monthly macro data) ────────────
_QUADRANT_NAMES = {(True, False): "Goldilocks", (True, True): "Reflation",
                   (False, False): "Slowdown", (False, True): "Stagflation"}


def quadrant_regime_history(growth, inflation, z_window: int = 36, z_min: int = 24):
    """Classify every month into a growth × inflation quadrant.

    growth / inflation: monthly pandas Series (e.g. industrial production YoY, CPI YoY) on a
    calendar-complete index. Each is converted to a BACKWARD-looking rolling z-score (trailing
    `z_window` months, no look-ahead); the quadrant is the sign of each z-score (z >= 0 =
    rising). Months where either input is missing are dropped — never filled.

    Returns a DataFrame indexed by month with columns g_z, i_z, regime, confidence, where
    confidence = clip(0.60 + 0.10·|g_z| + 0.10·|i_z|, 0.50, 0.95).
    """
    import pandas as pd

    def _z(s):
        r = s.rolling(z_window, min_periods=z_min)
        return (s - r.mean()) / r.std()

    out = pd.DataFrame({"g_z": _z(growth), "i_z": _z(inflation)}).dropna()
    out["regime"] = [_QUADRANT_NAMES[(g >= 0, i >= 0)] for g, i in zip(out["g_z"], out["i_z"])]
    out["confidence"] = (0.60 + 0.10 * out["g_z"].abs() + 0.10 * out["i_z"].abs()).clip(0.50, 0.95)
    return out


def confirmed_run_start(labels_oldest_first, confirm: int = CONFIRM_DAYS):
    """When the current confirmed regime began, replaying (date, raw label) pairs oldest first under the same rule as
    confirmed_regime (a new label must hold `confirm` days in a row). The raw labels must come from classify_regime
    with its `previous` hysteresis, as the headline's do — re-classifying days without it breaks the run at once.

    Returns (start_date, bounded, current): start_date is the day the confirmed label last switched (the first label's
    date when it never switched — then bounded is False and the duration is a lower bound); current is the confirmed
    label at the end, so a caller can check it matches its headline. A pending switch never resets the run.
    """
    cur, since, bounded, cand, n, cand_since = None, None, False, None, 0, None
    for d, raw in labels_oldest_first:
        if raw is None:
            continue
        if cur is None:
            cur, since = raw, d
            continue
        if raw == cur:
            cand, n = None, 0
            continue
        if raw == cand:
            n += 1
        else:
            cand, n, cand_since = raw, 1, d
        if n >= confirm:
            cur, since, bounded, cand, n = raw, cand_since, True, None, 0
    return since, bounded, cur


def current_run_length(regimes) -> int:
    """Number of consecutive trailing entries equal to the last one."""
    seq = list(regimes)
    if not seq:
        return 0
    n = 0
    for r in reversed(seq):
        if r != seq[-1]:
            break
        n += 1
    return n


# ── Regime call record and score drivers (shown with the headline) ─────────────
GROWTH_UP = {"goldilocks", "reflation", "expansion", "recovery"}
GROWTH_DOWN = {"stagflation", "slowdown", "contraction"}


def confirmed_path(labels_oldest_first: List[str], confirm: int = CONFIRM_DAYS) -> List[Optional[str]]:
    """The confirmed label on each day under the confirmation rule (same rule as confirmed_run_start)."""
    cur, cand, n, out = None, None, 0, []
    for raw in labels_oldest_first:
        if raw is not None:
            if cur is None:
                cur = raw
            elif raw == cur:
                cand, n = None, 0
            else:
                n = n + 1 if raw == cand else 1
                cand = raw
                if n >= confirm:
                    cur, cand, n = raw, None, 0
        out.append(cur)
    return out


def regime_call_record(confirmed: List[Optional[str]], closes: List[Optional[float]], horizon: int = 63) -> Dict:
    """Per confirmed label: how often its growth side matched the sign of the S&P's next `horizon`-day return.

    A growth-up call (goldilocks / reflation / expansion / recovery) is a hit when the forward return is positive, a
    growth-down call when it is negative. Days without a complete forward window are not scored. Overlapping windows:
    consecutive days are not independent, so the count of days overstates the evidence — `episodes` is reported too."""
    by: Dict[str, Dict] = {}
    for i, lab in enumerate(confirmed):
        if lab is None or i + horizon >= len(closes) or closes[i] is None or closes[i + horizon] is None:
            continue
        side = "up" if lab.lower() in GROWTH_UP else "down" if lab.lower() in GROWTH_DOWN else None
        if side is None:
            continue
        fwd = closes[i + horizon] / closes[i] - 1.0
        hit = (fwd > 0) if side == "up" else (fwd < 0)
        b = by.setdefault(lab, {"days": 0, "hits": 0, "fwd": [], "episodes": 0, "_last": None})
        b["days"] += 1
        b["hits"] += int(hit)
        b["fwd"].append(fwd)
        if b["_last"] != i - 1:
            b["episodes"] += 1
        b["_last"] = i
    return {lab: {"days_scored": b["days"], "episodes": b["episodes"], "hit_rate": round(b["hits"] / b["days"], 3),
                  "mean_forward_return": round(sum(b["fwd"]) / len(b["fwd"]), 4), "side": "growth up" if lab.lower() in GROWTH_UP else "growth down"}
            for lab, b in by.items() if b["days"]}


def score_drivers(now: Dict[str, float], then: Dict[str, float], days: int) -> List[Dict]:
    """Which regime inputs (0–1 scores) moved over `days`, largest first, with the classifier thresholds crossed."""
    out = []
    for k in ("growth", "inflation", "liquidity"):
        a, b = then.get(k), now.get(k)
        if a is None or b is None:
            out.append({"input": k, "now": b, "then": a, "change": None, "crossed": []})
            continue
        lines = (0.3, 0.6) if k == "liquidity" else (0.4, 0.5, 0.6)
        crossed = [t for t in lines if (a - t) * (b - t) < 0]
        out.append({"input": k, "now": round(b, 3), "then": round(a, 3), "change": round(b - a, 3), "crossed": list(crossed)})
    return sorted(out, key=lambda r: -abs(r["change"] or 0))
