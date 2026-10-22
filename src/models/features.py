"""
Feature engineering module for time series demand forecasting.

Design & Data Leakage Prevention:
- All lag features (lag_1, lag_7, lag_14, lag_28) use strict positive shift:
  t's value is derived ONLY from t-k.
- All rolling statistics (rolling 7d/28d mean and std) are computed on
  `total_trips.shift(1)` so the current day's target is never part of the feature window.
- Calendar features provide daily, weekly, and yearly seasonality representation.
- NYC/US public holiday indicators account for sharp taxi demand anomalies on federal holidays.
"""

import numpy as np
import pandas as pd

try:
    import holidays

    US_NY_HOLIDAYS = holidays.US(subdiv="NY")
except Exception:
    US_NY_HOLIDAYS = None


FEATURE_COLUMNS = [
    "lag_1",
    "lag_2",
    "lag_7",
    "lag_14",
    "lag_21",
    "lag_28",
    "rolling_7d_mean",
    "rolling_7d_std",
    "rolling_14d_mean",
    "rolling_28d_mean",
    "day_of_week",
    "is_weekend",
    "month",
    "day_of_month",
    "sin_day_of_week",
    "cos_day_of_week",
    "sin_day_of_year",
    "cos_day_of_year",
    "is_holiday",
]


def create_forecasting_features(
    df: pd.DataFrame,
    target_col: str = "total_trips",
    drop_na: bool = True,
) -> pd.DataFrame:
    """Engineer time-series lag, rolling, calendar, and holiday features.

    Args:
        df: DataFrame containing at least 'trip_date' and the target column.
        target_col: Name of column to forecast (default 'total_trips').
        drop_na: Whether to drop initial rows with NaNs due to 28-day lags.

    Returns:
        DataFrame sorted by trip_date with engineered feature columns.
    """
    res = df.copy()
    res["trip_date"] = pd.to_datetime(res["trip_date"])
    res = res.sort_values("trip_date").reset_index(drop=True)

    y = res[target_col]

    # --- Lag Features (Strict Positive Shifts) ---
    res["lag_1"] = y.shift(1)
    res["lag_2"] = y.shift(2)
    res["lag_7"] = y.shift(7)
    res["lag_14"] = y.shift(14)
    res["lag_21"] = y.shift(21)
    res["lag_28"] = y.shift(28)

    # --- Rolling Statistics (Shifted by 1 to Prevent Target Leakage) ---
    shifted = y.shift(1)
    res["rolling_7d_mean"] = shifted.rolling(window=7, min_periods=1).mean()
    res["rolling_7d_std"] = shifted.rolling(window=7, min_periods=1).std().fillna(0.0)
    res["rolling_14d_mean"] = shifted.rolling(window=14, min_periods=1).mean()
    res["rolling_28d_mean"] = shifted.rolling(window=28, min_periods=1).mean()

    # --- Calendar Features ---
    dt = res["trip_date"].dt
    res["day_of_week"] = dt.dayofweek
    res["is_weekend"] = (res["day_of_week"] >= 5).astype(int)
    res["month"] = dt.month
    res["day_of_month"] = dt.day

    # Cyclical day-of-week (period = 7)
    res["sin_day_of_week"] = np.sin(2 * np.pi * res["day_of_week"] / 7.0)
    res["cos_day_of_week"] = np.cos(2 * np.pi * res["day_of_week"] / 7.0)

    # Cyclical day-of-year (period = 365.25)
    day_of_year = dt.dayofyear
    res["sin_day_of_year"] = np.sin(2 * np.pi * day_of_year / 365.25)
    res["cos_day_of_year"] = np.cos(2 * np.pi * day_of_year / 365.25)

    # --- Holidays ---
    if US_NY_HOLIDAYS is not None:
        res["is_holiday"] = res["trip_date"].apply(lambda d: int(d.date() in US_NY_HOLIDAYS))
    else:
        res["is_holiday"] = 0

    if drop_na:
        res = res.dropna(subset=["lag_28"]).reset_index(drop=True)

    return res
