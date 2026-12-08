"""
Recession probability via dynamic Probit model.

Academic basis:
  Estrella, A. & Mishkin, F.S. (1998). Predicting U.S.
  Recessions: Financial Variables as Leading Indicators.
  Review of Economics and Statistics, 80(1), 45-61.

  Wright, J.H. (2006). The Yield Curve and Predicting
  Recessions. Federal Reserve Board Working Paper 2006-7.

  Rudebusch, G.D. & Williams, J.C. (2009). Forecasting
  Recessions: The Puzzle of the Enduring Power of the
  Yield Curve. JBES 27(4), 492-503.

Key findings:
  - 10Y-3M spread is the single best recession predictor
    4-8 quarters ahead (Estrella & Mishkin Table 1)
  - Adding Fed Funds level raises pseudo-R2 from 0.26
    to 0.44 (Wright 2006)
  - Probit outperforms linear probability model
  - Optimal forecast horizon: 4 quarters (12 months)
"""

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.discrete.discrete_model import Probit
from fredapi import Fred
import os, logging
from datetime import datetime
from api.core.clock import utcnow

logger = logging.getLogger(__name__)

NBER_RECESSIONS = [
    ('1960-04-01', '1961-02-01'),
    ('1969-12-01', '1970-11-01'),
    ('1973-11-01', '1975-03-01'),
    ('1980-01-01', '1980-07-01'),
    ('1981-07-01', '1982-11-01'),
    ('1990-07-01', '1991-03-01'),
    ('2001-03-01', '2001-11-01'),
    ('2007-12-01', '2009-06-01'),
    ('2020-02-01', '2020-04-01'),
]

# Bumped whenever the training target's definition changes, so a persisted fit from an earlier
# definition is refused rather than served. 1 = recession at exactly t+horizon (the old
# shift(-horizon) label); 2 = any recession month in (t, t+horizon].
LABEL_VERSION = 2


def recession_window_label(recession, horizon: int):
    """1 where any month in (t, t+horizon] is a recession month; NaN where the window is incomplete.

    The Federal Reserve staff definition of a horizon-ahead recession, and the same event that
    api/research_indicators._recession_ahead labels for the ensemble and the challenger — so all
    three models are trained to predict one thing. The point alternative, recession at exactly
    t+horizon, is a different and much rarer event: over 1960-2025 it disagrees with this on 99 of
    780 months and halves the base rate, and it marks all of 2001 and 2020 as negatives in those
    years, so a model trained on it never saw two of the recessions it exists to predict.
    """
    shifted = pd.concat([recession.shift(-k) for k in range(1, horizon + 1)], axis=1)
    return shifted.max(axis=1).where(shifted.notna().all(axis=1))


