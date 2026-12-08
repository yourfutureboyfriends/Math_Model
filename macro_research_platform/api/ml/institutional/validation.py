"""Purging uses target windows; walk-forward also enforces actual label availability."""
from __future__ import annotations
from collections.abc import Iterator,Callable
from typing import Any
import numpy as np
import pandas as pd
from api.ml.institutional.data import utc


def _times(values: object) -> pd.DatetimeIndex:
    result = pd.DatetimeIndex(values)
    if result.tz is None or result.hasnans:
        raise ValueError('Use non-null timezone-aware timestamps')
    return result.tz_convert('UTC')


class PurgedKFold:
    """Symmetric purged K-fold for research selection; may train on later folds.

    Use WalkForward for a deployment replay. Fit scalers, PCA and graph link
    estimation inside each training fold. Embargo is applied on both sides.
    """
    def __init__(self, folds: int = 5, embargo: str = '30D') -> None:
        if folds<2:
            raise ValueError('Need at least two folds')
        self.folds,self.embargo = folds,pd.Timedelta(embargo)
        if self.embargo<pd.Timedelta(0):
            raise ValueError('Negative embargo')

    def split(self, starts: object, ends: object) -> Iterator[tuple[np.ndarray,np.ndarray]]:
        a,b = _times(starts),_times(ends)
        if len(a)!=len(b) or len(a)<self.folds or not a.is_monotonic_increasing or (b<a).any():
            raise ValueError('Invalid ordered target intervals')
        for test in np.array_split(np.arange(len(a)),self.folds):
            keep = (b < a[test].min()-self.embargo) | (a > b[test].max()+self.embargo)
            train = np.flatnonzero(keep)
            if len(train):
                yield train,test


class WalkForward:
    """Expanding/rolling training; only labels released before validation origin."""
    def __init__(self, min_train: int = 120, validation_rows: int = 30, step: int = 30,
                 embargo: str = '30D', train_rows: int | None = None) -> None:
        if min(min_train,validation_rows,step)<1:
            raise ValueError('Window sizes must be positive')
        self.min_train,self.validation_rows,self.step = min_train,validation_rows,step
        self.embargo,self.train_rows = pd.Timedelta(embargo),train_rows
        if self.embargo<pd.Timedelta(0):
            raise ValueError('Negative embargo')

    def split(self, starts: object, ends: object, known_at: object) -> Iterator[tuple[np.ndarray,np.ndarray]]:
        a,b,k = _times(starts),_times(ends),_times(known_at)
        if not len(a)==len(b)==len(k) or not a.is_monotonic_increasing or (b<a).any() or (k<b).any():
            raise ValueError('Invalid label windows or availability')
        for first in range(self.min_train,len(a),self.step):
            cutoff = a[first]-self.embargo
            train = np.flatnonzero((a<a[first]) & (b<cutoff) & (k<=cutoff))
            if self.train_rows is not None:
                train = train[-self.train_rows:]
            if len(train)>=self.min_train:
                yield train,np.arange(first,min(first+self.validation_rows,len(a)))


class WalkForwardOptimization:
    """Execute fold-local fitting; callbacks own the explicit PIT feature adapter.

    `fit(train_indices, cutoff)` must fit transforms, link estimates and model
    using only those rows, returning an object with `trained_through`.
    `predict(fitted, test_indices)` returns timestamped audited forecast rows.
    No foundation checkpoint trained beyond the fold cutoff may be reused.
    """
    def __init__(self, splitter: WalkForward) -> None:
        self.splitter = splitter

    def run(self, starts: object, ends: object, known_at: object, fit: Callable[[np.ndarray,pd.Timestamp],Any], predict: Callable[[Any,np.ndarray],pd.DataFrame]) -> pd.DataFrame:
        a = _times(starts)
        records = []
        for train,test in self.splitter.split(starts,ends,known_at):
            cutoff = a[test[0]]-self.splitter.embargo
            fitted = fit(train,cutoff)
            if not hasattr(fitted,'trained_through') or pd.Timestamp(fitted.trained_through)>cutoff:
                raise ValueError('Fitted fold violates its training cutoff')
            out = predict(fitted,test)
            if not isinstance(out,pd.DataFrame) or not {'origin','feature_asof'}.issubset(out):
                raise ValueError('Timestamped prediction frame required')
            origins = _times(out['origin'])
            if not set(origins).issubset(set(a[test])) or (_times(out['feature_asof'])>origins).any():
                raise ValueError('Prediction features contain future/foreign origins')
            records.append(out.assign(trained_through=pd.Timestamp(fitted.trained_through)))
        return pd.concat(records,ignore_index=True) if records else pd.DataFrame()


