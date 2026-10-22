"""
Meta / Facebook Prophet Forecaster for Daily Taxi Demand.

Why Prophet:
- Decomposable additive model: trend + weekly seasonality + yearly seasonality + holidays.
- Explicit modeling of calendar holidays and vacation periods.
- Naturally generates Bayesian uncertainty intervals for lower and upper bounds.
- Robust to missing dates and shifts in trend.
"""

import logging

import pandas as pd
from prophet import Prophet

from src.models.base import BaseForecaster

# Suppress cmdstanpy verbose logs
logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
logging.getLogger("prophet").setLevel(logging.WARNING)


class ProphetForecaster(BaseForecaster):
    """Decomposable additive time-series model powered by Prophet."""

    def __init__(
        self,
        confidence_level: float = 0.95,
        seasonality_mode: str = "additive",
        changepoint_prior_scale: float = 0.05,
    ):
        super().__init__(confidence_level=confidence_level)
        self.seasonality_mode = seasonality_mode
        self.changepoint_prior_scale = changepoint_prior_scale
        self.model: Prophet | None = None

    def fit(self, df: pd.DataFrame) -> "ProphetForecaster":
        """Fit Prophet model on daily trip counts.

        Args:
            df: DataFrame containing 'trip_date' and 'total_trips'.
        """
        prophet_df = pd.DataFrame(
            {
                "ds": pd.to_datetime(df["trip_date"]),
                "y": df["total_trips"].astype(float),
            }
        ).dropna()

        self.model = Prophet(
            interval_width=self.confidence_level,
            seasonality_mode=self.seasonality_mode,
            changepoint_prior_scale=self.changepoint_prior_scale,
            weekly_seasonality=True,
            yearly_seasonality=True,
            daily_seasonality=False,
        )

        # Add US national holidays
        self.model.add_country_holidays(country_name="US")

        self.model.fit(prophet_df)
        self.is_fitted = True
        return self

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        """Forecast demand and credible intervals using Prophet.

        Args:
            df: DataFrame with 'trip_date' to predict.
        """
        if not self.is_fitted or self.model is None:
            raise RuntimeError("Model must be fitted before predict() can be called.")

        future = pd.DataFrame({"ds": pd.to_datetime(df["trip_date"])})
        forecast = self.model.predict(future)

        yhat = forecast["yhat"].clip(lower=0.0).round(2)
        yhat_lower = forecast["yhat_lower"].clip(lower=0.0).round(2)
        yhat_upper = forecast["yhat_upper"].round(2)

        return pd.DataFrame(
            {
                "trip_date": forecast["ds"],
                "predicted_trips": yhat,
                "lower_bound": yhat_lower,
                "upper_bound": yhat_upper,
            }
        )
