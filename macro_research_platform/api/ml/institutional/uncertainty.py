"""Split conformal sets/intervals bound to one frozen model and calibration cohort."""
from __future__ import annotations
import math
import numpy as np


class SplitConformal:
    """Binary targets produce label sets, not confidence intervals for p(Y=1).

    Regression targets produce residual prediction intervals. Finite-sample
    marginal coverage requires exchangeable calibration/test scores; arbitrary
    macro time series/regime shifts do not inherit that guarantee. Monitor actual
    delayed-label coverage and abstain when calibration is stale/insufficient.
    """
    def __init__(self, task_types: tuple[str,...], alpha: float = .05, minimum: int = 64,
                 simultaneous: bool = False) -> None:
        if not 0<alpha<1 or minimum<1 or any(t not in ('binary','regression') for t in task_types):
            raise ValueError('Invalid conformal configuration')
        self.types,self.alpha,self.minimum,self.simultaneous = task_types,alpha,minimum,simultaneous
        self.q: np.ndarray | None = None
        self.model_digest: str | None = None

    def fit(self, prediction: np.ndarray, target: np.ndarray, matured: np.ndarray, *, model_digest: str) -> 'SplitConformal':
        p,y,mask = np.asarray(prediction),np.asarray(target),np.asarray(matured,dtype=bool)
        if p.ndim!=3 or p.shape!=y.shape or mask.shape!=p.shape or p.shape[-1]!=len(self.types):
            raise ValueError('Expected [N,H,K] calibration arrays')
        self.q = np.full(p.shape[1:],np.inf)
        self.counts = np.zeros(p.shape[1:],dtype=int)
        alpha = self.alpha/np.prod(p.shape[1:]) if self.simultaneous else self.alpha
        for h in range(p.shape[1]):
            for j,kind in enumerate(self.types):
                valid = mask[:,h,j]&np.isfinite(p[:,h,j])&np.isfinite(y[:,h,j])
                a,b = p[valid,h,j],y[valid,h,j]
                if kind=='binary':
                    if ((a<0)|(a>1)).any() or not np.isin(b,[0,1]).all():
                        raise ValueError('Calibrated binary probabilities and labels required')
                    scores = np.where(b==1,1-a,a)
                else:
                    scores = np.abs(a-b)
                n = len(scores); self.counts[h,j] = n
                rank = math.ceil((n+1)*(1-alpha))
                if n>=self.minimum and rank<=n:
                    self.q[h,j] = np.partition(scores,rank-1)[rank-1]
        self.model_digest = model_digest
        return self

    def predict(self, prediction: np.ndarray, *, model_digest: str) -> dict:
        if self.q is None or self.model_digest!=model_digest:
            raise ValueError('Calibration missing or belongs to different weights')
        p = np.asarray(prediction,dtype=float)
        if p.shape[-2:]!=self.q.shape or not np.isfinite(p).all():
            raise ValueError('Invalid conformal prediction shape/values')
        binary,intervals = {},{}
        for j,kind in enumerate(self.types):
            if kind=='binary':
                if ((p[...,j]<0)|(p[...,j]>1)).any(): raise ValueError('Invalid probabilities')
                binary[j] = np.stack([p[...,j]<=self.q[:,j],1-p[...,j]<=self.q[:,j]],-1)
            else:
                intervals[j] = np.stack([p[...,j]-self.q[:,j],p[...,j]+self.q[:,j]],-1)
        return {'label_sets':binary,'prediction_intervals':intervals,'calibration_counts':self.counts.copy(),
                'insufficient_calibration':~np.isfinite(self.q),'alpha':self.alpha,
                'guarantee':'Marginal under exchangeability; not unconditional time-series probability-interval coverage.'}