class PurgedChallengerEvaluation:
    """Fold-local purged CV diagnostics, kept separate from prospective evidence.

    Ordinary purged K-fold can train on observations chronologically after a
    validation origin. Its scores are research diagnostics, never falsely stamped
    as prospective forecasts. Production promotion still requires the existing
    walk-forward/prospective gate.
    """
    def __init__(self,folds:int=5,embargo:str='30D') -> None:
        self.splitter=PurgedKFold(folds,embargo)

    def run(self,starts:object,ends:object,known_at:object,*,cutoff:str,
            fit:Callable[[np.ndarray,pd.Timestamp],Any],predict:Callable[[Any,np.ndarray],pd.DataFrame]) -> dict[str,Any]:
        """Refit all transformations/models per fold and score paired binary heads.

        predict must return target/champion_probability/challenger_probability.
        fit returns an object with training_indices, recorded by the fold adapter.
        No warmed checkpoint trained on held-out origins is eligible.
        """
        a,b,k=_times(starts),_times(ends),_times(known_at)
        if not len(a)==len(b)==len(k) :raise ValueError('Inconsistent CV windows')
        if (k<b).any() or (k>utc(cutoff)).any():raise ValueError('Unmatured CV labels')
        folds=[];parts=[]
        for train,test in self.splitter.split(a,b):
            fitted=fit(train,utc(cutoff))
            if set(map(int,getattr(fitted,'training_indices',[])))!=set(map(int,train)):
                raise ValueError('Fold-local fit requires exact training-index attestation')
            result=predict(fitted,test)
            required=['target','champion_probability','challenger_probability']
            if not set(required)<=set(result) or result.empty:raise ValueError('Missing paired CV predictions')
            numbers=result[required].to_numpy(float)
            if not np.isfinite(numbers).all() or not np.isin(numbers[:,0],[0,1]).all() or ((numbers[:,1:]<0)|(numbers[:,1:]>1)).any():raise ValueError('Invalid CV probabilities')
            folds.append({'training_rows':len(train),'test_rows':len(test),'prediction_rows':len(result)})
            parts.append(numbers)
        if len(parts)!=self.splitter.folds:raise ValueError('Insufficient eligible purged folds')
        values=np.concatenate(parts);champion=float(np.mean((values[:,1]-values[:,0])**2));challenger=float(np.mean((values[:,2]-values[:,0])**2))
        return {'scope':'Purged CV research diagnostic, not prospective deployment evidence','fold_local_fit':True,
                'embargo_enforced':True,'folds':folds,'champion_brier':champion,'challenger_brier':challenger,
                'relative_brier_gain':(champion-challenger)/champion if champion>0 else None}


class CombinatorialPurgedCV:
    """López de Prado Combinatorial Purged Cross-Validation (CPCV) for N groups, k test groups.

    Generates C(N, k) purged & embargoed splits producing φ = k/N * C(N, k) complete
    out-of-sample backtest paths without chronological leakage across overlapping labels.
    """
    def __init__(self, n_groups: int = 6, k_test: int = 2, embargo: str = '30D') -> None:
        if n_groups < 3 or not (1 <= k_test < n_groups):
            raise ValueError('Require n_groups >= 3 and 1 <= k_test < n_groups')
        self.n_groups = int(n_groups)
        self.k_test = int(k_test)
        self.embargo = pd.Timedelta(embargo)
        if self.embargo < pd.Timedelta(0):
            raise ValueError('Negative embargo')

    def split(self, starts: object, ends: object) -> Iterator[tuple[np.ndarray, np.ndarray, tuple[int, ...]]]:
        from itertools import combinations

        a, b = _times(starts), _times(ends)
        if len(a) != len(b) or len(a) < self.n_groups or not a.is_monotonic_increasing or (b < a).any():
            raise ValueError('Invalid ordered target intervals')
        groups = [np.asarray(g, dtype=int) for g in np.array_split(np.arange(len(a)), self.n_groups)]
        for test_ids in combinations(range(self.n_groups), self.k_test):
            test = np.concatenate([groups[i] for i in test_ids])
            keep = np.ones(len(a), dtype=bool)
            for gid in test_ids:
                g_idx = groups[gid]
                t_min, t_max = a[g_idx].min(), b[g_idx].max()
                overlap = (b >= t_min - self.embargo) & (a <= t_max + self.embargo)
                keep &= ~overlap
            train = np.flatnonzero(keep)
            if len(train):
                yield train, test, test_ids


