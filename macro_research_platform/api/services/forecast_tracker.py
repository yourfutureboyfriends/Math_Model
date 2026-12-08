"""
Forecast Tracker — Persistent forecast history and realized outcome tracking.

Phase 1 of Model Validation. Tracks:
- Regime predictions (threshold and HMM methods)
- Recession probability forecasts
- Nowcast predictions (GDP growth)
- Expected returns by asset class
- Momentum signals
- Portfolio allocations

Usage:
    from api.services.forecast_tracker import forecast_tracker

    # Log a forecast
    forecast_tracker.log_regime(
        regime="Goldilocks",
        confidence=0.75,
        method="threshold",
        growth_score=0.5,
        inflation_score=0.3
    )

    # Log with realized outcome
    forecast_tracker.log_recession_forecast(
        forecast_date="2024-01-01",
        horizon="6M",
        probability=0.65,
        realized_recession=False  # Backfilled later
    )

    # Query accuracy
    metrics = forecast_tracker.get_model_accuracy("regime_threshold")
"""

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Mapping, Optional, Any
from dataclasses import dataclass, asdict

from database.db import (
    insert_forecast,
    update_forecast_realized,
    get_forecast_history,
    get_forecasts_without_realized,
    compute_forecast_accuracy,
)
from api.core.clock import utcnow

logger = logging.getLogger(__name__)


@dataclass
class ForecastMetrics:
    """Accuracy metrics for a model."""
    model_name: str
    total_forecasts: int
    evaluated: int
    horizon: Optional[str] = None
    mae: Optional[float] = None
    rmse: Optional[float] = None
    directional_accuracy: Optional[float] = None
    bias: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        """The fields as a plain, JSON-serialisable dict."""
        return asdict(self)


