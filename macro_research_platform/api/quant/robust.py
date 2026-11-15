"""
Performance statistics and robustness tests for Quant Lab backtests.

Why each test exists (the ways backtests mislead):
  * Multiple testing — trying many variants and keeping the best inflates the Sharpe.
    Deflated Sharpe Ratio (Bailey & López de Prado 2014) and the t > 3 hurdle of Harvey,
    Liu & Zhu (2016) correct for it; PBO via combinatorially symmetric cross-validation
    (Bailey, Borwein, López de Prado & Zhu 2017) measures it directly for a parameter sweep.
  * Overfitting to one period — in-sample vs out-of-sample split and year-by-year
    consistency.
  * Estimation noise — stationary block-bootstrap confidence intervals (Politis & Romano 1994).
  * Implementation — cost sensitivity (short-term strategies often die after costs:
    reversal profits largely vanish net of trading costs), execution delay, and whether a
    volatility target actually helps out of sample (Cederburg et al. 2020 found vol-managed
    versions underperform in 72 of 103 equity strategies).
"""
from __future__ import annotations

import math
from itertools import combinations
from typing import Any, Dict, Optional, Sequence

import numpy as np

PPY = 252
MIN_OBS = 20                      # fewer observations: dispersion-based statistics are reported as unavailable
EPS = 1e-12                       # a standard deviation below this is treated as zero (a constant series)
CONVENTION = "quant-stats-2026-11"   # docs/QUANT_STATISTICS.md


def _years(dates: Sequence[str]) -> float:
    from datetime import date
    return max((date.fromisoformat(str(dates[-1])[:10]) - date.fromisoformat(str(dates[0])[:10])).days / 365.25, 1 / 365.25)


def periods_per_year(dates: Optional[Sequence[str]]) -> float:
    """Observations a year: 252 unless the observed calendar differs from it by more than 5% (crypto: ~365, a global
    union calendar: ~260) — the same rule as the Code Lab engine's `periods_per_year`."""
    if not dates or len(dates) < 2:
        return float(PPY)
    actual = (len(dates) - 1) / _years(dates)
    return actual if abs(actual / PPY - 1) > 0.05 else float(PPY)


def observed(r: np.ndarray, dates: Optional[Sequence[str]] = None):
    """Drop missing and non-finite returns (never zero-fill them). Returns (returns, dates or None, missing count)."""
    r = np.asarray(r, float)
    ok = np.isfinite(r)
    d = [dates[i] for i in np.flatnonzero(ok)] if dates is not None and len(dates) == len(r) else None
    return r[ok], d, int((~ok).sum())


def irregular_intervals(dates: Optional[Sequence[str]]) -> Optional[int]:
    """How many returns span an unusually long interval (more than 2.5× the median gap and more than 4 calendar days):
    multi-period returns inside a series treated as single-period (e.g. a week of missing sessions folded into one
    return). Reported, not corrected."""
    if not dates or len(dates) < 3:
        return None
    from datetime import date
    ds = [date.fromisoformat(str(x)[:10]) for x in dates]
    gaps = np.array([(b - a).days for a, b in zip(ds[:-1], ds[1:])], float)
    med = float(np.median(gaps))
    return int(((gaps > 2.5 * med) & (gaps > 4)).sum())


def downside_deviation(ex: np.ndarray) -> float:
    """√ mean(min(x, 0)²) over ALL observations (target = the cash rate, i.e. 0 excess) — not the standard deviation
    of the negative observations alone."""
    ex = np.asarray(ex, float)
    return float(math.sqrt(np.mean(np.minimum(ex, 0.0) ** 2))) if ex.size else 0.0


