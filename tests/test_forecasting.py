"""
Tests for demand forecasting models, feature engineering, and evaluation metrics.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from src.models.baseline_forecaster import BaselineForecaster
from src.models.evaluate import (
    compare_models,
    compute_mae,
    compute_rmse,
    compute_wape,
    evaluate_forecast,
    temporal_train_test_split,
)
from src.models.features import FEATURE_COLUMNS, create_forecasting_features
from src.models.lightgbm_forecaster import LightGBMForecaster
from src.models.prophet_forecaster import ProphetForecaster


@pytest.fixture
def sample_daily_data():
    """Create 90 days of deterministic daily taxi demand data."""
    start_date = date(2024, 1, 1)
    dates = [start_date + timedelta(days=i) for i in range(90)]

    # Weekly pattern: base 10,000 + 3,000 for Fri/Sat (dow 4, 5)
    trips = []
    for d in dates:
        dow = d.weekday()
        vol = 13000 if dow in (4, 5) else 10000
        trips.append(vol)

    return pd.DataFrame({"trip_date": dates, "total_trips": trips})


class TestFeatureEngineering:
    """Verify time series lag creation and data leakage prevention."""

    def test_lag_alignment(self, sample_daily_data):
        featured = create_forecasting_features(sample_daily_data, drop_na=False)

        # lag_1 at index 1 must equal total_trips at index 0
        assert featured["lag_1"].iloc[1] == sample_daily_data["total_trips"].iloc[0]
        # lag_7 at index 7 must equal total_trips at index 0
        assert featured["lag_7"].iloc[7] == sample_daily_data["total_trips"].iloc[0]

    def test_no_target_leakage_in_rolling_statistics(self, sample_daily_data):
        """Modifying total_trips at day t MUST NOT change rolling features at day t."""
        df1 = sample_daily_data.copy()
        feat1 = create_forecasting_features(df1, drop_na=False)

        # Alter day 10 target dramatically
        df2 = sample_daily_data.copy()
        df2.loc[10, "total_trips"] = 999999
        feat2 = create_forecasting_features(df2, drop_na=False)

        # Rolling 7d mean at day 10 must be identical because it only looks at days <= 9
        assert feat1.loc[10, "rolling_7d_mean"] == feat2.loc[10, "rolling_7d_mean"]
        # Day 11 rolling mean will reflect the change
        assert feat1.loc[11, "rolling_7d_mean"] != feat2.loc[11, "rolling_7d_mean"]

    def test_feature_columns_present(self, sample_daily_data):
        featured = create_forecasting_features(sample_daily_data, drop_na=True)
        for col in FEATURE_COLUMNS:
            assert col in featured.columns, f"Missing feature: {col}"


class TestBaselineForecaster:
    """Test Day-of-Week + Trailing Momentum baseline forecaster."""

    def test_fit_and_predict(self, sample_daily_data):
        train_df, test_df = temporal_train_test_split(sample_daily_data, split_date="2024-03-01")
        model = BaselineForecaster(confidence_level=0.95)
        model.fit(train_df)

        preds = model.predict(test_df)
        assert len(preds) == len(test_df)
        assert set(preds.columns) == {"trip_date", "predicted_trips", "lower_bound", "upper_bound"}

        # Confidence bounds check
        assert (preds["lower_bound"] <= preds["predicted_trips"]).all()
        assert (preds["predicted_trips"] <= preds["upper_bound"]).all()


class TestLightGBMForecaster:
    """Test gradient boosted tree forecaster."""

    def test_fit_and_predict(self, sample_daily_data):
        train_df, test_df = temporal_train_test_split(sample_daily_data, split_date="2024-03-01")
        model = LightGBMForecaster(n_estimators=50, random_state=42)
        model.fit(train_df)

        preds = model.predict(test_df)
        assert len(preds) == len(test_df)
        assert (preds["lower_bound"] <= preds["predicted_trips"]).all()
        assert (preds["predicted_trips"] <= preds["upper_bound"]).all()

        importances = model.get_feature_importances()
        assert not importances.empty
        assert "importance" in importances.columns


class TestProphetForecaster:
    """Test Prophet additive forecaster."""

    def test_fit_and_predict(self, sample_daily_data):
        train_df, test_df = temporal_train_test_split(sample_daily_data, split_date="2024-03-01")
        model = ProphetForecaster(confidence_level=0.95)
        model.fit(train_df)

        preds = model.predict(test_df)
        assert len(preds) == len(test_df)
        assert (preds["lower_bound"] <= preds["upper_bound"]).all()


class TestEvaluationMetrics:
    """Test mathematical accuracy of forecasting metrics."""

    def test_metric_calculations(self):
        y_true = np.array([100.0, 200.0, 300.0])
        y_pred = np.array([110.0, 190.0, 330.0])  # errors: +10, -10, +30

        # MAE = (10 + 10 + 30) / 3 = 50 / 3 = 16.67
        assert abs(compute_mae(y_true, y_pred) - 16.67) < 0.05
        # RMSE = sqrt((100 + 100 + 900) / 3) = sqrt(1100 / 3) = 19.15
        assert abs(compute_rmse(y_true, y_pred) - 19.15) < 0.05
        # WAPE = (10 + 10 + 30) / (100 + 200 + 300) = 50 / 600 = 8.33%
        assert abs(compute_wape(y_true, y_pred) - 8.33) < 0.05

    def test_evaluate_forecast_dictionary(self):
        y_true = [100, 200]
        y_pred = [100, 200]
        res = evaluate_forecast(y_true, y_pred)
        assert res["mae"] == 0.0
        assert res["rmse"] == 0.0
        assert res["wape"] == 0.0

    def test_leaderboard_sorting(self):
        results = {
            "model_b": {"mae": 50, "rmse": 60, "mape": 5.0, "wape": 4.5},
            "model_a": {"mae": 20, "rmse": 25, "mape": 2.0, "wape": 1.8},
        }
        lb = compare_models(results)
        # model_a has lower WAPE, should be ranked 1st
        assert lb.iloc[0]["model"] == "model_a"
