"""
Ensemble Anomaly Detector combining Statistical, Residual Band, and Isolation Forest detectors.

Why an Ensemble:
- Single detectors suffer from blind spots:
  - Statistical Z-scores miss trends or structural holiday shifts.
  - Residual bands depend on forecaster accuracy.
  - Isolation Forest is unsupervised and lacks explicit confidence bounds.
- The Ensemble pools votes across all 3 methods to produce a robust, high-confidence
  anomaly flag and severity score [0.0, 1.0], minimizing false positive alerts for operations.
"""

import logging

import numpy as np
import pandas as pd

from src.models.base import BaseForecaster
from src.models.isolation_forest_detector import IsolationForestAnomalyDetector
from src.models.residual_detector import ForecastResidualAnomalyDetector
from src.models.statistical_detector import StatisticalAnomalyDetector

logger = logging.getLogger(__name__)


class EnsembleAnomalyDetector:
    """Combines 3 anomaly detectors using majority/consensus voting and severity pooling."""

    def __init__(
        self,
        forecaster: BaseForecaster | None = None,
        min_votes: int = 2,
        z_threshold: float = 2.5,
        isolation_contamination: float = 0.05,
    ):
        """Initialize ensemble.

        Args:
            forecaster: Fitted BaseForecaster (e.g. LightGBM or Prophet) for residual detector.
            min_votes: Minimum detector votes required to declare an anomaly (default 2 of 3).
            z_threshold: Standard deviations threshold for statistical detector.
            isolation_contamination: Contamination parameter for Isolation Forest.
        """
        self.forecaster = forecaster
        self.min_votes = min_votes

        self.stat_detector = StatisticalAnomalyDetector(z_threshold=z_threshold)
        self.res_detector = ForecastResidualAnomalyDetector(forecaster=forecaster)
        self.iso_detector = IsolationForestAnomalyDetector(contamination=isolation_contamination)

        self.is_fitted: bool = False

    def fit(self, df: pd.DataFrame) -> "EnsembleAnomalyDetector":
        """Fit statistical and isolation forest detectors on historical data."""
        self.stat_detector.fit(df, target_col="total_trips")
        self.iso_detector.fit(df)
        self.is_fitted = True
        return self

    def detect(
        self,
        df: pd.DataFrame,
        forecast_df: pd.DataFrame | None = None,
    ) -> pd.DataFrame:
        """Run all 3 detectors and generate consolidated ensemble anomaly decisions.

        Args:
            df: DataFrame containing daily KPI actuals.
            forecast_df: Optional pre-computed forecast DataFrame with confidence bounds.

        Returns:
            Consolidated DataFrame with ensemble votes, anomaly flags, types, and severity.
        """
        if not self.is_fitted:
            raise RuntimeError("Ensemble must be fitted before detect() can be called.")

        data = df.copy()
        data["trip_date"] = pd.to_datetime(data["trip_date"])

        # 1. Run Statistical Detector
        df_stat = self.stat_detector.detect(data, target_col="total_trips")

        # 2. Run Residual Band Detector
        df_res = self.res_detector.detect(data, forecast_df=forecast_df, target_col="total_trips")

        # 3. Run Isolation Forest Detector
        df_iso = self.iso_detector.detect(data)

        # Merge detector outputs on trip_date
        m = pd.DataFrame({"trip_date": data["trip_date"]})
        m["actual_trips"] = df_res["actual_trips"]
        m["expected_trips"] = df_res["expected_trips"]
        m["lower_bound"] = df_res["lower_bound"]
        m["upper_bound"] = df_res["upper_bound"]
        m["residual"] = df_res["residual"]
        m["pct_deviation"] = df_res["pct_deviation"]

        # Detector flags
        flag_stat = df_stat["is_anomaly"].values
        flag_res = df_res["is_anomaly"].values
        flag_iso = df_iso["is_anomaly"].values

        m["flagged_by_statistical"] = flag_stat
        m["flagged_by_residual"] = flag_res
        m["flagged_by_isolation_forest"] = flag_iso

        # Vote aggregation
        votes = flag_stat.astype(int) + flag_res.astype(int) + flag_iso.astype(int)
        m["detector_votes"] = votes

        # Decision rule: votes >= min_votes OR strong residual breach
        strong_residual_breach = flag_res & (df_res["severity_score"] >= 0.5)
        is_consensus_anomaly = (votes >= self.min_votes) | strong_residual_breach
        m["is_anomaly"] = is_consensus_anomaly

        # Consensus direction (DROP vs SURGE)
        # Driven by residual sign (actual < expected -> DROP)
        m["anomaly_type"] = np.where(
            is_consensus_anomaly,
            np.where(m["residual"] < 0, "DROP", "SURGE"),
            "NORMAL",
        )

        # Pooled Severity Score
        sev_stat = df_stat["severity_score"].values
        sev_res = df_res["severity_score"].values
        sev_iso = df_iso["severity_score"].values

        # Mean severity of detectors that flagged the observation
        sum_sev = (sev_stat * flag_stat) + (sev_res * flag_res) + (sev_iso * flag_iso)
        avg_sev = np.where(votes > 0, sum_sev / np.maximum(votes, 1), 0.0)

        m["severity_score"] = np.round(
            np.where(is_consensus_anomaly, np.clip(avg_sev, 0.1, 1.0), 0.0), 2
        )

        return m

    def get_flagged_anomalies(
        self,
        df: pd.DataFrame,
        forecast_df: pd.DataFrame | None = None,
    ) -> pd.DataFrame:
        """Filter and return only dates identified as anomalies, sorted by severity."""
        results = self.detect(df, forecast_df=forecast_df)
        return (
            results[results["is_anomaly"]]
            .sort_values("severity_score", ascending=False)
            .reset_index(drop=True)
        )
