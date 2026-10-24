"""
Statistical Anomaly Detector: Day-of-Week Adjusted Rolling Z-Score and IQR.

Why Day-of-Week adjustment is crucial:
- Naive rolling averages mix low-demand days (e.g., Sundays) with peak days (e.g., Fridays),
  causing false anomaly alerts every weekend.
- By calculating trailing statistics segmented by day-of-week, this detector
  normalizes weekday seasonal patterns without requiring complex machine learning.
- Uses both Gaussian Z-score and non-parametric Interquartile Range (IQR) for robustness.
"""

import numpy as np
import pandas as pd


class StatisticalAnomalyDetector:
    """Statistical time-series anomaly detector using Day-of-Week adjusted rolling metrics."""

    def __init__(
        self,
        z_threshold: float = 2.5,
        iqr_multiplier: float = 1.5,
        min_history_days: int = 14,
    ):
        """Initialize detector.

        Args:
            z_threshold: Standard deviations from mean to flag as an anomaly (default 2.5).
            iqr_multiplier: Tukey's fence multiplier (default 1.5).
            min_history_days: Minimum observations needed per weekday.
        """
        self.z_threshold = z_threshold
        self.iqr_multiplier = iqr_multiplier
        self.min_history_days = min_history_days
        self.stats_by_dow: dict[int, dict[str, float]] = {}
        self.is_fitted: bool = False

    def fit(
        self, df: pd.DataFrame, target_col: str = "total_trips"
    ) -> "StatisticalAnomalyDetector":
        """Compute weekday baseline distributions (mean, std, median, IQR).

        Args:
            df: DataFrame containing 'trip_date' and target column.
            target_col: Column to analyze.
        """
        data = df.copy()
        data["trip_date"] = pd.to_datetime(data["trip_date"])
        data["dow"] = data["trip_date"].dt.dayofweek

        for dow in range(7):
            subset = data[data["dow"] == dow][target_col].dropna().values
            if len(subset) == 0:
                continue

            mean = float(np.mean(subset))
            raw_std = float(np.std(subset, ddof=1)) if len(subset) > 1 else 1.0

            q25 = float(np.percentile(subset, 25))
            median = float(np.median(subset))
            q75 = float(np.percentile(subset, 75))
            iqr = max(q75 - q25, 1.0)

            # Robust standard deviation via Median Absolute Deviation (MAD):
            # Breakdown point is 50%, preventing outlier masking/inflation of variance
            mad = float(np.median(np.abs(subset - median)))
            robust_std = 1.4826 * mad if mad > 0 else raw_std
            effective_std = max(robust_std, 1.0)

            self.stats_by_dow[dow] = {
                "mean": mean,
                "std": effective_std,
                "raw_std": raw_std,
                "median": median,
                "q25": q25,
                "q75": q75,
                "iqr": iqr,
                "lower_iqr": q25 - (self.iqr_multiplier * iqr),
                "upper_iqr": q75 + (self.iqr_multiplier * iqr),
            }

        self.is_fitted = True
        return self

    def detect(self, df: pd.DataFrame, target_col: str = "total_trips") -> pd.DataFrame:
        """Detect anomalies across daily observations.

        Args:
            df: DataFrame containing 'trip_date' and target column.

        Returns:
            DataFrame with columns:
                - trip_date
                - actual_trips
                - expected_trips
                - z_score
                - is_anomaly
                - anomaly_type (DROP, SURGE, NORMAL)
                - severity_score (0.0 to 1.0)
        """
        if not self.is_fitted:
            raise RuntimeError("Detector must be fitted before detect() can be called.")

        res = df.copy()
        res["trip_date"] = pd.to_datetime(res["trip_date"])
        res["dow"] = res["trip_date"].dt.dayofweek

        expected_trips = []
        z_scores = []
        is_anomalies = []
        anomaly_types = []
        severity_scores = []

        for _, row in res.iterrows():
            dow = row["dow"]
            actual = float(row[target_col])
            stats = self.stats_by_dow.get(dow)

            if stats is None:
                expected_trips.append(actual)
                z_scores.append(0.0)
                is_anomalies.append(False)
                anomaly_types.append("NORMAL")
                severity_scores.append(0.0)
                continue

            median = stats["median"]
            std = stats["std"]
            # Robust Modified Z-Score: (x - median) / (1.4826 * MAD)
            z = (actual - median) / std

            # Check both Z-score and IQR fence
            is_z_anomaly = abs(z) >= self.z_threshold
            is_iqr_anomaly = (actual < stats["lower_iqr"]) or (actual > stats["upper_iqr"])
            is_anom = is_z_anomaly or is_iqr_anomaly

            if is_anom:
                anom_type = "DROP" if actual < median else "SURGE"
                # Severity scaled from z_threshold to 5.0 z-score
                severity = float(
                    np.clip(
                        (abs(z) - self.z_threshold) / (5.0 - self.z_threshold + 1e-6), 0.1, 1.0
                    )
                )
            else:
                anom_type = "NORMAL"
                severity = 0.0

            expected_trips.append(round(median, 2))
            z_scores.append(round(z, 2))
            is_anomalies.append(is_anom)
            anomaly_types.append(anom_type)
            severity_scores.append(round(severity, 2))

        return pd.DataFrame(
            {
                "trip_date": res["trip_date"],
                "actual_trips": res[target_col],
                "expected_trips": expected_trips,
                "z_score": z_scores,
                "is_anomaly": is_anomalies,
                "anomaly_type": anomaly_types,
                "severity_score": severity_scores,
            }
        )
