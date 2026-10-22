"""
Evaluation metrics and temporal validation split for time-series forecasting.

Metrics:
- MAE (Mean Absolute Error): scale-dependent average magnitude of errors.
- RMSE (Root Mean Squared Error): penalizes large outlier errors more heavily.
- MAPE (Mean Absolute Percentage Error): intuitive percentage error.
- WAPE (Weighted Absolute Percentage Error):
    WAPE = (sum |y - y_hat|) / (sum y) * 100%
    Critical for demand forecasting: avoids distorted MAPE values on low-volume days
    and reflects total business volume accuracy.
"""

import numpy as np
import pandas as pd


def temporal_train_test_split(
    df: pd.DataFrame,
    split_date: str = "2025-01-01",
    date_col: str = "trip_date",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Chronologically split dataset into training and test holdouts.

    Why temporal split instead of random k-fold:
    Random shuffling leaks future data into past predictions. A strict chronological
    split preserves temporal sequence and accurately mimics real-world production forecasting.
    """
    df_sorted = df.copy()
    df_sorted[date_col] = pd.to_datetime(df_sorted[date_col])
    df_sorted = df_sorted.sort_values(date_col).reset_index(drop=True)

    dt_split = pd.to_datetime(split_date)
    train_mask = df_sorted[date_col] < dt_split
    test_mask = df_sorted[date_col] >= dt_split

    train_df = df_sorted[train_mask].reset_index(drop=True)
    test_df = df_sorted[test_mask].reset_index(drop=True)

    return train_df, test_df


def compute_mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Mean Absolute Error."""
    return float(np.mean(np.abs(y_true - y_pred)))


def compute_rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Root Mean Squared Error."""
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def compute_mape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Mean Absolute Percentage Error (ignores y_true == 0 to prevent div/0)."""
    mask = y_true != 0
    if not np.any(mask):
        return 0.0
    return float(np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100.0)


def compute_wape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Weighted Absolute Percentage Error = sum(|y - y_hat|) / sum(y) * 100%."""
    total_y = np.sum(y_true)
    if total_y == 0:
        return 0.0
    return float(np.sum(np.abs(y_true - y_pred)) / total_y * 100.0)


def evaluate_forecast(
    y_true: pd.Series | np.ndarray,
    y_pred: pd.Series | np.ndarray,
) -> dict[str, float]:
    """Compute all standard time series evaluation metrics.

    Returns dict with keys: 'mae', 'rmse', 'mape', 'wape'.
    """
    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)

    return {
        "mae": round(compute_mae(yt, yp), 2),
        "rmse": round(compute_rmse(yt, yp), 2),
        "mape": round(compute_mape(yt, yp), 2),
        "wape": round(compute_wape(yt, yp), 2),
    }


def compare_models(metrics_by_model: dict[str, dict[str, float]]) -> pd.DataFrame:
    """Build a comparative leaderboard table from model evaluation results."""
    rows = []
    for model_name, metrics in metrics_by_model.items():
        row = {"model": model_name, **metrics}
        rows.append(row)

    df_comp = pd.DataFrame(rows)
    return df_comp.sort_values("wape", ascending=True).reset_index(drop=True)
