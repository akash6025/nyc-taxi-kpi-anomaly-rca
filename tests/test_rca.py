"""
Unit tests for the Root-Cause Analysis (RCA) attribution, ranking, and report generator.
"""

from datetime import date, timedelta

import pandas as pd
import pytest

from src.rca.attribution import (
    attribute_anomaly,
    get_prior_week_baseline,
    get_rolling_weekday_baseline,
)
from src.rca.ranker import RootCauseRanker
from src.rca.report import RCAReportGenerator


@pytest.fixture
def sample_segments_df():
    """Create 35 days of multi-dimensional taxi segment data with a concentrated anomaly."""
    start_date = date(2024, 8, 1)
    dates = [start_date + timedelta(days=i) for i in range(35)]

    records = []
    # Anomaly day: 2024-09-04 (index 34)
    for i, d in enumerate(dates):
        d_str = d.strftime("%Y-%m-%d")
        is_anomaly = i == 34

        # Boroughs
        manhattan_trips = 15000 if is_anomaly else 70000  # Major drop in Manhattan (-55,000)
        queens_trips = 18000 if is_anomaly else 20000  # Minor drop in Queens (-2,000)
        brooklyn_trips = 10000  # Flat in Brooklyn (0)

        for b, v in [
            ("Manhattan", manhattan_trips),
            ("Queens", queens_trips),
            ("Brooklyn", brooklyn_trips),
        ]:
            records.append(
                {
                    "trip_date": d_str,
                    "dimension_type": "borough",
                    "segment_name": b,
                    "segment_trips": float(v),
                    "segment_revenue": float(v * 20.0),
                }
            )

        # Payment Types: drop distributed proportionally
        total_vol = manhattan_trips + queens_trips + brooklyn_trips
        records.append(
            {
                "trip_date": d_str,
                "dimension_type": "payment_type",
                "segment_name": "Credit Card",
                "segment_trips": float(total_vol * 0.8),
                "segment_revenue": float(total_vol * 0.8 * 20.0),
            }
        )
        records.append(
            {
                "trip_date": d_str,
                "dimension_type": "payment_type",
                "segment_name": "Cash",
                "segment_trips": float(total_vol * 0.2),
                "segment_revenue": float(total_vol * 0.2 * 20.0),
            }
        )

    return pd.DataFrame(records)


class TestAttributionMath:
    """Verify segment delta and percentage contribution calculations."""

    def test_attribution_sums_to_100(self, sample_segments_df):
        attr = attribute_anomaly(
            sample_segments_df, target_date="2024-09-04", baseline_type="prior_week"
        )
        assert not attr.empty

        # Check Borough dimension
        borough_attr = attr[attr["dimension_type"] == "borough"]
        total_delta = borough_attr["trip_delta"].sum()
        assert total_delta < 0  # Net drop

        # Sum of contribution percentages should equal 100%
        sum_contribution = borough_attr["contribution_pct"].sum()
        assert abs(sum_contribution - 100.0) < 0.2

        # Manhattan should be the overwhelmingly dominant contributor
        manhattan_row = borough_attr[borough_attr["segment_name"] == "Manhattan"].iloc[0]
        assert manhattan_row["contribution_pct"] > 90.0

    def test_relative_decline_percentage(self, sample_segments_df):
        attr = attribute_anomaly(
            sample_segments_df, target_date="2024-09-04", baseline_type="prior_week"
        )
        manhattan_row = attr[attr["segment_name"] == "Manhattan"].iloc[0]

        # 15,000 actual vs 70,000 baseline -> -55,000 / 70,000 = -78.57%
        expected_decline = round((-55000 / 70000) * 100.0, 2)
        assert abs(manhattan_row["relative_decline_pct"] - expected_decline) < 0.1


class TestBaselines:
    """Verify prior-week and rolling 4-week weekday baselines."""

    def test_get_prior_week_baseline(self, sample_segments_df):
        base = get_prior_week_baseline(sample_segments_df, target_date="2024-09-04")
        assert not base.empty
        # Date must be 2024-08-28 (7 days prior)
        assert base["trip_date"].iloc[0] == date(2024, 8, 28)

    def test_get_rolling_weekday_baseline(self, sample_segments_df):
        base = get_rolling_weekday_baseline(sample_segments_df, target_date="2024-09-04", weeks=4)
        assert not base.empty
        manhattan = base[base["segment_name"] == "Manhattan"].iloc[0]
        # Over the prior 4 weeks, Manhattan trips were consistently 70,000
        assert abs(manhattan["segment_trips"] - 70000.0) < 1.0


class TestRankerAndConcentration:
    """Verify dimension concentration scoring and top driver extraction."""

    def test_dimension_concentration(self, sample_segments_df):
        attr = attribute_anomaly(
            sample_segments_df, target_date="2024-09-04", baseline_type="prior_week"
        )
        ranker = RootCauseRanker(top_k_per_dimension=3)

        conc = ranker.compute_dimension_concentration(attr)
        assert not conc.empty

        # Borough should have higher concentration HHI than payment_type
        # because Manhattan is ~95% of drop, while CC and Cash are 80/20
        b_hhi = conc[conc["dimension_type"] == "borough"].iloc[0]["concentration_hhi"]
        p_hhi = conc[conc["dimension_type"] == "payment_type"].iloc[0]["concentration_hhi"]
        assert b_hhi > p_hhi

        # Top ranked dimension should be Borough
        assert conc.iloc[0]["dimension_type"] == "borough"
        assert conc.iloc[0]["top_1_driver"] == "Manhattan"

    def test_executive_summary_content(self, sample_segments_df):
        attr = attribute_anomaly(sample_segments_df, target_date="2024-09-04")
        ranker = RootCauseRanker()
        conc = ranker.compute_dimension_concentration(attr)

        summary = ranker.generate_executive_summary(attr, conc, target_date="2024-09-04")
        assert "BOROUGH" in summary
        assert "Manhattan" in summary
        assert "drop" in summary


class TestReportGenerator:
    """Verify markdown and JSON incident reporting."""

    def test_report_generation_structure(self, sample_segments_df):
        generator = RCAReportGenerator()
        report_data = generator.generate_report_data(
            sample_segments_df,
            target_date="2024-09-04",
            severity_score=0.92,
        )

        assert report_data["incident_date"] == "2024-09-04"
        assert report_data["severity_score"] == 0.92
        assert "city_metrics" in report_data
        assert "top_drivers_by_dimension" in report_data

        md = generator.render_markdown_report(report_data)
        assert "# NYC Taxi Demand Anomaly - Root-Cause Incident Report" in md
        assert "Manhattan" in md
        assert "Operational Action Items" in md