class AdaptiveConformalInference:
    """Gibbs & Candès Adaptive Conformal Inference (ACI) with optional volatility-normalized scores.

    Eliminates coverage lag under non-stationary macro regime shifts by updating the effective
    miscoverage level online:
        alpha_{t+1} = clip(alpha_t + gamma * (alpha_target - err_t), alpha_min, alpha_max)
    When `sigma_t` (local EWMA/GARCH vol proxy) is supplied, nonconformity scores are normalized
    as |y_t - y_hat_t| / sigma_t so intervals widen instantaneously during volatility spikes.
    """
    def __init__(
        self,
        alpha: float = 0.10,
        gamma: float = 0.03,
        window: int = 120,
        alpha_bounds: tuple[float, float] = (0.005, 0.50),
    ) -> None:
        if not (0.0 < alpha < 1.0) or not (0.0 < gamma <= 0.5) or window < 10:
            raise ValueError('Invalid ACI parameters')
        self.alpha_target = float(alpha)
        self.alpha_t = float(alpha)
        self.gamma = float(gamma)
        self.window = int(window)
        self.alpha_min, self.alpha_max = float(alpha_bounds[0]), float(alpha_bounds[1])
        self.scores: list[float] = []
        self.hits: list[int] = []

    def quantile(self) -> float:
        if not self.scores:
            return float('inf')
        arr = np.asarray(self.scores[-self.window:], dtype=float)
        n = len(arr)
        q_level = float(np.clip(1.0 - self.alpha_t, 0.0, 1.0))
        idx = min(n - 1, max(0, int(math.ceil((n + 1) * q_level)) - 1))
        return float(np.partition(arr, idx)[idx])

    def predict_interval(self, y_hat: float, sigma: float = 1.0) -> dict:
        scale = max(float(sigma), 1e-6)
        q = self.quantile()
        half = q * scale if math.isfinite(q) else float('inf')
        width = 2.0 * half if math.isfinite(half) else float('inf')
        # Position-sizing confidence multiplier in (0, 1]: shrinks as conformal uncertainty widens
        conf_mult = round(1.0 / (1.0 + q), 4) if math.isfinite(q) else 0.0
        return {
            'point': float(y_hat),
            'lower': float(y_hat - half) if math.isfinite(half) else float('-inf'),
            'upper': float(y_hat + half) if math.isfinite(half) else float('inf'),
            'half_width': float(half),
            'width': float(width),
            'alpha_t': round(self.alpha_t, 5),
            'sizing_multiplier': conf_mult,
            'empirical_coverage': round(float(np.mean(self.hits[-self.window:])), 4) if self.hits else None,
        }

    def update(self, y_true: float, y_hat: float, sigma: float = 1.0) -> dict:
        scale = max(float(sigma), 1e-6)
        pred = self.predict_interval(y_hat, sigma=scale)
        covered = int(pred['lower'] <= float(y_true) <= pred['upper']) if math.isfinite(pred['half_width']) else 1
        score = abs(float(y_true) - float(y_hat)) / scale
        if len(self.scores) >= 5:
            err = 1.0 - covered
            self.alpha_t = float(np.clip(self.alpha_t + self.gamma * (self.alpha_target - err), self.alpha_min, self.alpha_max))
            self.hits.append(covered)
        self.scores.append(score)
        if len(self.scores) > self.window * 2:
            self.scores = self.scores[-self.window:]
        if len(self.hits) > self.window * 2:
            self.hits = self.hits[-self.window:]
        return {
            'covered': bool(covered),
            'score': round(score, 6),
            'alpha_next': round(self.alpha_t, 5),
            'empirical_coverage': round(float(np.mean(self.hits[-self.window:])), 4) if self.hits else None,
        }


