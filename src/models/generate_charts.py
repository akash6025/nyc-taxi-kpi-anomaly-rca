"""
Generate README charts and real-data forecasting benchmarks.

Evaluates Baseline, LightGBM, and Prophet strictly on real NYC TLC daily totals
(Jan-Mar 2024 train, Apr 2024 test) and exports matplotlib figures to docs/images/.
"""

import json
import logging
import sys
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.models.baseline_forecaster import BaselineForecaster
from src.models.evaluate import evaluate_forecast, temporal_train_test_split
from src.models.features import create_forecasting_features
from src.models.lightgbm_forecaster import LightGBMForecaster
from src.models.prophet_forecaster import ProphetForecaster
from src.pipeline.config import DATA_PROCESSED_DIR, PROJECT_ROOT

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def compute_coverage(y_true: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> float:
    """Calculate the percentage of actual values falling inside [lower, upper]."""
    inside = (y_true >= lower) & (y_true <= upper)
    return round(float(np.mean(inside) * 100.0), 1)


def main() -> None:
    """Run real-data benchmarks and save forecast + anomaly/RCA charts."""
    totals_path = DATA_PROCESSED_DIR / "daily_totals.csv"
    anomalies_path = DATA_PROCESSED_DIR / "detected_anomalies.csv"
    rca_path = DATA_PROCESSED_DIR / "rca_reports" / "rca_incident_2024-02-13.json"

    df = pd.read_csv(totals_path)
    df["trip_date"] = pd.to_datetime(df["trip_date"])
    df = df.sort_values("trip_date").reset_index(drop=True)

    train_df, test_df = temporal_train_test_split(df, split_date="2024-04-01")
    logger.info(
        "Real-data split: %d train days (%s..%s), %d test days (%s..%s)",
        len(train_df),
        train_df["trip_date"].min().date(),
        train_df["trip_date"].max().date(),
        len(test_df),
        test_df["trip_date"].min().date(),
        test_df["trip_date"].max().date(),
    )

    predictions: dict[str, pd.DataFrame] = {}
    metrics_rows: list[dict] = []

    # 1. Baseline
    baseline = BaselineForecaster(confidence_level=0.95).fit(train_df)
    pred_base = baseline.predict(test_df)
    predictions["Baseline"] = pred_base
    m_base = evaluate_forecast(test_df["total_trips"], pred_base["predicted_trips"])
    m_base["coverage_95"] = compute_coverage(
        test_df["total_trips"].to_numpy(),
        pred_base["lower_bound"].to_numpy(),
        pred_base["upper_bound"].to_numpy(),
    )
    metrics_rows.append({"model": "Seasonal Naive (DoW)", **m_base})

    # 2. LightGBM
    combined = pd.concat([train_df, test_df], ignore_index=True)
    featured = create_forecasting_features(combined, target_col="total_trips", drop_na=False)
    feat_train, feat_test = temporal_train_test_split(featured, split_date="2024-04-01")
    feat_train = feat_train.dropna().reset_index(drop=True)
    lgbm = LightGBMForecaster(confidence_level=0.95).fit(feat_train)
    pred_lgb = lgbm.predict(feat_test)
    predictions["LightGBM"] = pred_lgb
    m_lgb = evaluate_forecast(test_df["total_trips"], pred_lgb["predicted_trips"])
    m_lgb["coverage_95"] = compute_coverage(
        test_df["total_trips"].to_numpy(),
        pred_lgb["lower_bound"].to_numpy(),
        pred_lgb["upper_bound"].to_numpy(),
    )
    metrics_rows.append({"model": "LightGBM", **m_lgb})

    # 3. Prophet
    prophet = ProphetForecaster(confidence_level=0.95).fit(train_df)
    pred_prop = prophet.predict(test_df)
    predictions["Prophet"] = pred_prop
    m_prop = evaluate_forecast(test_df["total_trips"], pred_prop["predicted_trips"])
    m_prop["coverage_95"] = compute_coverage(
        test_df["total_trips"].to_numpy(),
        pred_prop["lower_bound"].to_numpy(),
        pred_prop["upper_bound"].to_numpy(),
    )
    metrics_rows.append({"model": "Prophet", **m_prop})

    leaderboard = pd.DataFrame(metrics_rows).sort_values("wape").reset_index(drop=True)
    print("\n=== REAL DATA BENCHMARK (Train: Jan-Mar 2024 | Test: Apr 2024) ===")
    print(leaderboard.to_string(index=False))

    images_dir = PROJECT_ROOT / "docs" / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    # Chart 1: Forecast comparison on real April 2024 holdout
    plt.style.use("seaborn-v0_8-whitegrid")
    fig, ax = plt.subplots(figsize=(11, 4.8), dpi=150)

    context_df = train_df.tail(21)
    ax.plot(
        context_df["trip_date"],
        context_df["total_trips"] / 1000,
        color="#64748b",
        linewidth=1.6,
        label="Recent History (Mar 2024)",
    )
    ax.plot(
        test_df["trip_date"],
        test_df["total_trips"] / 1000,
        color="#0f172a",
        linewidth=2.3,
        marker="o",
        markersize=3.5,
        label="Actual Trips (Apr 2024)",
    )
    ax.plot(
        test_df["trip_date"],
        pred_lgb["predicted_trips"] / 1000,
        color="#2563eb",
        linewidth=2.0,
        linestyle="--",
        label=f"LightGBM (WAPE {m_lgb['wape']:.2f}%)",
    )
    ax.fill_between(
        test_df["trip_date"],
        pred_lgb["lower_bound"] / 1000,
        pred_lgb["upper_bound"] / 1000,
        color="#3b82f6",
        alpha=0.14,
        label="LightGBM 95% PI",
    )
    ax.plot(
        test_df["trip_date"],
        pred_base["predicted_trips"] / 1000,
        color="#16a34a",
        linewidth=1.6,
        linestyle=":",
        label=f"Seasonal Naive (WAPE {m_base['wape']:.2f}%)",
    )
    ax.axvline(pd.to_datetime("2024-04-01"), color="#ef4444", linestyle="-.", linewidth=1.1)
    ax.set_title("NYC Yellow Taxi Daily Demand Forecast vs. Actuals (Real Apr 2024 Test Holdout)")
    ax.set_ylabel("Daily Trips (Thousands)")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.legend(loc="upper left", fontsize=8.5, frameon=True)
    fig.tight_layout()
    fig.savefig(images_dir / "forecast_comparison.png")
    plt.close(fig)

    # Chart 2: Real anomalies + Feb 13, 2024 Winter Storm RCA breakdown
    anom_df = pd.read_csv(anomalies_path)
    anom_df["trip_date"] = pd.to_datetime(anom_df["trip_date"])
    flagged = anom_df[anom_df["is_anomaly"]].copy()

    with open(rca_path, encoding="utf-8") as f:
        rca_data = json.load(f)

    borough_drivers = rca_data["top_drivers_by_dimension"]["borough"][:4]
    b_names = [d["segment_name"] for d in borough_drivers][::-1]
    b_deltas = [d["trip_delta"] / 1000 for d in borough_drivers][::-1]
    b_shares = [d["contribution_pct"] for d in borough_drivers][::-1]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=150)

    ax1.plot(
        df["trip_date"],
        df["total_trips"] / 1000,
        color="#334155",
        linewidth=1.5,
        label="Actual Daily Trips",
    )
    drops = flagged[flagged["anomaly_type"] == "DROP"]
    surges = flagged[flagged["anomaly_type"] == "SURGE"]
    ax1.scatter(
        drops["trip_date"],
        drops["actual_trips"] / 1000,
        color="#dc2626",
        s=65,
        zorder=5,
        label="Flagged DROP",
    )
    ax1.scatter(
        surges["trip_date"],
        surges["actual_trips"] / 1000,
        color="#ea580c",
        s=65,
        marker="^",
        zorder=5,
        label="Flagged SURGE",
    )
    storm_row = drops[drops["trip_date"] == pd.to_datetime("2024-02-13")]
    if not storm_row.empty:
        ax1.annotate(
            "Feb 13 Storm\n(-33.7%, 3/3 votes)",
            xy=(pd.to_datetime("2024-02-13"), storm_row["actual_trips"].iloc[0] / 1000),
            xytext=(pd.to_datetime("2024-02-22"), 58),
            arrowprops={"arrowstyle": "->", "color": "#dc2626"},
            fontsize=8.5,
            color="#991b1b",
            fontweight="bold",
        )
    ax1.set_title("Detected Anomalies on Real NYC Data (Jan-Apr 2024)")
    ax1.set_ylabel("Daily Trips (Thousands)")
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax1.legend(loc="lower right", fontsize=8.5, frameon=True)

    bars = ax2.barh(b_names, b_deltas, color="#dc2626", alpha=0.85)
    for bar, share in zip(bars, b_shares, strict=False):
        ax2.text(
            bar.get_width() - 0.5,
            bar.get_y() + bar.get_height() / 2,
            f"{share:.1f}%",
            va="center",
            ha="right",
            color="#0f172a",
            fontsize=8.5,
            fontweight="bold",
        )
    ax2.axvline(0, color="#0f172a", linewidth=0.9)
    ax2.set_title("Root-Cause Breakdown: Feb 13, 2024 (-29,754 Trips)")
    ax2.set_xlabel("Trip Delta vs. 4-Week Same-Weekday Baseline (Thousands)")
    ax2.set_xlim(min(b_deltas) * 1.28, 2)

    fig.tight_layout()
    fig.savefig(images_dir / "anomaly_rca_storm.png")
    plt.close(fig)
    logger.info("Saved charts to %s", images_dir)


if __name__ == "__main__":
    main()
