"""
Base classes and interfaces for forecasting models.

Why an abstract base class:
- Enforces a unified API across all 3 models (Baseline, Prophet, LightGBM).
- Ensures every model returns identical forecast schemas:
  `trip_date`, `predicted_trips`, `lower_bound`, `upper_bound`.
- Simplifies model switching, backtesting, and production serving in FastAPI.
"""

from abc import ABC, abstractmethod

import pandas as pd


class BaseForecaster(ABC):
    """Abstract interface for all daily demand forecasters."""

    def __init__(self, confidence_level: float = 0.95):
        """Initialize forecaster.

        Args:
            confidence_level: Desired coverage probability for prediction intervals (default 95%).
        """
        self.confidence_level = confidence_level
        self.is_fitted: bool = False

    @abstractmethod
    def fit(self, df: pd.DataFrame) -> "BaseForecaster":
        """Fit model on historical daily data.

        Args:
            df: DataFrame containing at least 'trip_date' and 'total_trips'.

        Returns:
            self
        """
        pass

    @abstractmethod
    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        """Generate demand forecasts and prediction intervals.

        Args:
            df: DataFrame with dates to predict and required lag features.

        Returns:
            DataFrame with columns:
                - trip_date: date of prediction
                - predicted_trips: expected trip count
                - lower_bound: lower bound of confidence interval
                - upper_bound: upper bound of confidence interval
        """
        pass