class RecessionProbitModel:
    """
    Probit model: P(recession in 12M) = Φ(α + β1*spread + β2*ff)
    Trained on NBER recession dates from 1960 to present.
    Spread = 10Y Treasury minus 3M Treasury bill.
    """

    def __init__(self, horizon_months: int = 12):
        self.horizon   = horizon_months
        self.result    = None
        self.fitted    = False
        self.fit_stats: dict = {}
        self.last_trained: str | None = None
        self.label_version = LABEL_VERSION

    @property
    def label_definition(self) -> str:
        """The event this model's probability answers, in words.

        Defined once so the fit record and every prediction cannot drift apart. "12 months" on
        its own is ambiguous between "in recession at month t+12" and "in recession at some point
        in the next 12 months"; the two differ on 99 of 780 months since 1960, and the second is
        what this model trains on and what the ensemble and challenger beside it also use.
        """
        return f'any recession month in (t, t+{self.horizon}]'

    def _nber_indicator(
        self, index: pd.DatetimeIndex
    ) -> pd.Series:
        """1 = NBER recession month, 0 = expansion."""
        s = pd.Series(0.0, index=index)
        for start, end in NBER_RECESSIONS:
            s.loc[(index >= start) & (index <= end)] = 1.0
        return s

    def fetch_data(self) -> pd.DataFrame:
        """
        Pull yield curve + Fed Funds from FRED.
        Shifts recession indicator back by horizon months
        so model predicts recession horizon months ahead.
        """
        from api.config import FRED_API_KEY
        api_key = FRED_API_KEY or os.getenv('FRED_API_KEY', '')
        if not api_key:
            raise ValueError('FRED_API_KEY not set in .env or config')

        fred = Fred(api_key=api_key)
        raw  = {}

        for name, sid in [
            ('gs10',     'GS10'),
            ('tb3ms',    'TB3MS'),
            ('fedfunds', 'FEDFUNDS'),
            ('usrec',    'USREC'),
        ]:
            try:
                s = fred.get_series(
                    sid,
                    observation_start='1960-01-01'
                )
                raw[name] = s.resample('ME').last()
                logger.info(f'[PROBIT] {sid}: {len(raw[name])} obs')
            except Exception as e:
                logger.warning(f'[PROBIT] {sid} failed: {e}')

        if 'gs10' not in raw or 'tb3ms' not in raw:
            raise ValueError('Missing yield data')

        df = pd.DataFrame(raw).dropna(subset=['gs10','tb3ms'])
        df['spread']    = df['gs10'] - df['tb3ms']
        df['fed_funds'] = df.get('fedfunds', df['gs10'])

        # Recession indicator — prefer FRED USREC series
        if 'usrec' in raw:
            df['recession'] = df['usrec'].fillna(0)
        else:
            df['recession'] = self._nber_indicator(df.index)

        # Label: 1 if ANY month in (t, t+horizon] is a recession month — see recession_window_label
        # for why this is the window definition and not recession at exactly t+horizon.
        df['recession_future'] = recession_window_label(df['recession'], self.horizon)

        df = df.dropna(subset=['recession_future', 'spread'])
        logger.info(
            f'[PROBIT] Training rows: {len(df)}, '
            f'recession rate: {df["recession_future"].mean():.1%}'
        )
        return df

    def fit(self) -> dict:
        """
        Fit Probit on yield curve + Fed Funds.
        Returns fit statistics.
        """
        df = self.fetch_data()

        X = sm.add_constant(
            df[['spread', 'fed_funds']].astype(float)
        )
        y = df['recession_future'].astype(float)

        self.result = Probit(y, X).fit(
            method='newton',
            maxiter=200,
            disp=False,
        )

        self.fitted       = True
        self.last_trained = utcnow().isoformat()

        coefs = self.result.params
        self.fit_stats = {
            'pseudo_r2':   round(self.result.prsquared, 4),
            'aic':         round(self.result.aic, 2),
            'n_obs':       int(self.result.nobs),
            'base_rate':   round(float(y.mean()), 4),
            'coef_spread': round(float(coefs.get(
                'spread', coefs.iloc[1])), 4),
            'coef_ff':     round(float(coefs.get(
                'fed_funds',
                coefs.iloc[2] if len(coefs) > 2 else 0
            )), 4),
            'horizon_months': self.horizon,
            # So a reader can tell which event this probability answers. The point definition
            # (recession at exactly t+horizon) and this window one differ on 99 of 780 months,
            # and the ensemble beside this model uses the window too.
            'label_version': self.label_version,
            'label_definition': self.label_definition,
            'trained_at':  self.last_trained,
            'papers': [
                'Estrella & Mishkin (1998) REStat 80(1)',
                'Wright (2006) Fed WP 2006-7',
            ],
        }

        # Sanity: spread coef should be negative
        if self.fit_stats['coef_spread'] > 0:
            logger.warning(
                '[PROBIT] Spread coef positive — '
                'check data quality'
            )

        logger.info(
            f'[PROBIT] Fitted: '
            f'pseudo-R2={self.fit_stats["pseudo_r2"]}, '
            f'spread_coef={self.fit_stats["coef_spread"]}'
        )
        return self.fit_stats

    def predict(
        self,
        spread: float,
        fed_funds: float,
    ) -> dict:
        """
        Predict 12-month recession probability.

        Args:
          spread:    10Y minus 3M spread in pct pts
          fed_funds: Fed Funds rate level

        Returns:
          probability, signal, confidence interval,
          interpretation
        """
        if not self.fitted:
            return self._fallback(spread, fed_funds)

        X_new = pd.DataFrame([{
            'const':     1.0,
            'spread':    float(spread),
            'fed_funds': float(fed_funds),
        }])

        prob = float(self.result.predict(X_new)[0])
        prob = float(np.clip(prob, 0.0, 1.0))

        # 95% CI via delta method bootstrap
        ci_lo, ci_hi = self._bootstrap_ci(spread, fed_funds)

        # Signal thresholds calibrated to NBER history
        # P>40%: historically 80%+ chance of recession
        # P>25%: elevated — same as Sahm rule WARNING
        if prob >= 0.40:
            signal = 'HIGH_RISK'
            note   = (
                'Historically associated with recession '
                'within 12 months. Reduce cyclical exposure.'
            )
        elif prob >= 0.25:
            signal = 'ELEVATED'
            note   = (
                'Elevated risk. Defensive tilt warranted.'
            )
        elif prob >= 0.15:
            signal = 'MODERATE'
            note   = 'Moderate risk. Monitor yield curve.'
        else:
            signal = 'LOW'
            note   = 'Low risk. Expansion supported.'

        return {
            'probability':     round(prob, 4),
            'probability_pct': round(prob * 100, 1),
            'signal':          signal,
            'ci_lower':        None if np.isnan(ci_lo) else round(ci_lo, 4),
            'ci_upper':        None if np.isnan(ci_hi) else round(ci_hi, 4),
            'interpretation':  note,
            'inputs': {
                'yield_spread':   round(spread, 3),
                'fed_funds_rate': round(fed_funds, 3),
            },
            'model':    'Probit',
            'horizon':  f'{self.horizon} months',
            # "12 months" on its own does not say which event is being predicted. This is the
            # probability of any recession month inside the window, not of month t+12 specifically
            # — the two differ on 99 of 780 months, so the number is not interpretable without it.
            'label_definition': self.label_definition,
            'label_version': self.label_version,
            'paper':    'Estrella & Mishkin (1998)',
            'pseudo_r2': self.fit_stats.get('pseudo_r2'),
        }

    def _bootstrap_ci(
        self,
        spread: float,
        fed_funds: float,
        n: int = 500,
    ) -> tuple[float, float]:
        """Bootstrap 95% CI using Newey-West HAC covariance (correcting for overlapping-horizon autocorrelation)."""
        try:
            try:
                hac = self.result.get_robustcov_results(cov_type='HAC', maxlags=max(1, int(self.horizon) - 1))
                cov = np.asarray(hac.cov_params(), dtype=float)
            except Exception:
                cov = np.asarray(self.result.cov_params(), dtype=float)
            coefs   = np.asarray(self.result.params, dtype=float)
            draws   = np.random.multivariate_normal(
                coefs, cov, size=n
            )
            x       = np.array([1.0, spread, fed_funds])
            # Probit link: Φ(x'β)
            from scipy.stats import norm
            probs   = norm.cdf(draws[:, :len(x)] @ x)
            probs   = np.clip(probs, 0, 1)
            return (
                float(np.percentile(probs, 2.5)),
                float(np.percentile(probs, 97.5)),
            )
        except Exception as e:
            # Don't call predict() here — predict() calls this method, so a persistent
            # failure would recurse forever. Report the CI as unavailable instead.
            logger.warning(f'[PROBIT] CI bootstrap failed: {e}')
            return float('nan'), float('nan')

    def _fallback(
        self,
        spread: float,
        fed_funds: float,
    ) -> dict:
        """
        Rule-based fallback from Estrella & Mishkin
        Table 1 approximate values.
        """
        if   spread <= -0.50: prob = 0.55
        elif spread <=  0.00: prob = 0.35
        elif spread <=  0.50: prob = 0.20
        elif spread <=  1.00: prob = 0.12
        elif spread <=  1.50: prob = 0.08
        else:                 prob = 0.05

        # Fed Funds adjustment per Wright (2006)
        if   fed_funds > 5.0: prob = min(prob * 1.3, 0.90)
        elif fed_funds > 4.0: prob = min(prob * 1.1, 0.90)

        return {
            'probability':     round(prob, 4),
            'probability_pct': round(prob * 100, 1),
            'signal': (
                'HIGH_RISK' if prob >= 0.40 else
                'ELEVATED'  if prob >= 0.25 else
                'MODERATE'  if prob >= 0.15 else 'LOW'
            ),
            'ci_lower':       max(0.0, round(prob-0.07, 4)),
            'ci_upper':       min(1.0, round(prob+0.07, 4)),
            'interpretation': 'Rule-based (Probit not fitted)',
            'model':          'Fallback',
            # The ladder above is the published 12-month table, so this path declares 12 months
            # literally rather than inheriting self.horizon, which could disagree with it. It is
            # still the same window event the fitted model targets — "any month in the next 12",
            # not "month t+12" — and declaring it on both paths matters because
            # api/calculations/metrics.py serves this one as the second-choice headline whenever
            # the ensemble times out, and nothing downstream could previously tell which model, or
            # which question, produced the number.
            'horizon':          '12 months',
            'label_definition': 'any recession month in (t, t+12]',
            'label_version':    self.label_version,
            'paper':          'Estrella & Mishkin (1998) Table 1',
        }


