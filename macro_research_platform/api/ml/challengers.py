"""
Small-N Institutional Tabular Macro Challengers (Stage 3B).

Designed for low-N, non-stationary macroeconomic panels (N ~ 250-700 monthly steps):
  1. `QuantileLightGBM`: multi-quantile LightGBM regressor (`q10, q25, q50, q75, q90`) with
     isotonic post-sort non-crossing enforcement and optional EnbPI/ACI wrapping.
  2. `ElasticNetMacroClassifier`: L1+L2 sparse regularized logistic challenger with BetaCalibration
     for high-dimensional macro panels (strong baseline against overparameterized MLPs).
  3. `OptionalCatBoostChallenger`: ordered-boosting symmetric-tree challenger when `catboost` is
     installed; gracefully reports `available: False` without crashing when absent.
  4. `OptionalTabPFNChallenger`: in-context tabular foundation model (`tabpfn`) for zero-overfit
     small-N macro forecasting when installed; gracefully reports `available: False` when absent.

Note: Never imports `torch` at module top level so LightGBM and PyTorch stay OpenMP-isolated.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np


def available_challengers() -> Dict[str, Dict[str, Any]]:
    """Report which small-N tabular challengers are installed and ready in this environment."""
    out: Dict[str, Dict[str, Any]] = {
        "quantile_lightgbm": {"available": False, "kind": "distributional_gbdt"},
        "elasticnet_beta": {"available": True, "kind": "sparse_linear_calibrated"},
        "catboost": {"available": False, "kind": "ordered_boosting_gbdt"},
        "tabpfn": {"available": False, "kind": "tabular_foundation_model"},
    }
    try:
        import lightgbm  # noqa: F401
        out["quantile_lightgbm"]["available"] = True
    except Exception:
        pass
    try:
        import catboost  # noqa: F401
        out["catboost"]["available"] = True
    except Exception:
        pass
    try:
        import tabpfn  # noqa: F401
        out["tabpfn"]["available"] = True
    except Exception:
        pass
    return out


class QuantileLightGBM:
    """Multi-quantile LightGBM regressor with strictly non-crossing quantile predictions."""

    def __init__(
        self,
        quantiles: Sequence[float] = (0.10, 0.25, 0.50, 0.75, 0.90),
        *,
        n_estimators: int = 120,
        num_leaves: int = 7,
        learning_rate: float = 0.04,
        min_child_samples: int = 15,
        reg_lambda: float = 2.0,
        random_state: int = 42,
    ) -> None:
        qs = tuple(float(q) for q in quantiles)
        if len(qs) < 2 or list(qs) != sorted(qs) or any(not (0.0 < q < 1.0) for q in qs):
            raise ValueError("quantiles must be strictly sorted in (0, 1)")
        self.quantiles = qs
        self.params = dict(
            n_estimators=int(n_estimators),
            num_leaves=int(num_leaves),
            learning_rate=float(learning_rate),
            min_child_samples=int(min_child_samples),
            reg_lambda=float(reg_lambda),
            subsample=0.8,
            colsample_bytree=0.6,
            random_state=int(random_state),
            verbose=-1,
            n_jobs=1,
        )
        self.models: Dict[float, Any] = {}

    def fit(self, X: np.ndarray, y: np.ndarray, sample_weight: Optional[np.ndarray] = None) -> "QuantileLightGBM":
        import lightgbm as lgb

        x_arr = np.asarray(X, dtype=float)
        y_arr = np.asarray(y, dtype=float)
        self.models = {}
        for q in self.quantiles:
            mdl = lgb.LGBMRegressor(objective="quantile", alpha=q, **self.params)
            mdl.fit(x_arr, y_arr, sample_weight=sample_weight)
            self.models[q] = mdl
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        """Returns [N, Q] array sorted across quantiles to guarantee non-crossing."""
        if not self.models:
            raise ValueError("QuantileLightGBM is not fitted")
        x_arr = np.asarray(X, dtype=float)
        cols = [self.models[q].predict(x_arr) for q in self.quantiles]
        raw = np.stack(cols, axis=-1)
        return np.sort(raw, axis=-1)


class ElasticNetMacroClassifier:
    """L1/L2 ElasticNet logistic regression with optional Beta Calibration for small-N macro tasks."""

    def __init__(self, *, C: float = 0.5, l1_ratio: float = 0.35, calibrate_beta: bool = True) -> None:
        self.C = float(C)
        self.l1_ratio = float(l1_ratio)
        self.calibrate_beta = bool(calibrate_beta)
        self.scaler: Any = None
        self.clf: Any = None
        self.calibrator: Any = None

    def fit(self, X: np.ndarray, y: np.ndarray, X_cal: Optional[np.ndarray] = None, y_cal: Optional[np.ndarray] = None) -> "ElasticNetMacroClassifier":
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler
        from api.ml.institutional.uncertainty import BetaCalibrator

        self.scaler = StandardScaler()
        xs = self.scaler.fit_transform(np.asarray(X, dtype=float))
        self.clf = LogisticRegression(
            solver="saga", C=self.C, l1_ratio=self.l1_ratio, max_iter=1000, random_state=42
        )
        self.clf.fit(xs, np.asarray(y, dtype=int))
        self.calibrator = None
        if self.calibrate_beta and X_cal is not None and y_cal is not None and len(y_cal) >= 12:
            raw_p = self.clf.predict_proba(self.scaler.transform(np.asarray(X_cal, dtype=float)))[:, 1]
            self.calibrator = BetaCalibrator().fit(raw_p, np.asarray(y_cal, dtype=float))
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        if self.clf is None or self.scaler is None:
            raise ValueError("ElasticNetMacroClassifier is not fitted")
        raw_p = self.clf.predict_proba(self.scaler.transform(np.asarray(X, dtype=float)))[:, 1]
        p = self.calibrator.predict(raw_p) if (self.calibrator is not None and self.calibrator.fitted) else raw_p
        return np.stack([1.0 - p, p], axis=-1)


class OptionalCatBoostChallenger:
    """Ordered-boosting symmetric-tree CatBoost classifier plug-in (graceful skip if unavailable)."""

    def __init__(self, *, iterations: int = 250, depth: int = 4, learning_rate: float = 0.04, l2_leaf_reg: float = 5.0) -> None:
        self.cfg = dict(iterations=iterations, depth=depth, learning_rate=learning_rate, l2_leaf_reg=l2_leaf_reg, verbose=0, random_seed=42)
        self.model: Any = None

    @staticmethod
    def is_available() -> bool:
        try:
            import catboost  # noqa: F401
            return True
        except Exception:
            return False

    def fit(self, X: np.ndarray, y: np.ndarray) -> "OptionalCatBoostChallenger":
        if not self.is_available():
            raise RuntimeError("catboost is not installed in this Python environment")
        from catboost import CatBoostClassifier

        self.model = CatBoostClassifier(**self.cfg)
        self.model.fit(np.asarray(X, dtype=float), np.asarray(y, dtype=int))
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        if self.model is None:
            raise ValueError("OptionalCatBoostChallenger is not fitted")
        return np.asarray(self.model.predict_proba(np.asarray(X, dtype=float)), dtype=float)


class OptionalTabPFNChallenger:
    """In-context TabPFN v2 tabular foundation model plug-in for small-N macro forecasting."""

    def __init__(self, device: str = "cpu") -> None:
        self.device = device
        self.model: Any = None

    @staticmethod
    def is_available() -> bool:
        try:
            import tabpfn  # noqa: F401
            return True
        except Exception:
            return False

    def fit(self, X: np.ndarray, y: np.ndarray) -> "OptionalTabPFNChallenger":
        if not self.is_available():
            raise RuntimeError("tabpfn is not installed in this Python environment")
        from tabpfn import TabPFNClassifier

        self.model = TabPFNClassifier(device=self.device)
        self.model.fit(np.asarray(X, dtype=float), np.asarray(y, dtype=int))
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        if self.model is None:
            raise ValueError("OptionalTabPFNChallenger is not fitted")
        return np.asarray(self.model.predict_proba(np.asarray(X, dtype=float)), dtype=float)
