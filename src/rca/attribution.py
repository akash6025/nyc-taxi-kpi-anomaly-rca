"""
Root-Cause Analysis (RCA) Attribution Engine.

Calculates segment-level trip and revenue deltas, percentage drop contributions,
and relative segment declines across business dimensions (Borough, Payment Type, Vendor).

Mathematical Definitions:
For each segment i in dimension D:
- Delta_i = Actual_i - Baseline_i
- Total_Delta_D = Sum_i(Delta_i)
- Drop_Contribution_i = (Delta_i / Total_Delta_D) * 100%
- Relative_Decline_i = (Delta_i / Baseline_i) * 100%
"""

import logging
from datetime import timedelta

import numpy as np
import pandas as pd
from sqlalchemy.engine import Engine

from src.pipeline.queries import fetch_segment_contributions

logger = logging.getLogger(__name__)


def compute_segment_deltas(
    current_df: pd.DataFrame,
    baseline_df: pd.DataFrame,
) -> pd.DataFrame:
    """Compute mathematical drop attribution comparing target actuals to baseline.

    Args:
        current_df: Segment breakdown for the target anomaly date.
                    Must contain ['dimension_type', 'segment_name', 'segment_trips', 'segment_revenue'].
        baseline_df: Segment breakdown for the reference baseline period.

    Returns:
        DataFrame with delta metrics, contribution percentages, and relative declines.
    """
    if current_df.empty or baseline_df.empty:
        logger.warning("Empty DataFrame provided to compute_segment_deltas.")
        return pd.DataFrame()

    curr = current_df.copy()
    base = baseline_df.copy()

    # Aggregate if baseline contains multiple days (e.g. rolling 4-week mean)
    if "trip_date" in base.columns and base["trip_date"].nunique() > 1:
        base = base.groupby(["dimension_type", "segment_name"], as_index=False).agg(
            {"segment_trips": "mean", "segment_revenue": "mean"}
        )

    merged = pd.merge(
        curr[["dimension_type", "segment_name", "segment_trips", "segment_revenue"]],
        base[["dimension_type", "segment_name", "segment_trips", "segment_revenue"]],
        on=["dimension_type", "segment_name"],
        suffixes=("_actual", "_baseline"),
        how="outer",
    )

    merged["segment_trips_actual"] = merged["segment_trips_actual"].fillna(0.0)
    merged["segment_trips_baseline"] = merged["segment_trips_baseline"].fillna(0.0)
    merged["segment_revenue_actual"] = merged["segment_revenue_actual"].fillna(0.0)
    merged["segment_revenue_baseline"] = merged["segment_revenue_baseline"].fillna(0.0)

    # Trip and revenue differences
    merged["trip_delta"] = merged["segment_trips_actual"] - merged["segment_trips_baseline"]
    merged["revenue_delta"] = merged["segment_revenue_actual"] - merged["segment_revenue_baseline"]

    # Relative percentage decline
    merged["relative_decline_pct"] = (
        (merged["trip_delta"] / merged["segment_trips_baseline"].replace(0, np.nan) * 100.0)
        .round(2)
        .fillna(0.0)
    )

    # Calculate total dimensional delta to determine contribution percentages
    dim_totals = merged.groupby("dimension_type")["trip_delta"].transform("sum")
    merged["dimension_total_delta"] = dim_totals

    # Contribution % = (segment delta / total dimension delta) * 100
    # Note: If dimension_total_delta < 0 (a drop), segments with negative delta have positive contribution %
    merged["contribution_pct"] = np.where(
        dim_totals != 0,
        np.round((merged["trip_delta"] / dim_totals) * 100.0, 2),
        0.0,
    )

    # Absolute impact for sorting
    merged["absolute_impact"] = merged["trip_delta"].abs()

    return merged.sort_values(
        by=["dimension_type", "trip_delta"],
        ascending=[True, True],
    ).reset_index(drop=True)


