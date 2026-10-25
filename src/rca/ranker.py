"""
Root-Cause Ranking Engine and Dimension Concentration Scoring.

Evaluates which business dimension (Borough, Payment Type, Vendor) explains the anomaly
and determines whether the drop is concentrated in a specific segment or systemic across the fleet.

Concentration Metrics:
- Top-1 Share (CR1): Percentage of total drop driven by the single largest declining segment.
- Herfindahl-Hirschman Index (HHI): Sum of squared contribution shares, measuring concentration [0.0 to 1.0].
"""

import numpy as np
import pandas as pd


class RootCauseRanker:
    """Ranks and isolates root causes across multi-dimensional business segments."""

    def __init__(self, top_k_per_dimension: int = 3):
        self.top_k = top_k_per_dimension

    def compute_dimension_concentration(self, attribution_df: pd.DataFrame) -> pd.DataFrame:
        """Score each dimension by drop concentration to identify the primary root-cause dimension.

        Returns DataFrame sorted by concentration score descending.
        """
        if attribution_df.empty:
            return pd.DataFrame()

        rows = []
        for dim, group in attribution_df.groupby("dimension_type"):
            total_delta = group["trip_delta"].sum()
            # Focus on segments contributing in the direction of the total delta
            if total_delta < 0:
                # Drop scenario: look at negative deltas
                decline_segments = group[group["trip_delta"] < 0].copy()
            else:
                # Surge scenario: look at positive deltas
                decline_segments = group[group["trip_delta"] > 0].copy()

            if decline_segments.empty:
                continue

            sum_impact = decline_segments["trip_delta"].abs().sum()
            shares = decline_segments["trip_delta"].abs() / sum_impact

            # Top-1 Share
            top_1_share = float(shares.max())

            # Normalized HHI: sum(share^2)
            hhi = float(np.sum(shares**2))

            top_segment = decline_segments.sort_values("absolute_impact", ascending=False).iloc[0][
                "segment_name"
            ]
            top_segment_delta = float(
                decline_segments.sort_values("absolute_impact", ascending=False).iloc[0][
                    "trip_delta"
                ]
            )

            # Concentration interpretation
            is_concentrated = top_1_share >= 0.65 or hhi >= 0.50
            pattern = (
                "Concentrated Outage/Disruption"
                if is_concentrated
                else "Systemic / Fleet-Wide Shift"
            )

            rows.append(
                {
                    "dimension_type": dim,
                    "total_dimension_delta": round(total_delta, 2),
                    "top_1_driver": top_segment,
                    "top_1_driver_delta": round(top_segment_delta, 2),
                    "top_1_share_pct": round(top_1_share * 100.0, 2),
                    "concentration_hhi": round(hhi, 3),
                    "anomaly_pattern": pattern,
                }
            )

        df_scores = pd.DataFrame(rows)
        if not df_scores.empty:
            df_scores = df_scores.sort_values("top_1_share_pct", ascending=False).reset_index(
                drop=True
            )
        return df_scores

    def rank_top_drivers(self, attribution_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
        """Extract top K drivers for each dimension, ranked by absolute drop impact."""
        if attribution_df.empty:
            return {}

        drivers_by_dim: dict[str, pd.DataFrame] = {}
        for dim, group in attribution_df.groupby("dimension_type"):
            # Sort by trip_delta ascending (largest drops first)
            sorted_group = group.sort_values("trip_delta", ascending=True).head(self.top_k)
            drivers_by_dim[dim] = sorted_group[
                [
                    "segment_name",
                    "segment_trips_actual",
                    "segment_trips_baseline",
                    "trip_delta",
                    "relative_decline_pct",
                    "contribution_pct",
                ]
            ].reset_index(drop=True)

        return drivers_by_dim

    def generate_executive_summary(
        self,
        attribution_df: pd.DataFrame,
        concentration_df: pd.DataFrame,
        target_date: str,
    ) -> str:
        """Synthesize findings into an executive-ready summary statement."""
        if concentration_df.empty or attribution_df.empty:
            return f"No significant root-cause drivers identified for {target_date}."

        primary_dim = concentration_df.iloc[0]
        dim_name = primary_dim["dimension_type"]
        top_driver = primary_dim["top_1_driver"]
        top_share = primary_dim["top_1_share_pct"]
        pattern = primary_dim["anomaly_pattern"]

        city_delta = float(
            attribution_df[attribution_df["dimension_type"] == dim_name][
                "dimension_total_delta"
            ].iloc[0]
        )
        direction = "drop" if city_delta < 0 else "surge"

        summary = (
            f"On {target_date}, taxi demand experienced a net {direction} of {abs(city_delta):,.0f} trips. "
            f"Root-cause analysis identifies the '{dim_name.upper()}' dimension as the primary driver "
            f"({pattern}). Specifically, '{top_driver}' accounted for {top_share:.1f}% "
            f"of the total deviation ({primary_dim['top_1_driver_delta']:+,.0f} trips)."
        )
        return summary
