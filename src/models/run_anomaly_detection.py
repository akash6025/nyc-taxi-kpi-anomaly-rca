"""
Orchestrator script for running the Anomaly Detection Pipeline.

Usage:
    python src/models/run_anomaly_detection.py
    python src/models/run_anomaly_detection.py --target-date 2025-01-15
    python src/models/run_anomaly_detection.py --model lightgbm
"""

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.models.anomaly_detector import EnsembleAnomalyDetector
from src.models.baseline_forecaster import BaselineForecaster
from src.models.lightgbm_forecaster import LightGBMForecaster
from src.models.train import load_data_from_db_or_sample
from src.pipeline.config import DATA_PROCESSED_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def run_pipeline(
    model_type: str = "baseline",
    target_date: str | None = None,
    min_votes: int = 2,
    save_output: bool = True,
) -> pd.DataFrame:
    """Execute end-to-end forecasting and anomaly detection."""
    logger.info("Loading daily KPI dataset...")
    df = load_data_from_db_or_sample()

    logger.info("Initializing and fitting %s forecaster...", model_type.upper())
    forecaster = (
        LightGBMForecaster() if model_type == "lightgbm" else BaselineForecaster()
    )

    forecaster.fit(df)
    forecast_df = forecaster.predict(df)

    logger.info("Fitting Ensemble Anomaly Detector (min_votes=%d)...", min_votes)
    ensemble = EnsembleAnomalyDetector(forecaster=forecaster, min_votes=min_votes)
    ensemble.fit(df)

    logger.info("Executing multi-detector anomaly scan...")
    anomalies_df = ensemble.detect(df, forecast_df=forecast_df)

    flagged = anomalies_df[anomalies_df["is_anomaly"]].sort_values(
        "severity_score", ascending=False
    )
    logger.info(
        "Scan complete: Found %d anomalous days out of %d total days.", len(flagged), len(df)
    )

    if target_date:
        target_dt = pd.to_datetime(target_date)
        match = anomalies_df[anomalies_df["trip_date"] == target_dt]
        if not match.empty:
            row = match.iloc[0]
            print("\n" + "=" * 60)
            print(f"       ANOMALY STATUS FOR {target_date}")
            print("=" * 60)
            print(
                f"Status:       {'ANOMALOUS (' + row['anomaly_type'] + ')' if row['is_anomaly'] else 'NORMAL'}"
            )
            print(f"Actual Trips: {row['actual_trips']:,.0f}")
            print(f"Expected:     {row['expected_trips']:,.0f}")
            print(f"Residual:     {row['residual']:+,.0f} ({row['pct_deviation']:+.2f}%)")
            print(f"Severity:     {row['severity_score']:.2f}")
            print(
                f"Votes:        {row['detector_votes']} / 3 (Stat: {row['flagged_by_statistical']}, Res: {row['flagged_by_residual']}, Iso: {row['flagged_by_isolation_forest']})"
            )
            print("=" * 60 + "\n")
        else:
            logger.warning("Target date %s not found in historical data range.", target_date)

    if save_output:
        DATA_PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        out_csv = DATA_PROCESSED_DIR / "detected_anomalies.csv"
        flagged.to_csv(out_csv, index=False)
        logger.info("Saved flagged anomalies to %s", out_csv)

    return flagged


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the NYC Taxi KPI Anomaly Detection Pipeline."
    )
    parser.add_argument(
        "--model", type=str, default="baseline", choices=["baseline", "lightgbm", "prophet"]
    )
    parser.add_argument(
        "--target-date", type=str, default=None, help="Inspect specific date YYYY-MM-DD"
    )
    parser.add_argument("--min-votes", type=int, default=2, help="Minimum votes required (1-3)")
    args = parser.parse_args()

    flagged = run_pipeline(
        model_type=args.model,
        target_date=args.target_date,
        min_votes=args.min_votes,
    )

    print("\n" + "=" * 75)
    print("           FLAGGED DEMAND ANOMALIES (TOP 10 BY SEVERITY)")
    print("=" * 75)
    cols = [
        "trip_date",
        "actual_trips",
        "expected_trips",
        "residual",
        "pct_deviation",
        "anomaly_type",
        "severity_score",
        "detector_votes",
    ]
    print(flagged[cols].head(10).to_string(index=False))
    print("=" * 75 + "\n")


if __name__ == "__main__":
    main()
