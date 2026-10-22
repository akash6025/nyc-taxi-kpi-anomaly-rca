"""
Tests for SQL analytical views, rolling baselines, and query functions.

Why:
Ensures all 6 analytical views (city totals, borough, payment, vendor, baselines,
and RCA segment contributions) calculate mathematically accurate metrics, correct
window frame bounds, accurate share percentages, and robust NULL handling.
"""

from datetime import date, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.pipeline.db import create_views
from src.pipeline.queries import (
    compute_wow_segment_deltas,
    fetch_baseline_metrics,
    fetch_borough_breakdown,
    fetch_daily_totals,
    fetch_payment_breakdown,
    fetch_segment_contributions,
    fetch_vendor_breakdown,
)


@pytest.fixture
def sqlite_engine():
    """Create an in-memory SQLite engine with the daily_trips schema and views."""
    engine = create_engine("sqlite:///:memory:")

    # Create daily_trips table compatible with SQLite & Postgres
    create_table_sql = """
    CREATE TABLE daily_trips (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        trip_date       TEXT         NOT NULL,
        pickup_borough  VARCHAR(50)  NOT NULL,
        payment_type    SMALLINT     NOT NULL,
        vendor_id       SMALLINT     NOT NULL,
        trip_count      INTEGER      NOT NULL,
        total_revenue   NUMERIC(12,2) NOT NULL,
        avg_fare        NUMERIC(8,2)  NOT NULL,
        avg_distance    NUMERIC(8,2)  NOT NULL,
        avg_tip_pct     NUMERIC(5,2),
        CONSTRAINT uq_daily_trips UNIQUE (trip_date, pickup_borough, payment_type, vendor_id)
    );
    """
    with engine.begin() as conn:
        conn.execute(text(create_table_sql))

    # Create all 6 analytical views
    create_views(engine, views_path="sql/views.sql")
    return engine


@pytest.fixture
def populated_engine(sqlite_engine):
    """Populate 14 consecutive days of multi-borough, multi-payment taxi data."""
    records = []
    base_date = date(2024, 1, 1)

    for day_idx in range(14):
        curr_date = str(base_date + timedelta(days=day_idx))

        # Base volume with day-of-week variation
        manhattan_trips = 1000 + (day_idx * 50)
        queens_trips = 400 + (day_idx * 20)

        # On day 7 (second week Monday), simulate a demand drop in Manhattan for RCA test
        if day_idx == 7:
            manhattan_trips = 600

        # Manhattan - Credit Card - Vendor 1
        records.append(
            {
                "trip_date": curr_date,
                "pickup_borough": "Manhattan",
                "payment_type": 1,
                "vendor_id": 1,
                "trip_count": int(manhattan_trips * 0.7),
                "total_revenue": round(float(manhattan_trips * 0.7 * 20.0), 2),
                "avg_fare": 20.0,
                "avg_distance": 3.0,
                "avg_tip_pct": 18.5,
            }
        )

        # Manhattan - Cash - Vendor 2
        records.append(
            {
                "trip_date": curr_date,
                "pickup_borough": "Manhattan",
                "payment_type": 2,
                "vendor_id": 2,
                "trip_count": int(manhattan_trips * 0.3),
                "total_revenue": round(float(manhattan_trips * 0.3 * 18.0), 2),
                "avg_fare": 18.0,
                "avg_distance": 2.8,
                "avg_tip_pct": None,  # Cash has untracked tip
            }
        )

        # Queens - Credit Card - Vendor 1
        records.append(
            {
                "trip_date": curr_date,
                "pickup_borough": "Queens",
                "payment_type": 1,
                "vendor_id": 1,
                "trip_count": int(queens_trips * 0.8),
                "total_revenue": round(float(queens_trips * 0.8 * 35.0), 2),
                "avg_fare": 35.0,
                "avg_distance": 9.5,
                "avg_tip_pct": 20.0,
            }
        )

        # Queens - Cash - Vendor 2
        records.append(
            {
                "trip_date": curr_date,
                "pickup_borough": "Queens",
                "payment_type": 2,
                "vendor_id": 2,
                "trip_count": int(queens_trips * 0.2),
                "total_revenue": round(float(queens_trips * 0.2 * 30.0), 2),
                "avg_fare": 30.0,
                "avg_distance": 8.0,
                "avg_tip_pct": None,
            }
        )

    df = pd.DataFrame(records)
    with sqlite_engine.begin() as conn:
        for rec in df.to_dict("records"):
            conn.execute(
                text("""
                INSERT INTO daily_trips
                    (trip_date, pickup_borough, payment_type, vendor_id,
                     trip_count, total_revenue, avg_fare, avg_distance, avg_tip_pct)
                VALUES
                    (:trip_date, :pickup_borough, :payment_type, :vendor_id,
                     :trip_count, :total_revenue, :avg_fare, :avg_distance, :avg_tip_pct)
                """),
                rec,
            )

    return sqlite_engine