def deflated_sharpe_ratio(
    returns: object,
    n_trials: int = 1,
    annual_periods: int = 252,
    benchmark_sharpe: float = 0.0,
) -> dict[str, Any]:
    """Bailey & López de Prado (2014) Deflated Sharpe Ratio (DSR).

    Adjusts observed Sharpe for multiple-testing selection bias (`n_trials` configurations tried),
    sample length, skewness, and excess kurtosis. Returns DSR probability in [0, 1].
    """
    import math
    from scipy.stats import norm

    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    t = len(r)
    if t < 10 or n_trials < 1:
        return {'valid': False, 'reason': 'insufficient_observations_or_trials', 'dsr': 0.0}
    sd = float(r.std(ddof=1))
    if sd <= 1e-12:
        return {'valid': False, 'reason': 'zero_volatility', 'dsr': 0.0}

    sr_per_period = float(r.mean() / sd)
    sr_annual = sr_per_period * math.sqrt(annual_periods)
    z = (r - r.mean()) / sd
    skew = float(np.mean(z ** 3))
    kurt = float(np.mean(z ** 4))

    # Expected maximum Sharpe across n_trials independent null trials (Euler-Mascheroni approx)
    euler_gamma = 0.5772156649015329
    if n_trials <= 1:
        sr_star = benchmark_sharpe / math.sqrt(annual_periods)
    else:
        sr_0 = (1.0 - euler_gamma) * norm.ppf(1.0 - 1.0 / n_trials) + euler_gamma * norm.ppf(1.0 - 1.0 / (n_trials * math.e))
        # Scale null expected max by 1/sqrt(T-1)
        sr_star = max(benchmark_sharpe / math.sqrt(annual_periods), float(sr_0) / math.sqrt(max(t - 1, 1)))

    denom_inner = 1.0 - skew * sr_per_period + ((kurt - 1.0) / 4.0) * (sr_per_period ** 2)
    denom = math.sqrt(max(denom_inner, 1e-9))
    z_stat = ((sr_per_period - sr_star) * math.sqrt(max(t - 1, 1))) / denom
    dsr_prob = float(norm.cdf(z_stat))
    return {
        'valid': True,
        'observations': t,
        'n_trials': int(n_trials),
        'sharpe_annual': round(sr_annual, 4),
        'skew': round(skew, 4),
        'kurtosis': round(kurt, 4),
        'sr_threshold_annual': round(sr_star * math.sqrt(annual_periods), 4),
        'z_stat': round(z_stat, 4),
        'dsr': round(dsr_prob, 4),
    }


def probability_of_backtest_overfitting(
    perf_matrix: object,
    n_subsets: int = 8,
) -> dict[str, Any]:
    """Bailey, Borwein, López de Prado & Zhu (2015) CSCV Probability of Backtest Overfitting (PBO).

    `perf_matrix`: 2D array [T, M] of period returns across M candidate strategy/model trials.
    Partitions T into `n_subsets` (even) chronological blocks and evaluates all C(S, S/2)
    in-sample/out-of-sample combinations: PBO is the fraction of splits where the IS-best
    model ranks below the OOS median.
    """
    from itertools import combinations

    m = np.asarray(perf_matrix, dtype=float)
    if m.ndim != 2 or m.shape[1] < 2 or m.shape[0] < n_subsets * 2 or n_subsets % 2 != 0:
        raise ValueError('perf_matrix must be [T, M>=2] with even n_subsets and T >= 2*n_subsets')
    blocks = np.array_split(m, n_subsets, axis=0)
    half = n_subsets // 2
    all_idx = set(range(n_subsets))
    logits: list[float] = []
    oos_below_median = 0
    total_splits = 0

    for is_ids in combinations(range(n_subsets), half):
        oos_ids = sorted(all_idx - set(is_ids))
        is_mat = np.concatenate([blocks[i] for i in is_ids], axis=0)
        oos_mat = np.concatenate([blocks[i] for i in oos_ids], axis=0)

        def _col_sharpe(mat: np.ndarray) -> np.ndarray:
            sd = mat.std(axis=0, ddof=1)
            return np.where(sd > 1e-12, mat.mean(axis=0) / np.where(sd > 1e-12, sd, 1.0), -1e9)

        is_scores = _col_sharpe(is_mat)
        oos_scores = _col_sharpe(oos_mat)
        best_j = int(np.argmax(is_scores))
        # Relative OOS rank omega in (0, 1)
        rank = float(np.sum(oos_scores <= oos_scores[best_j])) / float(m.shape[1] + 1)
        rank = float(np.clip(rank, 1e-6, 1.0 - 1e-6))
        logit = float(np.log(rank / (1.0 - rank)))
        logits.append(logit)
        if logit <= 0.0:
            oos_below_median += 1
        total_splits += 1

    pbo = oos_below_median / max(total_splits, 1)
    return {
        'pbo': round(pbo, 4),
        'splits_evaluated': total_splits,
        'median_logit': round(float(np.median(logits)), 4),
        'trials': int(m.shape[1]),
        'overfit_risk': 'HIGH' if pbo >= 0.50 else ('MODERATE' if pbo >= 0.25 else 'LOW'),
    }
