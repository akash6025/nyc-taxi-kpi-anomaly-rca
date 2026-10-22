"""
Aggregate cleaned trip records into the fact table grain:
one row per (date, pickup_borough, payment_type, vendor_id).

Why aggregate before loading to Postgres:
- Raw data has millions of rows per month (~3M for yellow taxi).
- We only need daily aggregates for forecasting and anomaly detection.
- Aggregating in pandas (in memory) then inserting ~1000 rows per month
  into Postgres is much faster than loading millions of rows.

The fact table stores:
  - trip_count: number of trips
  - total_revenue: sum of total_amount
  - avg_fare: mean of fare_amount
  - avg_distance: mean of trip_distance
  - avg_tip_pct: mean of (tip_amount / fare_amount) for credit card trips ONLY
    (tip data is unreliable for other payment types per TLC dictionary)
"""

import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


def load_zone_lookup(zone_csv_path: Path) -> pd.DataFrame:
    """Load the taxi zone lookup CSV and return LocationID -> Borough mapping.

    Why: The raw data has PULocationID (an integer zone code). We join to
    the zone lookup to get the borough name for our aggregation.
    """
    zones = pd.read_csv(zone_csv_path)
    # Keep only LocationID and Borough; drop Zone and service_zone
    zones = zones[["LocationID", "Borough"]].copy()
    # Normalize borough names
    zones["Borough"] = zones["Borough"].str.strip()
    # Handle special cases
    zones.loc[zones["Borough"] == "EWR", "Borough"] = "EWR"
    zones.loc[zones["Borough"] == "N/A", "Borough"] = "Unknown"
    logger.info(
        "Loaded zone lookup: %d zones, %d unique boroughs", len(zones), zones["Borough"].nunique()
    )
    return zones


def aggregate_to_daily(
    df: pd.DataFrame,
    zone_lookup: pd.DataFrame,
) -> pd.DataFrame:
    """Aggregate cleaned trip records to daily grain by borough, payment type, vendor.

    Args:
        df: Cleaned trip records with columns from the TLC schema.
        zone_lookup: DataFrame with LocationID and Borough columns.

    Returns:
        DataFrame with one row per (trip_date, pickup_borough, payment_type, vendor_id).
    """
    logger.info("Aggregating %d cleaned rows to daily grain...", len(df))

    # 1. Extract the date from pickup datetime
    df["trip_date"] = df["tpep_pickup_datetime"].dt.date

    # 2. Join pickup zone -> borough
    df = df.merge(
        zone_lookup,
        left_on="PULocationID",
        right_on="LocationID",
        how="left",
    )
    df = df.rename(columns={"Borough": "pickup_borough"})

    # Fill missing borough (zones not in lookup) with 'Unknown'
    df["pickup_borough"] = df["pickup_borough"].fillna("Unknown")

    # 3. Cast payment_type and VendorID to int (they may be float due to nulls)
    df["payment_type"] = df["payment_type"].fillna(5).astype(int)  # 5 = Unknown
    df["VendorID"] = df["VendorID"].astype(int)

    # 4. Compute tip percentage for credit card trips
    # tip_amount is NaN for non-credit-card (set in cleaning step)
    # We compute tip_pct here so we can average it correctly in groupby
    df["tip_pct"] = df["tip_amount"] / df["fare_amount"] * 100
    # Cap tip_pct at 100% to avoid outliers from data errors
    df.loc[df["tip_pct"] > 100, "tip_pct"] = float("nan")

    # 5. Group by (date, borough, payment_type, vendor)
    grouped = df.groupby(
        ["trip_date", "pickup_borough", "payment_type", "VendorID"],
        as_index=False,
    ).agg(
        trip_count=("fare_amount", "count"),
        total_revenue=("total_amount", "sum"),
        avg_fare=("fare_amount", "mean"),
        avg_distance=("trip_distance", "mean"),
        avg_tip_pct=("tip_pct", "mean"),  # NaN for non-credit-card groups
    )

    # Rename VendorID to vendor_id for consistency with DB schema
    grouped = grouped.rename(columns={"VendorID": "vendor_id"})

    # Round numeric columns for readability
    grouped["total_revenue"] = grouped["total_revenue"].round(2)
    grouped["avg_fare"] = grouped["avg_fare"].round(2)
    grouped["avg_distance"] = grouped["avg_distance"].round(2)
    grouped["avg_tip_pct"] = grouped["avg_tip_pct"].round(2)

    logger.info(
        "Aggregation complete: %d rows -> %d aggregated rows",
        len(df),
        len(grouped),
    )
    return grouped
