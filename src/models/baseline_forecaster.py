"""
Seasonal Baseline Forecaster: Day-of-Week + Trailing Momentum.

Why a baseline model is essential:
- Provides a simple, transparent benchmark that complex ML models must beat.
- Explains campus placement interview questions on "How do you know your ML model
  is actually adding value over a simple heuristic?"
- Zero hyperparameter tuning required, runs instantly, and handles day-of-week demand cycles.
"""

import numpy as np
import pandas as pd
from scipy import stats

from src.models.base import BaseForecaster


class BaselineForecaster(BaseForecaster):
    """Day-of-Week Average + 7-day Trailing Momentum Forecaster.

    Forecast logic:
    1. Learns the historical mean demand for each day of the week (Mon=0, ..., Sun=6).
    2. Adjusts predictions based on trailing 7-day momentum:
       momentum = (recent 7d actuals mean) - (overall historical mean).
    3. Prediction intervals are derived from historical residual standard deviation:
       y_hat +/- z * sigma_residuals.
    """

    def __init__(self, confidence_level: float = 0.95):
        super().__init__(confidence_level=confidence_level)
        self.dow_means: dict[int, float] = {}
        self.overall_mean: float = 0.0
        self.residual_std: float = 0.0
        self._z_score: float = stats.norm.ppf(1 - (1 - confidence_level) / 2)

    def fit(self, df: pd.DataFrame) -> "BaselineForecaster":
        """Fit baseline on historical daily trip records.

        Args:
            df: DataFrame containing 'trip_date' and 'total_trips'.
        """
        data = df.copy()
        data["trip_date"] = pd.to_datetime(data["trip_date"])
        data["dow"] = data["trip_date"].dt.dayofweek

        # Calculate weekday means and overall mean
        self.dow_means = data.groupby("dow")["total_trips"].mean().to_dict()
        self.overall_mean = float(data["total_trips"].mean())

        # In-sample predictions to compute residual standard deviation
        in_sample_preds = data["dow"].map(self.dow_means).values
        residuals = data["total_trips"].values - in_sample_preds
        self.residual_std = float(np.std(residuals, ddof=1)) if len(residuals) > 1 else 1.0

        self.is_fitted = True
        return self

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        """Predict expected daily trips with confidence intervals.

        Args:
            df: DataFrame containing 'trip_date'.
        """
        if not self.is_fitted:
            raise RuntimeError("Model must be fitted before predict() can be called.")

        res = df.copy()
        res["trip_date"] = pd.to_datetime(res["trip_date"])
        dows = res["trip_date"].dt.dayofweek

        # Base prediction from day-of-week average
        preds = dows.map(lambda d: self.dow_means.get(d, self.overall_mean)).values

        # Trailing momentum adjustment if rolling_7d_mean is present in df
        if "rolling_7d_mean" in res.columns:
            momentum = res["rolling_7d_mean"].fillna(self.overall_mean) - self.overall_mean
            preds = preds + 0.3 * momentum.values

        preds = np.maximum(0.0, preds)
        margin = self._z_score * self.residual_std

        return pd.DataFrame(
            {
                "trip_date": res["trip_date"],
                "predicted_trips": np.round(preds, 2),
                "lower_bound": np.round(np.maximum(0.0, preds - margin), 2),
                "upper_bound": np.round(preds + margin, 2),
            }
        )