def sharpe(r: np.ndarray, dates: Optional[Sequence[str]] = None, ccy: str = "USD") -> Optional[float]:
    """Annualised Sharpe ratio of returns above the account currency's cash rate (when dates are given; pass
    already-excess returns without dates). Missing values are dropped; None for fewer than MIN_OBS observations or
    a constant series."""
    from api.quant import rates
    r, d, _ = observed(r, dates)
    if d is not None:
        r = r - rates.daily(d, ccy).to_numpy()
    if r.size < MIN_OBS:
        return None
    sd = r.std(ddof=1)
    if not sd > EPS:
        return None
    return float(r.mean() / sd * math.sqrt(periods_per_year(d)))


def _r(v: Optional[float], dp: int) -> Optional[float]:
    return None if v is None or not math.isfinite(v) else round(float(v), dp)


def metrics(r: np.ndarray, dates: Sequence[str], ccy: str = "USD") -> Dict[str, Any]:
    """Headline statistics under one convention (docs/QUANT_STATISTICS.md):

    * missing / non-finite returns are dropped and counted (`missing`), never treated as 0%;
    * annualisation by the observed calendar (`periods_per_year`);
    * Sharpe, Sortino and the t-statistic use returns in excess of the account currency's cash rate, aligned by
      date (as-of, never a later value); Sortino uses the downside deviation over all observations;
    * CAGR uses calendar years between the first and last observation; drawdowns include the starting capital;
    * fewer than MIN_OBS observations or a constant series: dispersion statistics are None, with `reason`.
    Values are rounded for display only; every derived value is computed from unrounded inputs."""
    from api.quant import rates
    raw = np.asarray(r, float)
    fin = np.flatnonzero(np.isfinite(raw))
    if fin.size:                                  # leading / trailing gaps are outside the record, not missing returns
        raw = raw[fin[0]:fin[-1] + 1]
        dates = list(dates)[fin[0]:fin[-1] + 1] if dates is not None and len(dates) == len(r) else dates
    r, d, missing = observed(raw, dates)
    n = int(r.size)
    keys = ("total_return", "cagr", "vol", "sharpe", "cash_rate", "sortino", "max_drawdown", "calmar",
            "longest_underwater_days", "hit_rate_days", "t_stat", "years", "skew", "worst_day", "best_day")
    out: Dict[str, Any] = {k: None for k in keys}
    out.update(observations=n, missing=missing, convention=CONVENTION, chained_observed_return=None, irregular_intervals=None)
    if n < 2:
        out["reason"] = "fewer than two observed returns"
        return out
    ppy = periods_per_year(d)
    rf = rates.daily(d, ccy).to_numpy() if d is not None else np.zeros(n)
    ex = r - rf
    eq = np.cumprod(1 + r)
    yrs = _years(d) if d is not None else n / ppy
    cagr = float(eq[-1] ** (1 / yrs) - 1) if eq[-1] > 0 else -1.0
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
    dd = eq / peak - 1
    under, longest, cur = dd < 0, 0, 0
    for u in under:
        cur = cur + 1 if u else 0
        longest = max(longest, cur)
    mdd = float(dd.min())
    out.update(irregular_intervals=irregular_intervals(d), chained_observed_return=_r(eq[-1] - 1, 4))
    if missing:
        # an unknown return inside the record: wealth after it, CAGR and drawdowns are unknown — dropping it would
        # treat it as 0% and make the record look continuous
        out["reason"] = (f"{missing} unknown return(s) inside the record: total return, CAGR and drawdowns are not "
                         "computed; chained_observed_return compounds the observed returns only")
        out.update(hit_rate_days=_r(float((r > 0).mean()), 3), years=_r(yrs, 1), cash_rate=_r(float(rf.mean() * ppy), 4),
                   worst_day=_r(float(r.min()), 4), best_day=_r(float(r.max()), 4), periods_per_year=_r(ppy, 1))
        if n >= MIN_OBS:
            sd_r, sd_ex = float(r.std(ddof=1)), float(ex.std(ddof=1))
            out["vol"] = _r(sd_r * math.sqrt(ppy), 4)
            if sd_ex > EPS:
                out["sharpe"] = _r(ex.mean() / sd_ex * math.sqrt(ppy), 3)
                out["t_stat"] = _r(ex.mean() / (sd_ex / math.sqrt(n)), 2)
            ddv = downside_deviation(ex)
            out["sortino"] = _r(ex.mean() / ddv * math.sqrt(ppy), 3) if ddv > EPS else None
            out["skew"] = _r(_skew(r), 2) if sd_r > EPS else None
        return out
    out.update(total_return=_r(eq[-1] - 1, 4), cagr=_r(cagr, 4), max_drawdown=_r(mdd, 4),
               calmar=_r(cagr / abs(mdd), 3) if mdd < 0 else None, longest_underwater_days=int(longest),
               hit_rate_days=_r(float((r > 0).mean()), 3), years=_r(yrs, 1), cash_rate=_r(float(rf.mean() * ppy), 4),
               worst_day=_r(float(r.min()), 4), best_day=_r(float(r.max()), 4), periods_per_year=_r(ppy, 1))
    if n < MIN_OBS:
        out["reason"] = f"{n} observations — at least {MIN_OBS} are needed for volatility, Sharpe and Sortino"
        return out
    sd_r, sd_ex = float(r.std(ddof=1)), float(ex.std(ddof=1))
    out["vol"] = _r(sd_r * math.sqrt(ppy), 4)
    if sd_ex > EPS:
        out["sharpe"] = _r(ex.mean() / sd_ex * math.sqrt(ppy), 3)
        out["t_stat"] = _r(ex.mean() / (sd_ex / math.sqrt(n)), 2)
    else:
        out["reason"] = "constant series — dispersion statistics are undefined"
    ddv = downside_deviation(ex)
    out["sortino"] = _r(ex.mean() / ddv * math.sqrt(ppy), 3) if ddv > EPS else None
    out["skew"] = _r(_skew(r), 2) if sd_r > EPS else None
    return out


