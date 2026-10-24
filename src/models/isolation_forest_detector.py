"""
Multi-Metric Isolation Forest Anomaly Detector.

Why Multi-Metric Isolation Forest:
- Univariate detectors only watch total trip volume.
- In reality, operations teams face multivariate KPI breakages:
  e.g., trip volume looks normal, but gross revenue collapsed due to a payment gateway outage;
  or trip distance dropped severely due to gridlock or snow.
- Isolation Forest partitions high-dimensional points using random splits:
  anomalous multi-metric combinations are isolated near the root of trees.
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest


class IsolationForestAnomalyDetector:
    """Multivariate anomaly detector for daily taxi operational KPIs."""

    DEFAULT_FEATURES = [
        "total_trips",
        "total_revenue",
        "avg_fare_per_trip",
        "avg_distance",
    ]

    def __init__(
        self,
        contamination: float = 0.05,
        n_estimators: int = 100,
        random_state: int = 42,
    ):
        """Initialize detector.

        Args:
            contamination: Expected proportion of outliers in the data (default 5%).
            n_estimators: Number of isolation trees (default 100).
            random_state: Seed for reproducibility.
        """
        self.contamination = contamination
        self.n_estimators = n_estimators
        self.random_state = random_state
        self.model = IsolationForest(
            contamination=self.contamination,
            n_estimators=self.n_estimators,
            random_state=self.random_state,
        )
        self.features: list[str] = []
        self.median_trips: float = 0.0
        self.is_fitted: bool = False

    def fit(
        self,
        df: pd.DataFrame,
        feature_cols: list[str] | None = None,
    ) -> "IsolationForestAnomalyDetector":
        """Fit Isolation Forest on historical multi-metric daily KPI records.

        Args:
            df: DataFrame containing daily KPI metrics.
            feature_cols: List of numerical columns to include.
        """
        data = df.copy()

        # Derive avg_fare_per_trip if not directly present
        if (
            "avg_fare_per_trip" not in data.columns
            and "total_revenue" in data.columns
            and "total_trips" in data.columns
        ):
            data["avg_fare_per_trip"] = data["total_revenue"] / data["total_trips"].replace(
                0, np.nan
            )
        if "avg_distance" not in data.columns:
            data["avg_distance"] = 3.0  # default NYC taxi distance

        candidate_cols = feature_cols or self.DEFAULT_FEATURES
        self.features = [col for col in candidate_cols if col in data.columns]
        if not self.features:
            raise ValueError(f"None of the required features {candidate_cols} found in DataFrame.")

        X = data[self.features].fillna(data[self.features].median())
        self.model.fit(X)

        self.median_trips = (
            float(data["total_trips"].median()) if "total_trips" in data.columns else 0.0
        )
        self.is_fitted = True
        return self

    def detect(self, df: pd.DataFrame) -> pd.DataFrame:
        """Detect multivariate anomalies across KPI metrics.

        Args:
            df: DataFrame with daily KPI features.

        Returns:
            DataFrame with columns:
                - trip_date
                - is_anomaly
                - anomaly_type (DROP, SURGE, NORMAL)
                - raw_anomaly_score
                - severity_score (0.0 to 1.0)
        """
        if not self.is_fitted:
            raise RuntimeError("Detector must be fitted before detect() can be called.")

        data = df.copy()
        if (
            "avg_fare_per_trip" not in data.columns
            and "total_revenue" in data.columns
            and "total_trips" in data.columns
        ):
            data["avg_fare_per_trip"] = data["total_revenue"] / data["total_trips"].replace(
                0, np.nan
            )
        if "avg_distance" not in data.columns:
            data["avg_distance"] = 3.0

        X = data[self.features].fillna(data[self.features].median())

        # -1 = anomaly, 1 = inlier
        raw_preds = self.model.predict(X)
        is_anomaly = raw_preds == -1

        # Decision function: lower values mean more anomalous (typically in range [-0.5, 0.5])
        decision_scores = self.model.decision_function(X)

        # Scale decision function to severity [0, 1] for anomalies
        # Negative scores correspond to outliers
        min_score = np.min(decision_scores)
        max_score = np.max(decision_scores)
        score_range = max(max_score - min_score, 1e-6)

        # Inverse scaling: lowest decision score has highest severity
        norm_severity = (max_score - decision_scores) / score_range
        severity_score = np.where(is_anomaly, np.clip(norm_severity, 0.1, 1.0), 0.0)

        # Classify direction based on total_trips vs historical median
        actual_trips = (
            data["total_trips"].values if "total_trips" in data.columns else np.zeros(len(data))
        )
        anomaly_type = np.where(
            is_anomaly,
            np.where(actual_trips < self.median_trips, "DROP", "SURGE"),
            "NORMAL",
        )

        trip_dates = (
            pd.to_datetime(data["trip_date"])
            if "trip_date" in data.columns
            else pd.date_range("2024-01-01", periods=len(data))
        )

        return pd.DataFrame(
            {
                "trip_date": trip_dates,
                "is_anomaly": is_anomaly,
                "anomaly_type": anomaly_type,
                "raw_anomaly_score": np.round(decision_scores, 4),
                "severity_score": np.round(severity_score, 2),
            }
        )