class ForecastTracker:
    """
    Service for logging and tracking forecasts across all models.

    Provides high-level methods for common forecast types and
    handles serialization of model parameters and features.
    """

    # Model name constants for consistency
    REGIME_THRESHOLD = "regime_threshold"
    REGIME_HMM = "regime_hmm"
    RECESSION_ENSEMBLE = "recession_ensemble"
    RECESSION_LOGISTIC = "recession_logistic"
    RECESSION_PROBIT = "recession_probit"
    RECESSION_SAHM = "recession_sahm"
    NOWCAST_GDP = "nowcast_gdp"
    EXPECTED_RETURNS = "expected_returns"
    MOMENTUM_SIGNAL = "momentum_signal"
    PORTFOLIO_ALLOCATION = "portfolio_allocation"

    HORIZON_CURRENT = "current"
    HORIZON_1M = "1M"
    HORIZON_3M = "3M"
    HORIZON_6M = "6M"
    HORIZON_12M = "12M"
    HORIZON_LONGTERM = "longterm"

    # Realized window a CMA forecast is scored over. The forecast is an annualized
    # long-run expectation, so it is compared against a full year of what actually
    # happened and never against a shorter slice of it.
    EXPECTED_RETURNS_WINDOW_DAYS = 365

    def __init__(self):
        self._logger = logging.getLogger(__name__)

    def log_forecast(
        self,
        model_name: str,
        forecast_date: str,
        horizon: Optional[str] = None,
        predicted_value: Optional[float] = None,
        predicted_class: Optional[str] = None,
        confidence_lower: Optional[float] = None,
        confidence_upper: Optional[float] = None,
        model_version: Optional[str] = None,
        model_params: Optional[Dict[str, Any]] = None,
        features_used: Optional[List[str]] = None
    ) -> int:
        """
        Log a generic forecast.

        Args:
            model_name: One of the class constants (e.g., REGIME_THRESHOLD)
            forecast_date: ISO format date string (YYYY-MM-DD)
            horizon: Forecast horizon (e.g., "1M", "6M", "12M", "current")
            predicted_value: Numeric prediction
            predicted_class: Categorical prediction
            confidence_lower: Lower bound of confidence interval
            confidence_upper: Upper bound of confidence interval
            model_version: Model version identifier
            model_params: Dictionary of hyperparameters used
            features_used: List of feature names

        Returns:
            Forecast ID for later updating with realized value
        """
        try:
            forecast_id = insert_forecast(
                model_name=model_name,
                forecast_date=forecast_date,
                horizon=horizon,
                predicted_value=predicted_value,
                predicted_class=predicted_class,
                confidence_lower=confidence_lower,
                confidence_upper=confidence_upper,
                model_version=model_version,
                model_params=model_params,
                features_used=features_used
            )
            self._logger.debug(
                f"[ForecastTracker] Logged {model_name} forecast "
                f"for {forecast_date} (id={forecast_id})"
            )
            return forecast_id
        except Exception as e:
            self._logger.error(f"[ForecastTracker] Failed to log forecast: {e}")
            raise

    def log_regime_forecast(
        self,
        regime: str,
        confidence: float,
        growth_score: float,
        inflation_score: float,
        method: str = "threshold",
        model_params: Optional[Dict] = None
    ) -> int:
        """
        Log a regime classification forecast.

        Args:
            regime: The predicted regime (Goldilocks, Reflation, etc.)
            confidence: Confidence score (0-1)
            growth_score: Growth component score
            inflation_score: Inflation component score
            method: "threshold" or "hmm"
            model_params: Additional model parameters (e.g., threshold value)

        Returns:
            Forecast ID
        """
        today = utcnow().strftime("%Y-%m-%d")
        model_name = self.REGIME_THRESHOLD if method == "threshold" else self.REGIME_HMM

        params = model_params or {}
        params.update({
            "growth_score": growth_score,
            "inflation_score": inflation_score,
        })

        return self.log_forecast(
            model_name=model_name,
            forecast_date=today,
            horizon=self.HORIZON_CURRENT,
            predicted_class=regime,
            predicted_value=confidence,
            model_params=params,
            features_used=["growth", "inflation"]
        )

    def log_recession_forecast(
        self,
        forecast_date: str,
        horizon: str,
        probability: float,
        components: Optional[Dict[str, float]] = None,
        model_params: Optional[Dict] = None
    ) -> int:
        """
        Log a recession probability forecast.

        Args:
            forecast_date: Date being forecasted
            horizon: "6M" or "12M"
            probability: Recession probability (0-1)
            components: Dict with keys like 'logistic', 'probit', 'sahm'
            model_params: Model weights and thresholds

        Returns:
            Forecast ID
        """
        features = ["yield_curve", "credit_spreads", "unemployment"]
        if components:
            features.extend(components.keys())

        params = model_params or {}
        if components:
            params["component_probabilities"] = components

        return self.log_forecast(
            model_name=self.RECESSION_ENSEMBLE,
            forecast_date=forecast_date,
            horizon=horizon,
            predicted_value=probability,
            confidence_lower=max(0, probability - 0.15),
            confidence_upper=min(1, probability + 0.15),
            model_params=params,
            features_used=features
        )

    def log_nowcast(
        self,
        forecast_date: str,
        gdp_growth: float,
        components: Dict[str, float],
        confidence_lower: Optional[float] = None,
        confidence_upper: Optional[float] = None,
        model_params: Optional[Dict] = None
    ) -> int:
        """
        Log a GDP nowcast.

        Args:
            forecast_date: Date being forecasted
            gdp_growth: Predicted annualized GDP growth rate
            components: Dict with keys like 'indpro', 'payems', 'rsxfs', 'houst'
            confidence_lower: Lower bound of confidence interval
            confidence_upper: Upper bound of confidence interval
            model_params: Model weights and scaling factors

        Returns:
            Forecast ID
        """
        params = model_params or {}
        params["component_weights"] = components

        return self.log_forecast(
            model_name=self.NOWCAST_GDP,
            forecast_date=forecast_date,
            horizon=self.HORIZON_CURRENT,
            predicted_value=gdp_growth,
            confidence_lower=confidence_lower,
            confidence_upper=confidence_upper,
            model_params=params,
            features_used=list(components.keys())
        )

    def log_expected_returns(
        self,
        forecast_date: str,
        asset_class: str,
        expected_return: float,
        components: Dict[str, float],
        proxy: str,
        volatility: Optional[float] = None,
        sharpe_ratio: Optional[float] = None
    ) -> int:
        """
        Log a capital-market-assumption forecast for one asset class.

        `components` is stored verbatim from api.calculations.cma: equities decompose
        as earnings yield + 10Y breakeven inflation, bonds as the 10Y yield alone.
        There is no regime-premium term, because the CMA is built only from observed
        inputs — a premium recorded here would be an assumption attributed to data.
        No confidence interval is stored either; the CMA models no forecast
        uncertainty, so the bounds stay NULL rather than being invented.

        Args:
            forecast_date: Forecast date
            asset_class: CMA asset class name (e.g. "US Large Cap", "US Bonds")
            expected_return: Predicted return (annualized, percent)
            components: Building blocks exactly as the CMA produced them
            proxy: Instrument whose realized return scores this forecast. Stored on the
                row so the record names what it refers to even if the asset table changes.
            volatility: Realized annualized volatility (percent), if available
            sharpe_ratio: Excess return over cash per unit volatility, if available

        Returns:
            Forecast ID
        """
        model_name = f"{self.EXPECTED_RETURNS}_{asset_class.lower().replace(' ', '_')}"

        return self.log_forecast(
            model_name=model_name,
            forecast_date=forecast_date,
            horizon=self.HORIZON_LONGTERM,
            predicted_value=expected_return,
            model_params={
                "components": components,
                "proxy": proxy,
                "volatility": volatility,
                "sharpe_ratio": sharpe_ratio,
            },
            features_used=sorted(components)
        )

    def log_momentum_signal(
        self,
        forecast_date: str,
        asset: str,
        momentum_score: float,
        signal: str,  # "BUY", "SELL", "NEUTRAL"
        time_series_component: float,
        cross_sectional_component: float,
        vix_level: Optional[float] = None
    ) -> int:
        """
        Log a momentum signal.

        Args:
            forecast_date: Signal date
            asset: Asset symbol or class
            momentum_score: Composite momentum score
            signal: Trading signal classification
            time_series_component: Time-series momentum component
            cross_sectional_component: Cross-sectional momentum component
            vix_level: VIX level at time of signal

        Returns:
            Forecast ID
        """
        model_name = f"{self.MOMENTUM_SIGNAL}_{asset.lower()}"

        params = {
            "time_series_weight": 0.5,
            "cross_sectional_weight": 0.5,
            "time_series_component": time_series_component,
            "cross_sectional_component": cross_sectional_component,
        }
        if vix_level:
            params["vix_level"] = vix_level
            params["crash_suppression_active"] = vix_level > 30

        return self.log_forecast(
            model_name=model_name,
            forecast_date=forecast_date,
            horizon=self.HORIZON_1M,
            predicted_value=momentum_score,
            predicted_class=signal,
            model_params=params,
            features_used=["returns_12m", "returns_1m", "volatility"]
        )

    def log_portfolio_allocation(
        self,
        forecast_date: str,
        weights: Dict[str, float],
        method: str,
        regime: Optional[str] = None,
        risk_contributions: Optional[Dict[str, float]] = None,
        target_volatility: Optional[float] = None,
        actual_volatility: Optional[float] = None,
        diversification_ratio: Optional[float] = None
    ) -> int:
        """
        Log the portfolio allocation in force, as a state rather than a prediction.

        `method` is required and must name what actually produced the weights. It was
        hardcoded to "risk_parity", but the producer is inverse 60-day volatility
        weighting, which ignores correlation and so is not risk parity — the dashboard's
        own comment distinguishes the two. Recording the wrong method misattributes every
        row in a durable accuracy record.

        Horizon is "current" and nothing is predicted: this logged horizon "1M" with
        predicted_class "rebalance", which reads as a claim that a rebalance happens
        within a month. No producer computes such a claim.

        The optional risk metrics are stored only when a producer supplied them. None is
        inferred, so an absent figure stays absent rather than becoming a zero.

        Args:
            forecast_date: Allocation date
            weights: Asset weights, keyed as the producer names them
            method: What produced the weights (e.g. "inverse_vol")
            regime: Macro regime in force at the time. Not the producer's stock–bond
                correlation label, which is a different thing under a similar name.
            risk_contributions: Risk contribution by asset, if computed
            target_volatility: Target volatility level, if one is set
            actual_volatility: Estimated portfolio volatility, if computed
            diversification_ratio: Diversification ratio, if computed

        Returns:
            Forecast ID
        """
        params = {"weights": weights, "method": method}
        if regime:
            params["regime"] = regime
        if risk_contributions:
            params["risk_contributions"] = risk_contributions
        if target_volatility:
            params["target_volatility"] = target_volatility
        if actual_volatility:
            params["actual_volatility"] = actual_volatility
        if diversification_ratio:
            params["diversification_ratio"] = diversification_ratio

        return self.log_forecast(
            model_name=self.PORTFOLIO_ALLOCATION,
            forecast_date=forecast_date,
            horizon=self.HORIZON_CURRENT,
            model_params=params,
            features_used=sorted(weights)
        )

    def update_realized(
        self,
        forecast_id: int,
        realized_value: Optional[float] = None,
        realized_class: Optional[str] = None
    ) -> bool:
        """
        Update a forecast with its realized outcome.

        Automatically computes error metrics (MAE, RMSE, directional accuracy).

        Args:
            forecast_id: The forecast ID from log_forecast
            realized_value: The actual realized value
            realized_class: The actual realized class

        Returns:
            True if update successful
        """
        try:
            result = update_forecast_realized(
                forecast_id=forecast_id,
                realized_value=realized_value,
                realized_class=realized_class
            )
            if result:
                self._logger.debug(
                    f"[ForecastTracker] Updated forecast {forecast_id} "
                    f"with realized value={realized_value}, class={realized_class}"
                )
            return result
        except Exception as e:
            self._logger.error(f"[ForecastTracker] Failed to update realized: {e}")
            return False

    def backfill_regime_realized(
        self,
        forecast_date: str,
        realized_regime: str
    ) -> int:
        """
        Backfill realized regime for all forecasts on a given date.

        This is used when actual regime data becomes available (computed ex-post).

        Args:
            forecast_date: The date forecasts were made for
            realized_regime: The actual regime that occurred

        Returns:
            Number of forecasts updated
        """
        from database.db import get_db

        updated = 0
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, predicted_class FROM forecast_history
                WHERE forecast_date = ?
                AND model_name IN (?, ?)
                AND realized_class IS NULL
            """, (forecast_date, self.REGIME_THRESHOLD, self.REGIME_HMM))

            rows = cursor.fetchall()
            for row in rows:
                forecast_id = row['id']
                predicted = row['predicted_class']
                directional_hit = 1 if predicted == realized_regime else 0

                cursor.execute("""
                    UPDATE forecast_history
                    SET realized_class = ?,
                        realized_timestamp = ?,
                        directional_hit = ?
                    WHERE id = ?
                """, (
                    realized_regime,
                    utcnow().isoformat(),
                    directional_hit,
                    forecast_id
                ))
                updated += 1

            conn.commit()

        if updated > 0:
            self._logger.info(
                f"[ForecastTracker] Backfilled {updated} regime forecasts for {forecast_date}"
            )
        return updated

    def backfill_expected_returns_realized(
        self,
        prices: Mapping[str, Mapping[str, float]],
        as_of: Optional[str] = None
    ) -> int:
        """
        Score matured expected-return forecasts against what the proxy actually did.

        realized_value is the proxy's return over the year following the forecast,
        annualized and in percent — the basis expected_return is already stated in, so
        the bias compute_forecast_accuracy reports is a like-for-like gap rather than an
        annual figure measured against a partial one.

        A forecast is scored only once that whole year has closed. Scaling a long-run
        expectation down to whatever has elapsed so far would compare it against noise
        and file a number that looks measured and is not, so a forecast logged today is
        scored from today plus a year and never sooner.

        Args:
            prices: {symbol: {"YYYY-MM-DD": close}} spanning the window. The dashboard
                already loads two years of daily closes for every CMA proxy, so this
                needs no fetch of its own.
            as_of: ISO date treated as today; defaults to the current UTC date

        Returns:
            Number of forecasts scored
        """
        import json
        from database.db import get_db

        today = date.fromisoformat(as_of) if as_of else datetime.now(timezone.utc).date()
        matured = (today - timedelta(days=self.EXPECTED_RETURNS_WINDOW_DAYS)).isoformat()
        # LIKE treats "_" as a single-character wildcard, so every separator in the model
        # name is escaped. The query string is raw so the backslash reaches SQLite rather
        # than being consumed as a Python escape.
        prefix = (self.EXPECTED_RETURNS + "_").replace("_", r"\_") + "%"

        with get_db() as conn:
            rows = conn.execute(r"""
                SELECT id, forecast_date, model_params FROM forecast_history
                WHERE realized_value IS NULL AND realized_class IS NULL
                  AND model_name LIKE ? ESCAPE '\' AND forecast_date <= ?
                ORDER BY forecast_date ASC
            """, (prefix, matured)).fetchall()

        scored, unscored = 0, 0
        for row in rows:
            params = json.loads(row["model_params"]) if row["model_params"] else {}
            dated = prices.get(params.get("proxy") or "") or {}
            forecast_day = row["forecast_date"]
            window_end = (date.fromisoformat(forecast_day)
                          + timedelta(days=self.EXPECTED_RETURNS_WINDOW_DAYS)).isoformat()
            days = sorted(dated)
            # Entry at the first close on or after the forecast, exit at the first on or
            # after a year later: both fall on trading days, so the window runs a year
            # plus at most a few days.
            d0 = next((d for d in days if d >= forecast_day), None)
            d1 = next((d for d in days if d >= window_end), None)
            realized = None
            if d0 and d1 and d1 > d0 and float(dated[d0]) > 0:
                elapsed = (date.fromisoformat(d1) - date.fromisoformat(d0)).days
                c0, c1 = float(dated[d0]), float(dated[d1])
                realized = round(((c1 / c0) ** (365.0 / elapsed) - 1.0) * 100.0, 4)
            if realized is None:
                unscored += 1
                continue
            if update_forecast_realized(row["id"], realized_value=realized):
                scored += 1

        if unscored:
            self._logger.warning(
                "[ForecastTracker] %d matured expected-return forecast(s) could not be "
                "scored: the proxy is absent from the supplied prices, or they do not "
                "reach a year past the forecast date", unscored
            )
        if scored:
            self._logger.info(
                f"[ForecastTracker] Scored {scored} matured expected-return forecast(s)"
            )
        return scored

    def get_history(
        self,
        model_name: Optional[str] = None,
        horizon: Optional[str] = None,
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        """
        Get forecast history with optional filtering.

        Args:
            model_name: Filter by model
            horizon: Filter by horizon
            limit: Maximum number of records

        Returns:
            List of forecast records
        """
        return get_forecast_history(model_name, horizon, limit)

    def get_unrealized(
        self,
        model_name: Optional[str] = None,
        before_date: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Get forecasts awaiting realized values.

        Useful for batch backfilling once data becomes available.

        Args:
            model_name: Filter by model
            before_date: Only forecasts before this date

        Returns:
            List of unrealized forecasts
        """
        return get_forecasts_without_realized(model_name, before_date)

    def get_model_accuracy(
        self,
        model_name: str,
        horizon: Optional[str] = None
    ) -> ForecastMetrics:
        """
        Get accuracy metrics for a model.

        Args:
            model_name: The model to evaluate
            horizon: Optional horizon filter

        Returns:
            ForecastMetrics with MAE, RMSE, directional accuracy, etc.
        """
        result = compute_forecast_accuracy(model_name, horizon)
        return ForecastMetrics(
            model_name=result['model_name'],
            horizon=result['horizon'],
            total_forecasts=result['total_forecasts'],
            evaluated=result['evaluated'],
            mae=result['mae'],
            rmse=result['rmse'],
            directional_accuracy=result['directional_accuracy'],
            bias=result['bias']
        )

    def get_accuracy_summary(self) -> Dict[str, Any]:
        """
        Get accuracy summary for all tracked models.

        Returns:
            Dictionary mapping model names to their accuracy metrics
        """
        from database.db import get_db

        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT DISTINCT model_name FROM forecast_history
            """)
            models = [row['model_name'] for row in cursor.fetchall()]

        summary = {}
        for model in models:
            summary[model] = self.get_model_accuracy(model).to_dict()

        return summary

    def get_regime_comparison(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Compare threshold vs HMM regime classification accuracy.

        Returns:
            Dictionary with agreement rate and individual accuracies
        """
        from database.db import get_db

        with get_db() as conn:
            cursor = conn.cursor()

            # Build query
            query = """
                SELECT
                    model_name,
                    COUNT(*) as total,
                    SUM(CASE WHEN directional_hit = 1 THEN 1 ELSE 0 END) as correct
                FROM forecast_history
                WHERE model_name IN (?, ?)
                AND realized_class IS NOT NULL
            """
            params = [self.REGIME_THRESHOLD, self.REGIME_HMM]

            if start_date:
                query += " AND forecast_date >= ?"
                params.append(start_date)
            if end_date:
                query += " AND forecast_date <= ?"
                params.append(end_date)

            query += " GROUP BY model_name"

            cursor.execute(query, params)

            results = {}
            for row in cursor.fetchall():
                total = row['total']
                correct = row['correct'] or 0
                results[row['model_name']] = {
                    'total': total,
                    'correct': correct,
                    'accuracy': round(correct / total, 4) if total > 0 else 0
                }

            # Calculate agreement rate
            cursor.execute("""
                SELECT
                    t.forecast_date,
                    t.predicted_class as threshold_regime,
                    h.predicted_class as hmm_regime
                FROM forecast_history t
                JOIN forecast_history h ON t.forecast_date = h.forecast_date
                WHERE t.model_name = ? AND h.model_name = ?
            """, (self.REGIME_THRESHOLD, self.REGIME_HMM))

            agreements = 0
            total_pairs = 0
            for row in cursor.fetchall():
                total_pairs += 1
                if row['threshold_regime'] == row['hmm_regime']:
                    agreements += 1

            return {
                'threshold_accuracy': results.get(self.REGIME_THRESHOLD, {}),
                'hmm_accuracy': results.get(self.REGIME_HMM, {}),
                'agreement_rate': round(agreements / total_pairs, 4) if total_pairs > 0 else 0,
                'agreement_count': agreements,
                'total_comparisons': total_pairs
            }


# Global instance
forecast_tracker = ForecastTracker()