def get_prior_week_baseline(
    engine: Engine | pd.DataFrame,
    target_date: str,
) -> pd.DataFrame:
    """Fetch segment breakdown for exactly 7 days prior to target date."""
    target_dt = pd.to_datetime(target_date).date()
    prior_dt = target_dt - timedelta(days=7)

    if isinstance(engine, Engine):
        return fetch_segment_contributions(engine, trip_date=str(prior_dt))
    else:
        # In-memory DataFrame mode
        df = engine.copy()
        df["trip_date"] = pd.to_datetime(df["trip_date"]).dt.date
        return df[df["trip_date"] == prior_dt].reset_index(drop=True)


def get_rolling_weekday_baseline(
    engine: Engine | pd.DataFrame,
    target_date: str,
    weeks: int = 4,
) -> pd.DataFrame:
    """Compute baseline as average of the same day-of-week over preceding N weeks.

    Why rolling N-week baseline is safer than single-day WoW:
    If the prior week's same day was also an anomaly (e.g., Labor Day holiday),
    WoW compares an anomaly against an anomaly. Rolling 4-week mean dampens
    single-day baseline contamination.
    """
    target_dt = pd.to_datetime(target_date).date()
    baseline_dates = [target_dt - timedelta(days=7 * w) for w in range(1, weeks + 1)]
    date_strs = [str(d) for d in baseline_dates]

    if isinstance(engine, Engine):
        frames = [fetch_segment_contributions(engine, trip_date=d) for d in date_strs]
        combined = pd.concat([f for f in frames if not f.empty], ignore_index=True)
    else:
        df = engine.copy()
        df["trip_date"] = pd.to_datetime(df["trip_date"]).dt.date
        combined = df[df["trip_date"].isin(baseline_dates)].reset_index(drop=True)

    if combined.empty:
        logger.warning("No historical baseline data found for dates: %s", date_strs)
        return pd.DataFrame()

    # Compute mean across baseline dates
    agg = combined.groupby(["dimension_type", "segment_name"], as_index=False).agg(
        {
            "segment_trips": "mean",
            "segment_revenue": "mean",
        }
    )
    agg["segment_trips"] = agg["segment_trips"].round(2)
    agg["segment_revenue"] = agg["segment_revenue"].round(2)
    return agg


def attribute_anomaly(
    engine_or_df: Engine | pd.DataFrame,
    target_date: str,
    baseline_type: str = "rolling_4w",
    weeks: int = 4,
) -> pd.DataFrame:
    """Run full attribution analysis on a target anomaly date.

    Args:
        engine_or_df: Database Engine or historical segment DataFrame.
        target_date: Date string 'YYYY-MM-DD'.
        baseline_type: 'rolling_4w' (recommended) or 'prior_week' (WoW).
        weeks: Number of weeks for rolling baseline.

    Returns:
        Segment attribution DataFrame with deltas, shares, and contributions.
    """
    target_str = str(pd.to_datetime(target_date).date())

    if isinstance(engine_or_df, Engine):
        current_df = fetch_segment_contributions(engine_or_df, trip_date=target_str)
    else:
        df = engine_or_df.copy()
        df["trip_date"] = pd.to_datetime(df["trip_date"]).dt.date
        current_df = df[df["trip_date"] == pd.to_datetime(target_str).date()].reset_index(
            drop=True
        )

    if current_df.empty:
        raise ValueError(f"No segment data available for target anomaly date: {target_date}")

    if baseline_type == "prior_week":
        baseline_df = get_prior_week_baseline(engine_or_df, target_str)
    else:
        baseline_df = get_rolling_weekday_baseline(engine_or_df, target_str, weeks=weeks)

    if baseline_df.empty:
        # Fallback to prior week if rolling baseline lacks full history
        baseline_df = get_prior_week_baseline(engine_or_df, target_str)

    return compute_segment_deltas(current_df, baseline_df)
