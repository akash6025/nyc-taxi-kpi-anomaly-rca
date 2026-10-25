"""
CLI tool for running Root-Cause Analysis on taxi demand anomalies.

Usage:
    python src/rca/run_rca.py --date 2024-09-19
    python src/rca/run_rca.py --latest
    python src/rca/run_rca.py --date 2024-09-19 --baseline prior_week
"""

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.pipeline.config import DATA_PROCESSED_DIR
from src.pipeline.db import get_engine
from src.rca.report import RCAReportGenerator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def generate_synthetic_segment_data() -> pd.DataFrame:
    """Generate realistic 18-month multi-borough, multi-payment segment data for offline CLI/tests."""
    from datetime import date, timedelta

    start_date = date(2024, 1, 1)
    end_date = date(2025, 6, 30)
    total_days = (end_date - start_date).days + 1
    dates = [start_date + timedelta(days=i) for i in range(total_days)]

    records = []
    boroughs = ["Manhattan", "Queens", "Brooklyn", "Bronx", "Staten Island"]
    b_shares = [0.70, 0.18, 0.09, 0.02, 0.01]

    payments = ["Credit Card", "Cash", "Dispute"]
    p_shares = [0.80, 0.19, 0.01]

    vendors = ["Creative Mobile Technologies", "Curb Mobility"]
    v_shares = [0.55, 0.45]

    for _i, d in enumerate(dates):
        d_str = d.strftime("%Y-%m-%d")
        dow = d.weekday()
        total_vol = 120000 if dow in (4, 5) else 100000

        # Inject a severe Manhattan drop on 2024-09-19 (index 49)
        if d_str == "2024-09-19":
            total_vol = 75000

        # Borough segments
        for b, s in zip(boroughs, b_shares, strict=False):
            # If anomaly date, Manhattan takes the entire hit
            if d_str == "2024-09-19" and b == "Manhattan":
                b_vol = int(total_vol * 0.60)
            else:
                b_vol = int(total_vol * s)

            records.append(
                {
                    "trip_date": d_str,
                    "dimension_type": "borough",
                    "segment_name": b,
                    "segment_trips": b_vol,
                    "segment_revenue": round(b_vol * 22.0, 2),
                }
            )

        # Payment segments
        for p, s in zip(payments, p_shares, strict=False):
            p_vol = int(total_vol * s)
            records.append(
                {
                    "trip_date": d_str,
                    "dimension_type": "payment_type",
                    "segment_name": p,
                    "segment_trips": p_vol,
                    "segment_revenue": round(p_vol * 22.0, 2),
                }
            )

        # Vendor segments
        for v, s in zip(vendors, v_shares, strict=False):
            v_vol = int(total_vol * s)
            records.append(
                {
                    "trip_date": d_str,
                    "dimension_type": "vendor",
                    "segment_name": v,
                    "segment_trips": v_vol,
                    "segment_revenue": round(v_vol * 22.0, 2),
                }
            )

    return pd.DataFrame(records)


def resolve_data_source():
    """Attempt connecting to DB; if unavailable, use synthetic segment dataset."""
    try:
        engine = get_engine()
        with engine.connect() as conn:
            from sqlalchemy import text

            res = conn.execute(text("SELECT COUNT(*) FROM daily_trips"))
            count = res.scalar()
            if count and count > 100:
                return engine
    except Exception as e:
        logger.info("Using local segment dataset (%s)", e)

    return generate_synthetic_segment_data()


def main():
    parser = argparse.ArgumentParser(description="Run Root-Cause Analysis on an anomaly date.")
    parser.add_argument("--date", type=str, default=None, help="Target anomaly date 'YYYY-MM-DD'")
    parser.add_argument(
        "--latest", action="store_true", help="Analyze most severe detected anomaly"
    )
    parser.add_argument(
        "--baseline", type=str, default="rolling_4w", choices=["rolling_4w", "prior_week"]
    )
    args = parser.parse_args()

    target_date = args.date
    severity = 0.85

    # If --latest, look at detected_anomalies.csv
    if args.latest or target_date is None:
        anom_file = DATA_PROCESSED_DIR / "detected_anomalies.csv"
        if anom_file.exists():
            df_anom = pd.read_csv(anom_file)
            if not df_anom.empty:
                top_row = df_anom.sort_values("severity_score", ascending=False).iloc[0]
                target_date = str(pd.to_datetime(top_row["trip_date"]).date())
                severity = float(top_row["severity_score"])
                logger.info(
                    "Selected top anomaly from file: %s (Severity: %.2f)", target_date, severity
                )

        if not target_date:
            target_date = "2024-09-19"
            logger.info("Defaulting to sample incident date: %s", target_date)

    data_source = resolve_data_source()
    generator = RCAReportGenerator()

    logger.info(
        "Running Root-Cause Attribution on %s (baseline: %s)...", target_date, args.baseline
    )
    report_data = generator.generate_report_data(
        data_source,
        target_date=target_date,
        baseline_type=args.baseline,
        severity_score=severity,
    )

    json_path, md_path = generator.save_report(report_data)
    logger.info("Saved JSON incident payload: %s", json_path)
    logger.info("Saved Markdown report: %s", md_path)

    # Print rendered report
    print("\n" + generator.render_markdown_report(report_data) + "\n")


if __name__ == "__main__":
    main()
