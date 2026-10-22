"""
Tests for the download module.

These tests verify URL construction and the check-only logic without
actually downloading files (no network access needed for unit tests).
"""

from src.pipeline.config import TARGET_MONTHS
from src.pipeline.download import build_parquet_url


class TestDownload:
    """Tests for URL construction and configuration."""

    def test_build_parquet_url(self):
        """URL should follow the TLC CloudFront pattern."""
        url = build_parquet_url("2024-01")
        assert (
            url
            == "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet"
        )

    def test_build_parquet_url_format(self):
        """URL should end with .parquet and contain the year-month."""
        url = build_parquet_url("2025-06")
        assert url.endswith(".parquet")
        assert "2025-06" in url

    def test_target_months_count(self):
        """We should target 18 months: Jan 2024 through Jun 2025."""
        assert len(TARGET_MONTHS) == 18
        assert TARGET_MONTHS[0] == "2024-01"
        assert TARGET_MONTHS[-1] == "2025-06"

    def test_target_months_format(self):
        """Each month string should be YYYY-MM format."""
        for ym in TARGET_MONTHS:
            parts = ym.split("-")
            assert len(parts) == 2
            assert len(parts[0]) == 4  # year
            assert len(parts[1]) == 2  # month
            assert 1 <= int(parts[1]) <= 12