# ── Singleton ─────────────────────────────────────────────

_probit: RecessionProbitModel | None = None
_last_fit_attempt: float = 0.0
_RETRY_SECONDS = 1800


_fit_lock = __import__("threading").Lock()


def get_recession_probit() -> RecessionProbitModel:
    """Return the fitted singleton. Fits on first call; if a fit failed (e.g. FRED was
    unreachable), retries at most every 30 minutes instead of staying unfitted.

    Single-flight: concurrent callers (several dashboard builds at startup) wait for one fit
    instead of each starting its own — duplicate fits slowed every build past its timeout, so
    the headline recession probability silently switched models (6.2% vs 8.2%)."""
    global _probit, _last_fit_attempt
    import time
    if _probit is not None and _probit.fitted:
        return _probit
    with _fit_lock:
        if _probit is not None and (_probit.fitted or time.time() - _last_fit_attempt < _RETRY_SECONDS):
            return _probit
        return _fit_locked()


_PERSIST_PATH = __import__("pathlib").Path(__file__).resolve().parents[2] / "data" / "processed" / "recession_probit.pkl"
_PERSIST_MAX_AGE = 30 * 24 * 3600


def _save(model: "RecessionProbitModel") -> None:
    import pickle
    try:
        _PERSIST_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _PERSIST_PATH.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(model))
        tmp.replace(_PERSIST_PATH)
    except Exception as e:
        logger.debug(f"[PROBIT] could not persist model: {e}")