def _skew(r):
    """Population skewness (the moment form used by the PSR / DSR formulas)."""
    s = r.std()
    return float(((r - r.mean()) ** 3).mean() / s ** 3) if s > EPS else 0.0


def _kurt(r):
    """Population (non-excess) kurtosis, 3 for a normal distribution."""
    s = r.std()
    return float(((r - r.mean()) ** 4).mean() / s ** 4) if s > EPS else 3.0


def monthly_table(r: np.ndarray, dates: Sequence[str]) -> Dict[str, Any]:
    """Monthly and yearly compounded returns from daily returns (missing days are dropped, not zero-filled;
    `observations` counts the days each month is built from)."""
    r, dates, _ = observed(r, dates)
    dates = dates or []
    by: Dict[str, Dict[str, float]] = {}
    keys = [d[:7] for d in dates]
    out_m: Dict[str, float] = {}
    i = 0
    while i < len(keys):
        j = i
        while j < len(keys) and keys[j] == keys[i]:
            j += 1
        out_m[keys[i]] = float(np.prod(1 + r[i:j]) - 1)
        i = j
    for k, v in out_m.items():
        by.setdefault(k[:4], {})[k[5:]] = round(v, 4)
    years = {y: round(float(np.prod([1 + v for v in m.values()]) - 1), 4) for y, m in by.items()}
    vals = np.array(list(out_m.values()))
    return {"months": by, "years": years,
            "best_month": round(float(vals.max()), 4) if vals.size else None,
            "worst_month": round(float(vals.min()), 4) if vals.size else None,
            "pct_positive_months": round(float((vals > 0).mean()), 3) if vals.size else None,
            "pct_positive_years": round(float(np.mean([v > 0 for v in years.values()])), 3) if years else None,
            "monthly": out_m}


