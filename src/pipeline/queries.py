"""
Analytical queries module for querying daily totals, breakdowns, baselines, and RCA metrics.

Why a dedicated queries module:
- Separates database query logic from API route handlers and ML models.
- Parameterized queries prevent SQL injection.
- Returns clean pandas DataFrames with consistent date indexing and types.
- Powers Phase 3 (Forecasting), Phase 4 (Anomaly Detection), Phase 5 (RCA), and Phase 6 (FastAPI).
"""

import logging
from datetime import timedelta

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


def fetch_daily_totals(
    engine: Engine,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Fetch citywide daily trip totals and overall KPIs.

    Args:
        engine: SQLAlchemy engine.
        start_date: Optional filter 'YYYY-MM-DD'.
        end_date: Optional filter 'YYYY-MM-DD'.

    Returns:
        DataFrame with columns: trip_date, total_trips, total_revenue,
        avg_fare_per_trip, avg_distance, avg_tip_pct, active_boroughs.
    """
    conditions = []
    params: dict = {}

    if start_date:
        conditions.append("trip_date >= :start_date")
        params["start_date"] = str(start_date)
    if end_date:
        conditions.append("trip_date <= :end_date")
        params["end_date"] = str(end_date)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = text(f"""
        SELECT
            trip_date,
            total_trips,
            total_revenue,
            avg_fare_per_trip,
            avg_distance,
            avg_tip_pct,
            active_boroughs
        FROM vw_daily_taxi_totals
        {where_clause}
        ORDER BY trip_date ASC
    """)

    with engine.connect() as conn:
        df = pd.read_sql_query(query, conn, params=params)

    if not df.empty:
        df["trip_date"] = pd.to_datetime(df["trip_date"])
    return df


def fetch_baseline_metrics(
    engine: Engine,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Fetch daily metrics along with trailing 7d/28d rolling averages and WoW lags.

    Args:
        engine: SQLAlchemy engine.
        start_date: Optional filter 'YYYY-MM-DD'.
        end_date: Optional filter 'YYYY-MM-DD'.

    Returns:
        DataFrame with columns: trip_date, total_trips, total_revenue,
        rolling_7d_avg_trips, rolling_28d_avg_trips, prior_week_same_day_trips,
        wow_trip_diff, wow_trip_growth_pct, rolling_7d_avg_revenue,
        prior_week_same_day_revenue, wow_revenue_diff.
    """
    conditions = []
    params: dict = {}

    if start_date:
        conditions.append("trip_date >= :start_date")
        params["start_date"] = str(start_date)
    if end_date:
        conditions.append("trip_date <= :end_date")
        params["end_date"] = str(end_date)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = text(f"""
        SELECT
            trip_date,
            total_trips,
            total_revenue,
            rolling_7d_avg_trips,
            rolling_28d_avg_trips,
            prior_week_same_day_trips,
            wow_trip_diff,
            wow_trip_growth_pct,
            rolling_7d_avg_revenue,
            prior_week_same_day_revenue,
            wow_revenue_diff
        FROM vw_daily_baseline_metrics
        {where_clause}
        ORDER BY trip_date ASC
    """)

    with engine.connect() as conn:
        df = pd.read_sql_query(query, conn, params=params)

    if not df.empty:
        df["trip_date"] = pd.to_datetime(df["trip_date"])
    return df


def fetch_borough_breakdown(
    engine: Engine,
    trip_date: str | None = None,
) -> pd.DataFrame:
    """Fetch daily borough breakdown and trip/revenue share percentages."""
    query_str = """
        SELECT
            trip_date,
            pickup_borough,
            borough_trips,
            borough_revenue,
            avg_fare,
            avg_distance,
            trip_share_pct,
            revenue_share_pct
        FROM vw_daily_borough_breakdown
    """
    params: dict = {}
    if trip_date:
        query_str += " WHERE trip_date = :trip_date"
        params["trip_date"] = str(trip_date)
    query_str += " ORDER BY trip_date ASC, borough_trips DESC"

    with engine.connect() as conn:
        df = pd.read_sql_query(text(query_str), conn, params=params)

    if not df.empty:
        df["trip_date"] = pd.to_datetime(df["trip_date"])
    return df


def fetch_payment_breakdown(
    engine: Engine,
    trip_date: str | None = None,
) -> pd.DataFrame:
    """Fetch daily payment type breakdown with human-readable labels."""
    query_str = """
        SELECT
            trip_date,
            payment_type,
            payment_type_name,
            payment_trips,
            payment_revenue,
            avg_tip_pct,
            trip_share_pct,
            revenue_share_pct
        FROM vw_daily_payment_breakdown
    """
    params: dict = {}
    if trip_date:
        query_str += " WHERE trip_date = :trip_date"
        params["trip_date"] = str(trip_date)
    query_str += " ORDER BY trip_date ASC, payment_trips DESC"

    with engine.connect() as conn:
        df = pd.read_sql_query(text(query_str), conn, params=params)

    if not df.empty:
        df["trip_date"] = pd.to_datetime(df["trip_date"])
    return df


def fetch_vendor_breakdown(
    engine: Engine,
    trip_date: str | None = None,
) -> pd.DataFrame:
    """Fetch daily vendor breakdown with company names."""
    query_str = """
        SELECT
            trip_date,
            vendor_id,
            vendor_name,
            vendor_trips,
            vendor_revenue,
            trip_share_pct,
            revenue_share_pct
        FROM vw_daily_vendor_breakdown
    """
    params: dict = {}
    if trip_date:
        query_str += " WHERE trip_date = :trip_date"
        params["trip_date"] = str(trip_date)
    query_str += " ORDER BY trip_date ASC, vendor_trips DESC"

    with engine.connect() as conn:
        df = pd.read_sql_query(text(query_str), conn, params=params)

    if not df.empty:
        df["trip_date"] = pd.to_datetime(df["trip_date"])
    return df


def fetch_segment_contributions(
    engine: Engine,
    trip_date: str,
    dimension_type: str | None = None,
) -> pd.DataFrame:
    """Fetch normalized segment contributions across dimensions for a given date.

    Args:
        engine: SQLAlchemy engine.
        trip_date: Target date 'YYYY-MM-DD'.
        dimension_type: Optional filter ('borough', 'payment_type', 'vendor').
    """
    query_str = """
        SELECT
            trip_date,
            dimension_type,
            segment_name,
            segment_trips,
            segment_revenue,
            city_trips,
            trip_share_pct
        FROM vw_segment_daily_contribution
        WHERE trip_date = :trip_date
    """
    params: dict = {"trip_date": str(trip_date)}
    if dimension_type:
        query_str += " AND dimension_type = :dimension_type"
        params["dimension_type"] = dimension_type
    query_str += " ORDER BY dimension_type ASC, segment_trips DESC"

    with engine.connect() as conn:
        df = pd.read_sql_query(text(query_str), conn, params=params)

    if not df.empty:
        df["trip_date"] = pd.to_datetime(df["trip_date"])
    return df


def compute_wow_segment_deltas(
    engine: Engine,
    target_date: str,
) -> pd.DataFrame:
    """Compute Week-over-Week changes per segment (target date vs 7 days prior).

    This provides the mathematical input for Root-Cause Analysis (RCA):
    - Segment delta = (Current trips) - (Prior week trips)
    - Citywide delta = (Current city trips) - (Prior week city trips)
    - Drop contribution % = Segment delta / Citywide delta * 100%

    Args:
        engine: SQLAlchemy engine.
        target_date: Target anomaly date as 'YYYY-MM-DD'.

    Returns:
        DataFrame containing segment changes and percentage contribution.
    """
    dt_target = pd.to_datetime(target_date).date()
    dt_prior = dt_target - timedelta(days=7)

    target_str = str(dt_target)
    prior_str = str(dt_prior)

    df_curr = fetch_segment_contributions(engine, trip_date=target_str)
    df_prior = fetch_segment_contributions(engine, trip_date=prior_str)

    if df_curr.empty or df_prior.empty:
        logger.warning(
            "Insufficient data to compute WoW delta: curr_empty=%s, prior_empty=%s",
            df_curr.empty,
            df_prior.empty,
        )
        return pd.DataFrame()

    merged = pd.merge(
        df_curr,
        df_prior,
        on=["dimension_type", "segment_name"],
        suffixes=("_curr", "_prior"),
        how="outer",
    )

    merged["segment_trips_curr"] = merged["segment_trips_curr"].fillna(0)
    merged["segment_trips_prior"] = merged["segment_trips_prior"].fillna(0)
    merged["trip_diff"] = merged["segment_trips_curr"] - merged["segment_trips_prior"]

    merged["growth_pct"] = (
        (merged["trip_diff"] / merged["segment_trips_prior"].replace(0, pd.NA) * 100.0)
        .round(2)
        .fillna(0.0)
    )

    # Citywide delta per dimension
    city_curr = df_curr["city_trips"].iloc[0] if not df_curr.empty else 0
    city_prior = df_prior["city_trips"].iloc[0] if not df_prior.empty else 0
    city_diff = city_curr - city_prior

    merged["city_diff"] = city_diff
    if city_diff != 0:
        merged["drop_contribution_pct"] = (merged["trip_diff"] / city_diff * 100.0).round(2)
    else:
        merged["drop_contribution_pct"] = 0.0

    return merged.sort_values(
        by=["dimension_type", "trip_diff"],
        ascending=[True, True],
    ).reset_index(drop=True)
