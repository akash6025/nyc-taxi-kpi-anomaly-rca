"""
Clean raw trip records by applying documented rules.

Why each rule exists:
- Timestamps outside the file's month: TLC files sometimes contain stale records
  from other months (data entry errors or store-and-forward delays).
- Negative or zero fares: Invalid transactions, possibly cancelled trips.
- Impossible distances: Trips > 200 miles are implausible within NYC.
- Impossible durations: Zero or negative durations are data errors.
  Trips > 6 hours are extremely unlikely for yellow taxis.
- Missing zone IDs: We need pickup zone to join to borough. Missing = unusable.
- Tip handling: Per TLC data dictionary, tip_amount is only recorded for credit
  card payments. For non-credit-card payments, we set tip_amount to NaN (not zero)
  so downstream aggregation can correctly compute average tip percentage as
  "average tip % among credit card trips only."

Each rule logs the count of rows dropped so we can audit data quality.
"""

import logging
from dataclasses import dataclass

import pandas as pd

from src.pipeline.config import (
    MAX_FARE_AMOUNT,
    MAX_TRIP_DISTANCE_MILES,
    MAX_TRIP_DURATION_HOURS,
    MIN_FARE_AMOUNT,
)

logger = logging.getLogger(__name__)


@dataclass
class CleaningReport:
    """Tracks how many rows each cleaning rule removes.

    Why a dataclass: Makes it easy to log, test, and serialize the report.
    """

    input_rows: int = 0
    output_rows: int = 0
    dropped_outside_month: int = 0
    dropped_negative_fare: int = 0
    dropped_high_fare: int = 0
    dropped_impossible_distance: int = 0
    dropped_zero_negative_duration: int = 0
    dropped_long_duration: int = 0
    dropped_missing_pickup_zone: int = 0
    dropped_missing_vendor: int = 0
    tips_set_to_nan_for_non_credit: int = 0

    def summary(self) -> dict[str, int]:
        """Return all fields as a dict for logging and testing."""
        return {k: v for k, v in self.__dict__.items() if isinstance(v, int)}


def clean_month(
    df: pd.DataFrame,
    expected_year: int,
    expected_month: int,
) -> tuple[pd.DataFrame, CleaningReport]:
    """Apply all cleaning rules to a single month of raw trip data.

    Args:
        df: Raw trip records for one month.
        expected_year: The year this file is supposed to contain.
        expected_month: The month (1-12) this file is supposed to contain.

    Returns:
        Cleaned DataFrame and a CleaningReport with drop counts.
    """
    report = CleaningReport(input_rows=len(df))
    logger.info("Cleaning %d rows for %04d-%02d", len(df), expected_year, expected_month)

    # --- Standardize column names ---
    # Some older files use different casing; normalize to what we expect
    df.columns = df.columns.str.strip()

    # --- 1. Drop rows with pickup datetime outside the expected month ---
    pickup_col = "tpep_pickup_datetime"
    df[pickup_col] = pd.to_datetime(df[pickup_col], errors="coerce")
    before = len(df)
    df = df[
        (df[pickup_col].dt.year == expected_year) & (df[pickup_col].dt.month == expected_month)
    ].copy()
    report.dropped_outside_month = before - len(df)
    if report.dropped_outside_month > 0:
        logger.info(
            "  Dropped %d rows: pickup outside %04d-%02d",
            report.dropped_outside_month,
            expected_year,
            expected_month,
        )

    # --- 2. Drop negative or zero fares ---
    before = len(df)
    df = df[df["fare_amount"] >= MIN_FARE_AMOUNT].copy()
    report.dropped_negative_fare = before - len(df)
    if report.dropped_negative_fare > 0:
        logger.info(
            "  Dropped %d rows: fare < %.2f", report.dropped_negative_fare, MIN_FARE_AMOUNT
        )

    # --- 3. Drop unreasonably high fares ---
    before = len(df)
    df = df[df["fare_amount"] <= MAX_FARE_AMOUNT].copy()
    report.dropped_high_fare = before - len(df)
    if report.dropped_high_fare > 0:
        logger.info("  Dropped %d rows: fare > %.0f", report.dropped_high_fare, MAX_FARE_AMOUNT)

    # --- 4. Drop impossible distances ---
    before = len(df)
    df = df[(df["trip_distance"] >= 0) & (df["trip_distance"] <= MAX_TRIP_DISTANCE_MILES)].copy()
    report.dropped_impossible_distance = before - len(df)
    if report.dropped_impossible_distance > 0:
        logger.info(
            "  Dropped %d rows: distance outside [0, %.0f]",
            report.dropped_impossible_distance,
            MAX_TRIP_DISTANCE_MILES,
        )

    # --- 5. Drop zero or negative trip durations ---
    dropoff_col = "tpep_dropoff_datetime"
    df[dropoff_col] = pd.to_datetime(df[dropoff_col], errors="coerce")
    df["trip_duration_hours"] = (df[dropoff_col] - df[pickup_col]).dt.total_seconds() / 3600

    before = len(df)
    df = df[df["trip_duration_hours"] > 0].copy()
    report.dropped_zero_negative_duration = before - len(df)
    if report.dropped_zero_negative_duration > 0:
        logger.info("  Dropped %d rows: duration <= 0", report.dropped_zero_negative_duration)

    # --- 6. Drop unreasonably long durations ---
    before = len(df)
    df = df[df["trip_duration_hours"] <= MAX_TRIP_DURATION_HOURS].copy()
    report.dropped_long_duration = before - len(df)
    if report.dropped_long_duration > 0:
        logger.info(
            "  Dropped %d rows: duration > %.0f hours",
            report.dropped_long_duration,
            MAX_TRIP_DURATION_HOURS,
        )

    # --- 7. Drop missing pickup zone IDs ---
    before = len(df)
    df = df[df["PULocationID"].notna() & (df["PULocationID"] > 0)].copy()
    report.dropped_missing_pickup_zone = before - len(df)
    if report.dropped_missing_pickup_zone > 0:
        logger.info("  Dropped %d rows: missing PULocationID", report.dropped_missing_pickup_zone)

    # --- 8. Drop missing VendorID ---
    before = len(df)
    df = df[df["VendorID"].notna()].copy()
    report.dropped_missing_vendor = before - len(df)
    if report.dropped_missing_vendor > 0:
        logger.info("  Dropped %d rows: missing VendorID", report.dropped_missing_vendor)

    # --- 9. Handle tips for non-credit-card payments ---
    # Per TLC data dictionary: tip_amount is auto-populated for credit card only.
    # Cash tips are NOT included. payment_type=1 means credit card.
    # We set tip_amount to NaN for non-credit-card so avg tip % is computed
    # only over credit card trips (where tip data is reliable).
    non_credit_mask = df["payment_type"] != 1
    report.tips_set_to_nan_for_non_credit = int(non_credit_mask.sum())
    df.loc[non_credit_mask, "tip_amount"] = float("nan")
    logger.info(
        "  Set tip_amount to NaN for %d non-credit-card rows",
        report.tips_set_to_nan_for_non_credit,
    )

    # Drop the helper column
    df = df.drop(columns=["trip_duration_hours"])

    report.output_rows = len(df)
    drop_pct = 100 * (1 - report.output_rows / max(report.input_rows, 1))
    logger.info(
        "  Cleaning complete: %d -> %d rows (dropped %.1f%%)",
        report.input_rows,
        report.output_rows,
        drop_pct,
    )

    return df, report
