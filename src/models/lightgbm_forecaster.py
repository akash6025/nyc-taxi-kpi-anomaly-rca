"""
LightGBM Gradient Boosted Decision Tree Forecaster for Daily Demand.

Why LightGBM:
- Fast training and low memory footprint compared to traditional XGBoost.
- Handles non-linear feature interactions (e.g., weekend effects combined with holidays).
- Leverages engineered lag features (t-1, t-7, t-14, t-28) and rolling statistics.
- Produces feature importance rankings for ML explainability in interview walkthroughs.
"""

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from scipy import stats

from src.models.base import BaseForecaster
from src.models.features import FEATURE_COLUMNS, create_forecasting_features


class LightGBMForecaster(BaseForecaster):
    """Gradient Boosted Decision Tree Forecaster using LightGBM."""

    def __init__(
        self,
        n_estimators: int = 150,
        learning_rate: float = 0.05,
        num_leaves: int = 31,
        confidence_level: float = 0.95,
        random_state: int = 42,
    ):
        super().__init__(confidence_level=confidence_level)
        self.n_estimators = n_estimators
        self.learning_rate = learning_rate
        self.num_leaves = num_leaves
        self.random_state = random_state

        self.model = LGBMRegressor(
            n_estimators=self.n_estimators,
            learning_rate=self.learning_rate,
            num_leaves=self.num_leaves,
            random_state=self.random_state,
            verbose=-1,
        )
        self.residual_std: float = 0.0
        self._z_score: float = stats.norm.ppf(1 - (1 - confidence_level) / 2)
        self.feature_names: list[str] = FEATURE_COLUMNS

    def fit(self, df: pd.DataFrame) -> "LightGBMForecaster":
        """Fit LightGBM on historical daily trips and engineered features.

        Args:
            df: DataFrame with 'trip_date' and 'total_trips'. Can be raw or pre-featured.
        """
        # Ensure features are present
        if not all(col in df.columns for col in self.feature_names):
            featured_df = create_forecasting_features(df, target_col="total_trips", drop_na=True)
        else:
            featured_df = df.dropna(subset=self.feature_names).copy()

        X = featured_df[self.feature_names]
        y = featured_df["total_trips"]

        self.model.fit(X, y)

        # In-sample residuals for confidence intervals
        in_sample_preds = self.model.predict(X)
        residuals = y.values - in_sample_preds
        self.residual_std = float(np.std(residuals, ddof=1)) if len(residuals) > 1 else 1.0

        self.is_fitted = True
        return self

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        """Predict expected trips and prediction intervals using LightGBM.

        Args:
            df: DataFrame containing dates and lag features to predict.
        """
        if not self.is_fitted:
            raise RuntimeError("Model must be fitted before predict() can be called.")

        # Ensure features are present
        if not all(col in df.columns for col in self.feature_names):
            featured_df = create_forecasting_features(df, drop_na=False)
        else:
            featured_df = df.copy()

        # Handle any remaining initial NaNs by forward/backward filling
        X = featured_df[self.feature_names].bfill().ffill()
        preds = np.maximum(0.0, self.model.predict(X))

        margin = self._z_score * self.residual_std

        return pd.DataFrame(
            {
                "trip_date": pd.to_datetime(featured_df["trip_date"]),
                "predicted_trips": np.round(preds, 2),
                "lower_bound": np.round(np.maximum(0.0, preds - margin), 2),
                "upper_bound": np.round(preds + margin, 2),
            }
        )

    def get_feature_importances(self) -> pd.DataFrame:
        """Return feature importance ranking for interpretability."""
        if not self.is_fitted:
            raise RuntimeError("Model must be fitted to get feature importances.")

        return (
            pd.DataFrame(
                {
                    "feature": self.feature_names,
                    "importance": self.model.feature_importances_,
                }
            )
            .sort_values("importance", ascending=False)
            .reset_index(drop=True)
        )
