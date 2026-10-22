"""
Tests for the cleaning module.

Strategy: We build small synthetic DataFrames that exercise each cleaning rule
individually, then verify the correct rows are dropped and the CleaningReport
counts match. This avoids needing real data for unit tests.
"""

import pandas as pd

from src.pipeline.clean import CleaningReport, clean_month


def _make_valid_row(**overrides) -> dict:
    """Create a single valid trip record. Override any field for testing.

    Why a factory function: Keeps test code DRY. Each test only specifies
    the fields it's testing; everything else is valid by default.
    """
    base = {
        "VendorID": 1,
        "tpep_pickup_datetime": pd.Timestamp("2024-01-15 10:30:00"),
        "tpep_dropoff_datetime": pd.Timestamp("2024-01-15 10:45:00"),
        "passenger_count": 1,
        "trip_distance": 2.5,
        "RatecodeID": 1,
        "store_and_fwd_flag": "N",
        "PULocationID": 161,  # Midtown Center
        "DOLocationID": 237,  # Upper East Side South
        "payment_type": 1,  # Credit card
        "fare_amount": 15.00,
        "extra": 0.50,
        "mta_tax": 0.50,
        "tip_amount": 3.00,
        "tolls_amount": 0.00,
        "improvement_surcharge": 0.30,
        "total_amount": 19.30,
        "congestion_surcharge": 2.50,
        "airport_fee": 0.00,
    }
    base.update(overrides)
    return base


def _make_df(rows: list[dict]) -> pd.DataFrame:
    """Build a DataFrame from a list of row dicts."""
    return pd.DataFrame(rows)


class TestCleaningRules:
    """Each test method exercises exactly one cleaning rule."""

    def test_valid_rows_pass_through(self):
        """All valid rows should survive cleaning."""
        df = _make_df([_make_valid_row(), _make_valid_row()])
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 2
        assert report.input_rows == 2
        assert report.output_rows == 2

    def test_drops_rows_outside_month(self):
        """Rows with pickup in a different month should be dropped."""
        df = _make_df(
            [
                _make_valid_row(),  # Jan 2024 — valid
                _make_valid_row(
                    tpep_pickup_datetime=pd.Timestamp("2023-12-31 23:59:00"),
                    tpep_dropoff_datetime=pd.Timestamp("2024-01-01 00:10:00"),
                ),  # Dec 2023 — invalid
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_outside_month == 1

    def test_drops_negative_fare(self):
        """Negative fares are invalid and should be dropped."""
        df = _make_df(
            [
                _make_valid_row(),
                _make_valid_row(fare_amount=-5.00),
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_negative_fare == 1

    def test_drops_zero_fare(self):
        """Zero fares are dropped (below MIN_FARE_AMOUNT = 0.01)."""
        df = _make_df(
            [
                _make_valid_row(),
                _make_valid_row(fare_amount=0.00),
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_negative_fare == 1

    def test_drops_high_fare(self):
        """Fares above MAX_FARE_AMOUNT (5000) are dropped."""
        df = _make_df(
            [
                _make_valid_row(),
                _make_valid_row(fare_amount=6000.00),
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_high_fare == 1

    def test_drops_impossible_distance(self):
        """Trips > 200 miles or negative distance are dropped."""
        df = _make_df(
            [
                _make_valid_row(),
                _make_valid_row(trip_distance=300.0),
                _make_valid_row(trip_distance=-1.0),
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_impossible_distance == 2

    def test_drops_zero_duration(self):
        """Trips where dropoff = pickup (zero duration) should be dropped."""
        df = _make_df(
            [
                _make_valid_row(),
                _make_valid_row(
                    tpep_pickup_datetime=pd.Timestamp("2024-01-15 10:30:00"),
                    tpep_dropoff_datetime=pd.Timestamp("2024-01-15 10:30:00"),
                ),
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_zero_negative_duration == 1

    def test_drops_long_duration(self):
        """Trips longer than MAX_TRIP_DURATION_HOURS (6) should be dropped."""
        df = _make_df(
            [
                _make_valid_row(),
                _make_valid_row(
                    tpep_pickup_datetime=pd.Timestamp("2024-01-15 01:00:00"),
                    tpep_dropoff_datetime=pd.Timestamp("2024-01-15 10:00:00"),  # 9 hours
                ),
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_long_duration == 1

    def test_drops_missing_pickup_zone(self):
        """Rows with null or zero PULocationID should be dropped."""
        df = _make_df(
            [
                _make_valid_row(),
                _make_valid_row(PULocationID=float("nan")),
                _make_valid_row(PULocationID=0),
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.dropped_missing_pickup_zone == 2

    def test_sets_tip_nan_for_cash(self):
        """Non-credit-card trips should have tip_amount set to NaN."""
        df = _make_df(
            [
                _make_valid_row(payment_type=1, tip_amount=3.00),  # credit card
                _make_valid_row(payment_type=2, tip_amount=0.00),  # cash
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 2
        # Credit card row keeps its tip
        credit_rows = result[result["payment_type"] == 1]
        assert credit_rows["tip_amount"].iloc[0] == 3.00
        # Cash row has NaN tip
        cash_rows = result[result["payment_type"] == 2]
        assert pd.isna(cash_rows["tip_amount"].iloc[0])
        assert report.tips_set_to_nan_for_non_credit == 1

    def test_cleaning_report_summary(self):
        """The summary() method should return all counts as a dict."""
        report = CleaningReport(input_rows=100, output_rows=90, dropped_negative_fare=10)
        summary = report.summary()
        assert isinstance(summary, dict)
        assert summary["input_rows"] == 100
        assert summary["dropped_negative_fare"] == 10


class TestCleaningCombined:
    """Test that multiple rules work together correctly."""

    def test_multiple_rules_applied_sequentially(self):
        """Rows failing different rules should all be dropped."""
        df = _make_df(
            [
                _make_valid_row(),  # valid
                _make_valid_row(fare_amount=-1),  # bad fare
                _make_valid_row(trip_distance=999),  # bad distance
                _make_valid_row(
                    tpep_pickup_datetime=pd.Timestamp("2023-06-15 10:00:00"),
                    tpep_dropoff_datetime=pd.Timestamp("2023-06-15 10:30:00"),
                ),  # wrong month
            ]
        )
        result, report = clean_month(df, 2024, 1)
        assert len(result) == 1
        assert report.output_rows == 1
        total_dropped = (
            report.dropped_outside_month
            + report.dropped_negative_fare
            + report.dropped_impossible_distance
        )
        assert total_dropped == 3