def vs_benchmark(r: np.ndarray, b: np.ndarray, monthly_r: Dict[str, float], monthly_b: Dict[str, float],
                 dates: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Beta, alpha, correlation, tracking error and information ratio vs a benchmark, on the days BOTH are observed.
    A return-space regression (r = α + β·b): alpha is the annualised intercept, not a CAPM excess-return alpha."""
    r, b = np.asarray(r, float), np.asarray(b, float)
    if r.size != b.size:
        return {}
    ok = np.isfinite(r) & np.isfinite(b)
    d = [dates[i] for i in np.flatnonzero(ok)] if dates is not None and len(dates) == len(ok) else None
    r, b = r[ok], b[ok]
    if r.size < 60 or not b.std() > EPS:
        return {}
    ppy = periods_per_year(d)
    beta = float(np.cov(r, b)[0, 1] / b.var(ddof=1))
    alpha = float((r.mean() - beta * b.mean()) * ppy)
    active = r - b
    te = float(active.std(ddof=1) * math.sqrt(ppy))
    ks = [k for k in monthly_r if k in monthly_b]
    mr, mb = np.array([monthly_r[k] for k in ks]), np.array([monthly_b[k] for k in ks])
    up, dn = mb > 0, mb < 0
    return {"beta": round(beta, 3), "alpha_annual": round(alpha, 4), "correlation": round(float(np.corrcoef(r, b)[0, 1]), 3),
            "tracking_error": round(te, 4), "information_ratio": round(float(active.mean() * ppy / te), 3) if te > 0 else None,
            "up_capture": round(float(mr[up].mean() / mb[up].mean()), 3) if up.any() and mb[up].mean() != 0 else None,
            "down_capture": round(float(mr[dn].mean() / mb[dn].mean()), 3) if dn.any() and mb[dn].mean() != 0 else None,
            "return_in_benchmark_down_months": round(float(mr[dn].mean()), 4) if dn.any() else None,
            "observations": int(r.size), "alpha_basis": "return-space regression intercept, annualised"}


def psr(r: np.ndarray, sr_benchmark: float = 0.0) -> Optional[float]:
    """Probabilistic Sharpe Ratio: P(true per-period Sharpe > benchmark), skew/kurtosis-adjusted."""
    from scipy.stats import norm
    r = r[np.isfinite(r)]
    n = r.size
    if n < 30 or r.std(ddof=1) == 0:
        return None
    sr = r.mean() / r.std(ddof=1)
    den = math.sqrt(max(1e-12, 1 - _skew(r) * sr + (_kurt(r) - 1) / 4 * sr ** 2))
    return float(norm.cdf((sr - sr_benchmark) * math.sqrt(n - 1) / den))


def deflated_sharpe(r: np.ndarray, n_trials: int, trial_sharpes: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """DSR: PSR against the expected maximum Sharpe of `n_trials` (Bailey & López de Prado 2014).
    The variance of trial Sharpes is taken from `trial_sharpes` (per-period) when ≥ 2 are known,
    else from the sampling error of a Sharpe estimate."""
    r = r[np.isfinite(r)]
    n = r.size
    if n < 30 or r.std(ddof=1) == 0:
        return {}
    n_trials = max(1, int(n_trials))
    if n_trials == 1:
        return {"dsr": psr(r, 0.0), "trials": 1, "sr0_annual": 0.0}
    from scipy.stats import norm
    ts = np.array([x for x in (trial_sharpes or []) if x is not None and np.isfinite(x)], float)
    var = float(ts.var(ddof=1)) if ts.size >= 2 else 1.0 / (n - 1)
    g = 0.5772156649
    e_max = math.sqrt(var) * ((1 - g) * norm.ppf(1 - 1 / n_trials) + g * norm.ppf(1 - 1 / (n_trials * math.e)))
    return {"dsr": psr(r, e_max), "trials": n_trials, "sr0_annual": round(e_max * math.sqrt(PPY), 3)}


def block_bootstrap(r: np.ndarray, n: int = 600, block: int = 21, seed: int = 7,
                    dates: Optional[Sequence[str]] = None, ccy: str = "USD") -> Dict[str, Any]:
    """Stationary block bootstrap (Politis & Romano 1994): 5–95% ranges of Sharpe and CAGR.
    Vectorised: each path restarts at a random day with probability 1/block, else continues.
    Missing returns are dropped (not resampled as 0%). With `dates` the Sharpe is on returns above the cash rate
    (the headline convention); without, the Sharpe is of the series as given (`sharpe_basis` says which)."""
    from api.quant import rates
    r, d, _ = observed(r, dates)
    ex = r - rates.daily(d, ccy).to_numpy() if d is not None else r
    ppy = periods_per_year(d)
    T = r.size
    if T < 120:
        return {}
    rng = np.random.default_rng(seed)
    sh, cg = [], []
    ar = np.arange(T)
    for chunk in range(0, n, 100):                         # bounded memory: 100 paths at a time
        k = min(100, n - chunk)
        restart = rng.random((k, T)) < 1.0 / block
        restart[:, 0] = True
        starts = rng.integers(0, T, size=(k, T))
        last = np.maximum.accumulate(np.where(restart, ar, 0), axis=1)
        idx = (np.take_along_axis(starts, last, axis=1) + (ar - last)) % T
        x, xe = r[idx], ex[idx]
        s = xe.std(axis=1, ddof=1)
        sh.append(np.where(s > EPS, xe.mean(axis=1) / np.where(s > EPS, s, 1) * math.sqrt(ppy), 0.0))
        g = np.exp(np.log1p(np.clip(x, -0.999999, None)).sum(axis=1))
        cg.append(np.where(g > 0, g ** (ppy / T) - 1, -1.0))
    sh, cg = np.concatenate(sh), np.concatenate(cg)
    return {"sharpe_p05": round(float(np.percentile(sh, 5)), 3), "sharpe_p95": round(float(np.percentile(sh, 95)), 3),
            "cagr_p05": round(float(np.percentile(cg, 5)), 4), "cagr_p95": round(float(np.percentile(cg, 95)), 4),
            "prob_sharpe_negative": round(float((sh < 0).mean()), 3), "samples": n, "block_days": block,
            "sharpe_basis": "excess of the cash rate" if d is not None else "as given"}


def is_oos(r: np.ndarray, dates: Sequence[str], split: float = 0.7, ccy: str = "USD") -> Dict[str, Any]:
    """In-sample vs out-of-sample Sharpe at a split (default 70 / 30 of the observed returns), both on returns above
    the cash rate — the same basis as the headline Sharpe."""
    r, dates, _ = observed(r, dates)
    dates = dates or []
    k = int(len(r) * split)
    if k < 250 or len(r) - k < 120 or len(dates) != len(r):
        return {}
    a, b = sharpe(r[:k], dates[:k], ccy), sharpe(r[k:], dates[k:], ccy)
    return {"split_date": dates[k], "is_sharpe": round(a, 3) if a is not None else None,
            "oos_sharpe": round(b, 3) if b is not None else None,
            "decay": round(1 - b / a, 3) if a and b is not None and a > 0 else None,
            "basis": "chronological split of one backtest: the later segment is out-of-sample only if nothing was tuned on it"}


def pbo_cscv(matrix: np.ndarray, s: int = 10) -> Dict[str, Any]:
    """Probability of Backtest Overfitting via CSCV. `matrix` is T × N (daily returns of N
    variants). Split time into S blocks; for every half/half split, take the in-sample best
    variant and see where it ranks out of sample. PBO = share of splits where it lands in
    the bottom half (logit ≤ 0)."""
    T, N = matrix.shape
    if N < 2 or T < s * 40:
        return {}
    blocks = np.array_split(np.arange(T), s)
    lambdas = []
    oos_of_best = []
    for comb in combinations(range(s), s // 2):
        is_idx = np.concatenate([blocks[i] for i in comb])
        oos_idx = np.concatenate([blocks[i] for i in range(s) if i not in comb])
        def sr(m):
            sd = m.std(axis=0, ddof=1)
            return np.where(sd > 0, m.mean(axis=0) / np.where(sd > 0, sd, 1), -np.inf)
        s_is, s_oos = sr(matrix[is_idx]), sr(matrix[oos_idx])
        best = int(np.argmax(s_is))
        rank = float((s_oos < s_oos[best]).sum() + 1) / (N + 1)        # relative rank in (0,1)
        rank = min(max(rank, 1e-6), 1 - 1e-6)
        lambdas.append(math.log(rank / (1 - rank)))
        oos_of_best.append(float(s_oos[best] * math.sqrt(PPY)))
    lam = np.array(lambdas)
    return {"pbo": round(float((lam <= 0).mean()), 3), "splits": int(lam.size), "blocks": s,
            "median_oos_sharpe_of_is_best": round(float(np.median(oos_of_best)), 3)}


def haircut_sharpe(sr_annual: Optional[float], years: Optional[float], n_trials: int) -> Dict[str, Any]:
    """The Sharpe ratio after a multiple-testing correction for the number of variants tried (Harvey & Liu,
    "Backtesting", J. Portfolio Management, 2015).

    The single-test p-value of t = SR·√years is inflated to N·p (Bonferroni — equal to Holm for the best of N
    when the others' p-values are unknown) and to N·p·Σ1/i (Benjamini–Hochberg–Yekutieli, its conservative
    worst-rank form); the haircut Sharpe is the Sharpe whose t-statistic matches the adjusted p-value.

    Returns:
        {p_single, bonferroni: {p, sharpe, haircut}, bhy: {...}, trials} — haircut is the share of the Sharpe lost.
    """
    from statistics import NormalDist
    nd = NormalDist()
    if sr_annual is None or not years or years <= 0 or sr_annual <= 0:
        return {"available": False, "reason": "needs a positive Sharpe ratio and its history length"}
    n = max(1, int(n_trials))
    t = sr_annual * math.sqrt(years)
    p = 2 * (1 - nd.cdf(t))

    def adj(p_adj: float) -> Dict[str, float]:
        p_adj = min(1.0, p_adj)
        t_adj = nd.inv_cdf(1 - p_adj / 2) if p_adj < 1 else 0.0
        sr_adj = max(0.0, t_adj / math.sqrt(years))
        return {"p": round(p_adj, 4), "sharpe": round(sr_adj, 3), "haircut": round(1 - sr_adj / sr_annual, 3)}

    c_n = sum(1 / i for i in range(1, n + 1))
    return {"available": True, "trials": n, "t_stat": round(t, 2), "p_single": round(p, 5),
            "bonferroni": adj(n * p), "bhy": adj(n * p * c_n),
            "note": "Harvey & Liu (2015): the more variants tried, the more of the Sharpe is plausibly luck."}


def min_backtest_length(sr_annual: Optional[float], n_trials: int) -> Dict[str, Any]:
    """Minimum backtest length (Bailey, Borwein, López de Prado & Zhu, "Pseudo-mathematics and financial
    charlatanism", Notices of the AMS, 2014): the years of data needed before an annual Sharpe of `sr_annual` is
    unlikely to be the best of `n_trials` skill-less variants — E[max of N standard normals] / SR, squared:

        MinBTL ≈ ((1 − γ)·Z⁻¹[1 − 1/N] + γ·Z⁻¹[1 − 1/(N·e)])² / SR²     (γ = Euler–Mascheroni)
    """
    from statistics import NormalDist
    if sr_annual is None or sr_annual <= 0:
        return {"available": False, "reason": "needs a positive Sharpe ratio"}
    n = max(1, int(n_trials))
    if n == 1:
        return {"available": True, "trials": 1, "years": 0.0, "note": "One trial: no selection bias to correct for."}
    nd, g = NormalDist(), 0.5772156649
    e_max = (1 - g) * nd.inv_cdf(1 - 1 / n) + g * nd.inv_cdf(1 - 1 / (n * math.e))
    return {"available": True, "trials": n, "years": round((e_max / sr_annual) ** 2, 1), "expected_max_sharpe_of_noise": round(e_max, 3),
            "note": "Bailey, Borwein, López de Prado & Zhu (2014)."}


def break_even_cost(gross: np.ndarray, cost: np.ndarray, bps: Optional[float]) -> Optional[Dict[str, Any]]:
    """The cost level at which the strategy stops making money: net mean = gross mean − m × cost mean = 0 →
    m* = gross / cost; in bps, m* × the modelled cost level. None when costs are zero or the gross return is
    not positive."""
    g, c = float(np.nanmean(gross)), float(np.nanmean(cost))
    if c <= 0 or g <= 0:
        return None
    m = g / c
    return {"multiple": round(m, 2), "bps": round(m * bps, 1) if bps is not None else None,
            "note": f"Costs could rise {m:.1f}× before the average return reaches zero."}


def verdict(stats: Dict[str, Any]) -> Dict[str, Any]:
    """Plain-English grade from the robustness evidence (not a promise of future returns)."""
    reasons, score = [], 0
    m = stats.get("metrics") or {}
    rb = stats.get("robustness") or {}
    dsr = (rb.get("deflated_sharpe") or {}).get("dsr")
    t = m.get("t_stat")
    oos = rb.get("is_oos") or {}
    boot = rb.get("bootstrap") or {}
    cost2 = next((c for c in rb.get("cost_sensitivity") or [] if c["multiple"] == 2), None)
    if t is not None:
        if t >= 3:
            score += 2; reasons.append(f"t-stat {t:.1f} clears the t > 3 hurdle for new strategies (Harvey, Liu & Zhu 2016).")
        elif t >= 2:
            score += 1; reasons.append(f"t-stat {t:.1f}: significant by classic standards but below the t > 3 hurdle that accounts for data mining.")
        else:
            score -= 1; reasons.append(f"t-stat {t:.1f}: the average return is not distinguishable from zero.")
    if dsr is not None:
        if dsr >= 0.95:
            score += 2; reasons.append(f"Deflated Sharpe {dsr:.0%} after {rb['deflated_sharpe']['trials']} variant(s) tried — survives the multiple-testing correction.")
        elif dsr >= 0.5:
            reasons.append(f"Deflated Sharpe {dsr:.0%} after {rb['deflated_sharpe']['trials']} variant(s): more likely real than not, but not conclusive.")
        else:
            score -= 2; reasons.append(f"Deflated Sharpe {dsr:.0%} after {rb['deflated_sharpe']['trials']} variant(s): the result is plausibly luck from trying variants.")
    if oos.get("oos_sharpe") is not None and oos.get("is_sharpe"):
        if oos["oos_sharpe"] <= 0:
            score -= 2; reasons.append(f"Out of sample (after {oos['split_date']}) the Sharpe is {oos['oos_sharpe']:.2f} — the edge did not persist.")
        elif oos.get("decay") is not None and oos["decay"] > 0.5:
            score -= 1; reasons.append(f"Sharpe fell {oos['decay']:.0%} out of sample — typical of overfitting or a fading anomaly (McLean & Pontiff 2016 find ~ -58% after publication).")
        else:
            score += 1; reasons.append(f"Out-of-sample Sharpe {oos['oos_sharpe']:.2f} vs {oos['is_sharpe']:.2f} in sample — holds up.")
    if boot.get("sharpe_p05") is not None:
        if boot["sharpe_p05"] > 0:
            score += 1; reasons.append(f"90% bootstrap range of Sharpe {boot['sharpe_p05']:.2f} to {boot['sharpe_p95']:.2f} excludes zero.")
        else:
            reasons.append(f"90% bootstrap range of Sharpe {boot['sharpe_p05']:.2f} to {boot['sharpe_p95']:.2f} includes zero.")
    if cost2 and cost2.get("sharpe") is not None and m.get("sharpe"):
        if cost2["sharpe"] < 0.5 * m["sharpe"]:
            score -= 1; reasons.append(f"Doubling costs cuts the Sharpe to {cost2['sharpe']:.2f} — fragile to execution.")
    fa = rb.get("factor_attribution") or {}
    if fa.get("available") and fa.get("r2") is not None and fa["r2"] > 0.5:
        if fa.get("alpha_t") is not None and fa["alpha_t"] < 2:
            score -= 1
            top = max(fa["loadings"], key=lambda x: abs(x["t"]) if x["factor"] != "Mkt-RF" else 0)
            reasons.append(f"Mostly known factor exposure: alpha after Fama–French 5 + momentum is {fa['alpha_annual']:+.1%}/yr "
                           f"(t = {fa['alpha_t']:.1f}); the biggest tilt is {top['name'].lower()} (β {top['beta']:+.2f}). "
                           "You could get most of this from cheap factor ETFs.")
        elif fa.get("alpha_t") is not None and fa["alpha_t"] >= 3:
            score += 1
            reasons.append(f"Alpha survives the factor model: {fa['alpha_annual']:+.1%}/yr after Fama–French 5 + momentum (t = {fa['alpha_t']:.1f}).")
    hc = (rb.get("haircut_sharpe") or {}).get("bhy") if (rb.get("haircut_sharpe") or {}).get("available") else None
    if hc and (rb["haircut_sharpe"]["trials"] or 1) > 1:
        if hc["haircut"] >= 0.5:
            score -= 1
        reasons.append(f"After a multiple-testing haircut for {rb['haircut_sharpe']['trials']} variant(s) (Harvey & Liu 2015, BHY) the Sharpe is "
                       f"{hc['sharpe']:.2f} — {hc['haircut']:.0%} of it could be luck from the search.")
    mb = rb.get("min_backtest_length") or {}
    if mb.get("available") and mb.get("years") and m.get("years") is not None and mb["trials"] > 1:
        if m["years"] < mb["years"]:
            score -= 1
            reasons.append(f"The record ({m['years']:.0f} years) is shorter than the minimum backtest length ({mb['years']:.0f} years) for "
                           f"{mb['trials']} trials: the best of that many random strategies would look this good (Bailey et al. 2014).")
        else:
            reasons.append(f"Long enough for {mb['trials']} trials: {m['years']:.0f} years against a minimum of {mb['years']:.0f} (Bailey et al. 2014).")
    be = rb.get("break_even_cost")
    if be:
        if be["multiple"] < 1.5:
            score -= 1
        reasons.append(f"Break-even cost: {be['multiple']:.1f}× the modelled costs" + (f" (≈{be['bps']:.0f} bp per trade)" if be.get("bps") else "")
                       + (" — little room for worse execution." if be["multiple"] < 1.5 else "."))
    if m.get("years") is not None and m["years"] < 5:
        score -= 1; reasons.append(f"Only {m['years']:.0f} years of history — too short to judge.")
    grade = "promising" if score >= 4 else "mixed" if score >= 1 else "weak"
    if grade == "promising" and t is not None and t < 3:
        grade = "mixed"                      # HLZ: below t = 3 the evidence is not conclusive
        reasons.append("Capped at 'mixed' because the t-stat is below 3 — a longer record or a stronger edge is needed.")
    label = {"promising": "Promising — robust on the tests run",
             "mixed": "Mixed — some evidence, not conclusive",
             "weak": "Weak — likely noise or overfit"}[grade]
    return {"grade": grade, "label": label, "score": score, "reasons": reasons}
