"""
Unit tests for the 3 anomaly detectors and the ensemble detection engine.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from src.models.anomaly_detector import EnsembleAnomalyDetector
from src.models.baseline_forecaster import BaselineForecaster
from src.models.isolation_forest_detector import IsolationForestAnomalyDetector
from src.models.residual_detector import ForecastResidualAnomalyDetector
from src.models.statistical_detector import StatisticalAnomalyDetector


@pytest.fixture
def synthetic_timeseries():
    """Create 60 days of regular daily taxi demand with 2 injected anomalies."""
    start_date = date(2024, 1, 1)
    dates = [start_date + timedelta(days=i) for i in range(60)]

    trips = []
    revenues = []
    distances = []

    for i, d in enumerate(dates):
        dow = d.weekday()
        base = 12000 if dow in (4, 5) else 10000

        # Inject DROP on day 20 (Severe Drop)
        if i == 20:
            vol = 2000
        # Inject SURGE on day 40 (Spike)
        elif i == 40:
            vol = 22000
        else:
            vol = base + int(np.sin(i) * 300)

        trips.append(vol)
        revenues.append(vol * 25.0)
        distances.append(3.2)

    return pd.DataFrame(
        {
            "trip_date": dates,
            "total_trips": trips,
            "total_revenue": revenues,
            "avg_distance": distances,
            "avg_fare_per_trip": [25.0] * 60,
        }
    )


class TestStatisticalDetector:
    """Verify Day-of-Week adjusted Z-score and IQR detector."""

    def test_detects_drop_and_surge(self, synthetic_timeseries):
        detector = StatisticalAnomalyDetector(z_threshold=2.5)
        detector.fit(synthetic_timeseries)

        res = detector.detect(synthetic_timeseries)
        assert len(res) == len(synthetic_timeseries)

        # Day 20 should be flagged as DROP
        day_20 = res.iloc[20]
        assert day_20["is_anomaly"] is True or day_20["is_anomaly"] == 1
        assert day_20["anomaly_type"] == "DROP"
        assert day_20["z_score"] < -2.5
        assert day_20["severity_score"] > 0.0

        # Day 40 should be flagged as SURGE
        day_40 = res.iloc[40]
        assert day_40["is_anomaly"] is True or day_40["is_anomaly"] == 1
        assert day_40["anomaly_type"] == "SURGE"
        assert day_40["z_score"] > 2.5

        # Normal day (Day 5) should be NORMAL
        day_5 = res.iloc[5]
        assert day_5["is_anomaly"] is False or day_5["is_anomaly"] == 0
        assert day_5["anomaly_type"] == "NORMAL"
        assert day_5["severity_score"] == 0.0


class TestResidualDetector:
    """Verify forecast confidence bound breach detector."""

    def test_residual_band_breach(self):
        detector = ForecastResidualAnomalyDetector()

        actual_df = pd.DataFrame(
            {
                "trip_date": ["2024-01-01", "2024-01-02", "2024-01-03"],
                "total_trips": [10000, 4000, 16000],  # Normal, Drop, Surge
            }
        )

        forecast_df = pd.DataFrame(
            {
                "trip_date": ["2024-01-01", "2024-01-02", "2024-01-03"],
                "predicted_trips": [10000, 10000, 10000],
                "lower_bound": [8000, 8000, 8000],
                "upper_bound": [12000, 12000, 12000],
            }
        )

        res = detector.detect(actual_df, forecast_df=forecast_df)
        assert len(res) == 3

        # Row 0: In-bounds
        assert res.iloc[0]["is_anomaly"] == False  # noqa: E712
        assert res.iloc[0]["anomaly_type"] == "NORMAL"

        # Row 1: Drop breach (4000 < 8000)
        assert res.iloc[1]["is_anomaly"] == True  # noqa: E712
        assert res.iloc[1]["anomaly_type"] == "DROP"
        assert res.iloc[1]["residual"] == -6000.0
        assert res.iloc[1]["pct_deviation"] == -60.0
        assert res.iloc[1]["severity_score"] > 0.0

        # Row 2: Surge breach (16000 > 12000)
        assert res.iloc[2]["is_anomaly"] == True  # noqa: E712
        assert res.iloc[2]["anomaly_type"] == "SURGE"
        assert res.iloc[2]["residual"] == 6000.0


class TestIsolationForestDetector:
    """Verify multivariate anomaly isolation."""

    def test_multivariate_meter_glitch(self, synthetic_timeseries):
        data = synthetic_timeseries.copy()

        # Invalidate revenue on day 25 while keeping trip volume normal
        # Normal volume = 10,000 trips, but revenue collapses to $100 ($0.01/trip)
        data.loc[25, "total_revenue"] = 100.0
        data.loc[25, "avg_fare_per_trip"] = 0.01

        detector = IsolationForestAnomalyDetector(contamination=0.08, random_state=42)
        detector.fit(data)

        res = detector.detect(data)
        assert len(res) == len(data)

        # Day 25 must be detected as an anomaly
        day_25 = res.iloc[25]
        assert day_25["is_anomaly"] == True  # noqa: E712
        assert day_25["severity_score"] > 0.0


class TestEnsembleAnomalyDetector:
    """Verify voting consensus and severity aggregation."""

    def test_ensemble_consensus_voting(self, synthetic_timeseries):
        forecaster = BaselineForecaster()
        forecaster.fit(synthetic_timeseries)

        ensemble = EnsembleAnomalyDetector(forecaster=forecaster, min_votes=2)
        ensemble.fit(synthetic_timeseries)

        res = ensemble.detect(synthetic_timeseries)
        assert len(res) == len(synthetic_timeseries)
        assert set(res.columns).issuperset(
            {
                "trip_date",
                "actual_trips",
                "expected_trips",
                "is_anomaly",
                "anomaly_type",
                "severity_score",
                "detector_votes",
            }
        )

        # Day 20 (severe drop) should achieve consensus (>= 2 votes)
        day_20 = res.iloc[20]
        assert day_20["is_anomaly"] == True  # noqa: E712
        assert day_20["anomaly_type"] == "DROP"
        assert day_20["detector_votes"] >= 2
        assert day_20["severity_score"] > 0.3

        # Day 40 (severe surge) should achieve consensus
        day_40 = res.iloc[40]
        assert day_40["is_anomaly"] == True  # noqa: E712
        assert day_40["anomaly_type"] == "SURGE"
        assert day_40["detector_votes"] >= 2

        # Filtered helper
        flagged = ensemble.get_flagged_anomalies(synthetic_timeseries)
        assert len(flagged) >= 2
        assert flagged["severity_score"].is_monotonic_decreasing