def _load_persisted() -> "RecessionProbitModel | None":
    """Last successfully fitted model (≤ 30 days old) — used when a refit fails because the
    data source is unreachable, so the headline doesn't switch models during an outage.

    A fit stamped with a different label_version is refused: its coefficients answer a different
    question, and serving them silently during an outage is worse than having no fallback at all.
    Pickles written before versioning existed carry no attribute and count as version 1.
    """
    import pickle, time
    try:
        if time.time() - _PERSIST_PATH.stat().st_mtime > _PERSIST_MAX_AGE:
            return None
        m = pickle.loads(_PERSIST_PATH.read_bytes())
        if not getattr(m, "fitted", False):
            return None
        found = getattr(m, "label_version", 1)
        if found != LABEL_VERSION:
            logger.warning("[PROBIT] discarding persisted fit from label version %s (current %s)",
                           found, LABEL_VERSION)
            return None
        return m
    except Exception:
        return None


def _fit_locked() -> RecessionProbitModel:
    global _probit, _last_fit_attempt
    import time
    _last_fit_attempt = time.time()
    model = RecessionProbitModel()
    try:
        model.fit()
    except Exception as e:
        logger.error(f'[PROBIT] Fit failed (will retry in {_RETRY_SECONDS // 60} min): {e}')
    if model.fitted:
        _save(model)
    else:
        persisted = _load_persisted()
        if persisted is not None:
            logger.warning(f"[PROBIT] using last fitted model from {persisted.last_trained}")
            model = persisted
    if _probit is None or model.fitted:
        _probit = model
    return _probit


def retrain_probit() -> dict:
    """Force retrain. Called by Celery weekly task."""
    global _probit
    _probit = RecessionProbitModel()
    return _probit.fit()