class TestViewCreation:
    """Verify that all views are successfully created and discoverable."""

    def test_all_views_exist(self, sqlite_engine):
        with sqlite_engine.connect() as conn:
            res = conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'view'"))
            views = [row[0] for row in res]

        expected_views = [
            "vw_daily_taxi_totals",
            "vw_daily_borough_breakdown",
            "vw_daily_payment_breakdown",
            "vw_daily_vendor_breakdown",
            "vw_daily_baseline_metrics",
            "vw_segment_daily_contribution",
        ]
        for ev in expected_views:
            assert ev in views, f"View {ev} was not created"


class TestDailyTotalsView:
    """Test citywide daily totals calculation and weighted tip logic."""

    def test_daily_totals_aggregation(self, populated_engine):
        df = fetch_daily_totals(populated_engine, start_date="2024-01-01", end_date="2024-01-01")
        assert len(df) == 1
        row = df.iloc[0]

        # Day 0: Manhattan = 1000 (700 CC + 300 Cash), Queens = 400 (320 CC + 80 Cash) = 1400 trips
        assert row["total_trips"] == 1400
        assert row["active_boroughs"] == 2

        # Tip percentage must be weighted only over CC trips (700 @ 18.5% + 320 @ 20.0%) / 1020
        expected_tip = round((700 * 18.5 + 320 * 20.0) / 1020, 2)
        assert abs(row["avg_tip_pct"] - expected_tip) < 0.05


class TestBreakdownViews:
    """Test borough, payment, and vendor market share breakdowns."""

    def test_borough_market_share_sums_to_100(self, populated_engine):
        df = fetch_borough_breakdown(populated_engine, trip_date="2024-01-01")
        assert len(df) == 2
        total_share = df["trip_share_pct"].sum()
        assert abs(total_share - 100.0) < 0.1

    def test_payment_type_labels(self, populated_engine):
        df = fetch_payment_breakdown(populated_engine, trip_date="2024-01-01")
        assert set(df["payment_type_name"]) == {"Credit Card", "Cash"}
        cc_row = df[df["payment_type_name"] == "Credit Card"].iloc[0]
        cash_row = df[df["payment_type_name"] == "Cash"].iloc[0]

        assert cc_row["avg_tip_pct"] is not None
        assert pd.isna(cash_row["avg_tip_pct"]) or cash_row["avg_tip_pct"] is None

    def test_vendor_breakdown(self, populated_engine):
        df = fetch_vendor_breakdown(populated_engine, trip_date="2024-01-01")
        assert set(df["vendor_name"]) == {
            "Creative Mobile Technologies",
            "Curb Mobility",
        }
        total_share = df["trip_share_pct"].sum()
        assert abs(total_share - 100.0) < 0.1


class TestBaselineWindowMetrics:
    """Test rolling window frames and Week-over-Week calculations."""

    def test_rolling_7d_average(self, populated_engine):
        df = fetch_baseline_metrics(populated_engine)
        assert len(df) == 14

        # On Day 6 (7th day), rolling_7d_avg_trips should be the exact mean of days 0..6
        expected_7d = df.iloc[0:7]["total_trips"].mean()
        assert abs(df.iloc[6]["rolling_7d_avg_trips"] - expected_7d) < 0.1

    def test_prior_week_lag(self, populated_engine):
        df = fetch_baseline_metrics(populated_engine)

        # First 7 days must have NULL/NaN for prior_week_same_day_trips
        for i in range(7):
            assert pd.isna(df.iloc[i]["prior_week_same_day_trips"])

        # Day 7 (index 7) prior week value should equal day 0 (index 0) total trips
        day_0_trips = df.iloc[0]["total_trips"]
        day_7_prior = df.iloc[7]["prior_week_same_day_trips"]
        assert day_7_prior == day_0_trips

        # WoW trip diff calculation
        day_7_trips = df.iloc[7]["total_trips"]
        expected_diff = day_7_trips - day_0_trips
        assert df.iloc[7]["wow_trip_diff"] == expected_diff


class TestRCASegmentContributions:
    """Test unified segment contributions and Root-Cause drop attribution."""

    def test_segment_contributions_dimensions(self, populated_engine):
        df = fetch_segment_contributions(populated_engine, trip_date="2024-01-01")
        dimensions = set(df["dimension_type"])
        assert dimensions == {"borough", "payment_type", "vendor"}

    def test_root_cause_drop_attribution(self, populated_engine):
        # On 2024-01-08 (day 7), Manhattan demand dropped compared to 2024-01-01 (day 0)
        df_rca = compute_wow_segment_deltas(populated_engine, target_date="2024-01-08")
        assert not df_rca.empty

        # Filter borough dimension
        borough_drops = df_rca[df_rca["dimension_type"] == "borough"]
        manhattan_row = borough_drops[borough_drops["segment_name"] == "Manhattan"].iloc[0]

        # Manhattan experienced a negative delta
        assert manhattan_row["trip_diff"] < 0
        # Manhattan's drop contribution should explain the majority of the borough-level drop
        assert manhattan_row["drop_contribution_pct"] > 50.0