class EnbPI:
    """Ensemble-based Prediction Intervals (Xu & Xie) using leave-one-out bootstrap residuals.

    Generates sequential prediction intervals around bagged/bootstrap ensembles without splitting
    calibration data or retraining at inference time.
    """
    def __init__(self, alpha: float = 0.10, window: int = 120) -> None:
        if not (0.0 < alpha < 1.0) or window < 10:
            raise ValueError('Invalid EnbPI configuration')
        self.alpha = float(alpha)
        self.window = int(window)
        self.residuals: list[float] = []

    def fit_loo_residuals(self, y_true: np.ndarray, bootstrap_preds: np.ndarray, in_bag_mask: np.ndarray) -> 'EnbPI':
        """Compute leave-one-out ensemble residuals:
          bootstrap_preds: [B_boot, N] predictions of each bootstrap member on all N samples
          in_bag_mask:     [B_boot, N] boolean mask (True if sample i was in bootstrap b's training bag)
        """
        y = np.asarray(y_true, dtype=float)
        preds = np.asarray(bootstrap_preds, dtype=float)
        mask = np.asarray(in_bag_mask, dtype=bool)
        if preds.ndim != 2 or mask.shape != preds.shape or preds.shape[1] != len(y):
            raise ValueError('Expected bootstrap_preds and in_bag_mask of shape [B, N]')
        oob = ~mask
        res: list[float] = []
        for i in range(len(y)):
            if oob[:, i].any() and np.isfinite(y[i]):
                loo_hat = float(np.nanmean(preds[oob[:, i], i]))
                if np.isfinite(loo_hat):
                    res.append(abs(float(y[i]) - loo_hat))
        self.residuals = res[-self.window:]
        return self

    def predict(self, member_preds: np.ndarray) -> dict:
        if not self.residuals:
            raise ValueError('EnbPI has no fitted LOO residuals')
        p_hat = float(np.nanmean(np.asarray(member_preds, dtype=float)))
        arr = np.asarray(self.residuals[-self.window:], dtype=float)
        idx = min(len(arr) - 1, max(0, int(math.ceil((len(arr) + 1) * (1.0 - self.alpha))) - 1))
        q = float(np.partition(arr, idx)[idx])
        return {'point': p_hat, 'lower': p_hat - q, 'upper': p_hat + q, 'radius': q, 'alpha': self.alpha}

    def update(self, y_true: float, member_preds: np.ndarray) -> None:
        p_hat = float(np.nanmean(np.asarray(member_preds, dtype=float)))
        if np.isfinite(y_true) and np.isfinite(p_hat):
            self.residuals.append(abs(float(y_true) - p_hat))
            if len(self.residuals) > self.window:
                self.residuals = self.residuals[-self.window:]


class BetaCalibrator:
    """Kull et al. (2017) 3-parameter Beta Calibration: logit(p') = a*log(p) - b*log(1-p) + c with a, b >= 0.

    Strictly generalizes Platt scaling for asymmetric rare-event macro probability distributions
    (recessions, credit stress, drawdowns) while preserving monotonicity.
    """
    def __init__(self, l2: float = 1e-2) -> None:
        self.l2 = float(l2)
        self.params: tuple[float, float, float] = (1.0, 1.0, 0.0)
        self.fitted: bool = False

    def fit(self, probs: np.ndarray, targets: np.ndarray) -> 'BetaCalibrator':
        from scipy.optimize import minimize

        p = np.clip(np.asarray(probs, dtype=float), 1e-6, 1.0 - 1e-6)
        y = np.asarray(targets, dtype=float)
        valid = np.isfinite(p) & np.isfinite(y)
        p, y = p[valid], y[valid]
        if len(y) < 10 or len(np.unique(y)) < 2:
            self.params = (1.0, 1.0, 0.0)
            self.fitted = False
            return self
        x1 = np.log(p)
        x2 = -np.log(1.0 - p)

        def nll(theta: np.ndarray) -> float:
            a, b, c = theta
            z = np.clip(a * x1 + b * x2 + c, -30.0, 30.0)
            loss = np.mean(np.logaddexp(0.0, z) - y * z)
            reg = 0.5 * self.l2 * ((a - 1.0) ** 2 + (b - 1.0) ** 2 + c ** 2)
            return float(loss + reg)

        res = minimize(nll, np.array([1.0, 1.0, 0.0]), method='L-BFGS-B', bounds=[(0.0, 10.0), (0.0, 10.0), (-10.0, 10.0)])
        self.params = tuple(float(v) for v in res.x)
        self.fitted = True
        return self

    def predict(self, probs: np.ndarray) -> np.ndarray:
        p = np.clip(np.asarray(probs, dtype=float), 1e-6, 1.0 - 1e-6)
        a, b, c = self.params
        z = np.clip(a * np.log(p) - b * np.log(1.0 - p) + c, -30.0, 30.0)
        return 1.0 / (1.0 + np.exp(-z))
