"""
Tests for the aggregation module.

Strategy: We create a small set of cleaned trip records, run aggregate_to_daily,
and verify the output has the correct shape, grouping, and computed values.
"""

import pandas as pd
import pytest

from src.pipeline.aggregate import aggregate_to_daily, load_zone_lookup


@pytest.fixture
def sample_zone_lookup(tmp_path) -> pd.DataFrame:
    """Create a minimal zone lookup CSV and return it as a DataFrame.

    Why a fixture: Multiple tests need a zone lookup. The fixture creates
    a temporary CSV file that mimics the real one.
    """
    zone_data = pd.DataFrame(
        {
            "LocationID": [161, 237, 132, 1],
            "Borough": ["Manhattan", "Manhattan", "Queens", "EWR"],
        }
    )
    csv_path = tmp_path / "zones.csv"
    zone_data.to_csv(csv_path, index=False)
    return load_zone_lookup(csv_path)


def _make_cleaned_row(**overrides) -> dict:
    """Create a single cleaned trip record for aggregation testing."""
    base = {
        "VendorID": 1,
        "tpep_pickup_datetime": pd.Timestamp("2024-01-15 10:30:00"),
        "tpep_dropoff_datetime": pd.Timestamp("2024-01-15 10:45:00"),
        "PULocationID": 161,  # Manhattan
        "payment_type": 1,  # Credit card
        "fare_amount": 15.00,
        "trip_distance": 2.5,
        "tip_amount": 3.00,
        "total_amount": 19.30,
    }
    base.update(overrides)
    return base


class TestAggregation:
    """Tests for the aggregate_to_daily function."""

    def test_basic_aggregation(self, sample_zone_lookup):
        """Two trips on the same day/borough/payment/vendor should aggregate."""
        df = pd.DataFrame(
            [
                _make_cleaned_row(
                    fare_amount=10.0, total_amount=15.0, trip_distance=2.0, tip_amount=2.0
                ),
                _make_cleaned_row(
                    fare_amount=20.0, total_amount=25.0, trip_distance=4.0, tip_amount=4.0
                ),
            ]
        )
        result = aggregate_to_daily(df, sample_zone_lookup)
        assert len(result) == 1  # same day/borough/payment/vendor
        row = result.iloc[0]
        assert row["trip_count"] == 2
        assert row["total_revenue"] == 40.0  # 15 + 25
        assert row["avg_fare"] == 15.0  # (10 + 20) / 2
        assert row["avg_distance"] == 3.0  # (2 + 4) / 2

    def test_different_boroughs_create_separate_rows(self, sample_zone_lookup):
        """Trips from different boroughs should produce separate aggregated rows."""
        df = pd.DataFrame(
            [
                _make_cleaned_row(PULocationID=161),  # Manhattan
                _make_cleaned_row(PULocationID=132),  # Queens
            ]
        )
        result = aggregate_to_daily(df, sample_zone_lookup)
        assert len(result) == 2
        boroughs = set(result["pickup_borough"])
        assert boroughs == {"Manhattan", "Queens"}

    def test_different_payment_types_create_separate_rows(self, sample_zone_lookup):
        """Trips with different payment types should produce separate rows."""
        df = pd.DataFrame(
            [
                _make_cleaned_row(payment_type=1),  # Credit card
                _make_cleaned_row(payment_type=2, tip_amount=float("nan")),  # Cash
            ]
        )
        result = aggregate_to_daily(df, sample_zone_lookup)
        assert len(result) == 2

    def test_tip_pct_only_for_credit_card(self, sample_zone_lookup):
        """avg_tip_pct should be NaN for non-credit-card payment types."""
        df = pd.DataFrame(
            [
                _make_cleaned_row(payment_type=1, fare_amount=20.0, tip_amount=4.0),  # 20%
                _make_cleaned_row(payment_type=2, fare_amount=20.0, tip_amount=float("nan")),
            ]
        )
        result = aggregate_to_daily(df, sample_zone_lookup)
        credit_row = result[result["payment_type"] == 1].iloc[0]
        cash_row = result[result["payment_type"] == 2].iloc[0]
        assert credit_row["avg_tip_pct"] == 20.0
        assert pd.isna(cash_row["avg_tip_pct"])

    def test_output_columns(self, sample_zone_lookup):
        """Verify the output has the expected columns."""
        df = pd.DataFrame([_make_cleaned_row()])
        result = aggregate_to_daily(df, sample_zone_lookup)
        expected_cols = {
            "trip_date",
            "pickup_borough",
            "payment_type",
            "vendor_id",
            "trip_count",
            "total_revenue",
            "avg_fare",
            "avg_distance",
            "avg_tip_pct",
        }
        assert set(result.columns) == expected_cols

    def test_different_dates_create_separate_rows(self, sample_zone_lookup):
        """Trips on different dates should produce separate aggregated rows."""
        df = pd.DataFrame(
            [
                _make_cleaned_row(tpep_pickup_datetime=pd.Timestamp("2024-01-15 10:00:00")),
                _make_cleaned_row(tpep_pickup_datetime=pd.Timestamp("2024-01-16 10:00:00")),
            ]
        )
        result = aggregate_to_daily(df, sample_zone_lookup)
        assert len(result) == 2


class TestZoneLookup:
    """Tests for the zone lookup loader."""

    def test_load_zone_lookup(self, tmp_path):
        """Zone lookup should load correctly and have required columns."""
        csv_path = tmp_path / "zones.csv"
        pd.DataFrame(
            {
                "LocationID": [1, 2, 3],
                "Borough": ["Manhattan", "Brooklyn", "Queens"],
                "Zone": ["Zone A", "Zone B", "Zone C"],
                "service_zone": ["Yellow", "Boro", "Boro"],
            }
        ).to_csv(csv_path, index=False)

        result = load_zone_lookup(csv_path)
        assert "LocationID" in result.columns
        assert "Borough" in result.columns
        assert len(result) == 3
