"""
Download script for NYC TLC Yellow Taxi Parquet files and zone lookup CSV.

Why a separate script: Raw data files are large (~50-100 MB each).
We list URLs, check availability with HEAD requests, and only download
when the user confirms network access. This avoids surprise bandwidth use.

Usage:
    python src/pipeline/download.py --check-only   # list URLs, verify they exist
    python src/pipeline/download.py                 # download all available months
    python src/pipeline/download.py --month 2024-01 # download a single month
"""

import argparse
import logging
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.pipeline.config import (
    DATA_RAW_DIR,
    TARGET_MONTHS,
    TLC_BASE_URL,
    ZONE_LOOKUP_URL,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def build_parquet_url(year_month: str) -> str:
    """Return the TLC CloudFront URL for a given YYYY-MM string."""
    return f"{TLC_BASE_URL}/yellow_tripdata_{year_month}.parquet"


def check_url_exists(url: str) -> tuple[bool, int | None]:
    """Send a HEAD request to verify a URL is reachable.

    Returns (exists: bool, http_status: int | None).
    We use HEAD to avoid downloading the file body.
    """
    try:
        req = Request(url, method="HEAD")
        with urlopen(req, timeout=15) as resp:
            return True, resp.status
    except HTTPError as e:
        return False, e.code
    except URLError as e:
        logger.warning("Network error for %s: %s", url, e.reason)
        return False, None


def download_file(url: str, dest: Path) -> None:
    """Download a file from url to dest, streaming in chunks.

    Why chunked: Parquet files are ~50-100 MB; streaming keeps memory low.
    """
    if dest.exists():
        logger.info("Already exists, skipping: %s", dest.name)
        return

    logger.info("Downloading %s -> %s", url, dest.name)
    try:
        req = Request(url)
        with urlopen(req, timeout=120) as resp, open(dest, "wb") as f:
            total = 0
            while chunk := resp.read(8 * 1024 * 1024):  # 8 MB chunks
                f.write(chunk)
                total += len(chunk)
        logger.info("Downloaded %s (%.1f MB)", dest.name, total / 1e6)
    except (HTTPError, URLError) as e:
        logger.error("Failed to download %s: %s", url, e)
        if dest.exists():
            dest.unlink()  # remove partial file
        raise


def run_check_only(months: list[str]) -> dict[str, bool]:
    """Check which monthly files are available without downloading.

    Returns a dict of {year_month: is_available}.
    """
    results: dict[str, bool] = {}
    logger.info("Checking availability of %d monthly files...", len(months))

    for ym in months:
        url = build_parquet_url(ym)
        exists, status = check_url_exists(url)
        results[ym] = exists
        symbol = "✓" if exists else "✗"
        logger.info("  %s %s (HTTP %s)", symbol, ym, status)

    # Also check zone lookup
    exists, status = check_url_exists(ZONE_LOOKUP_URL)
    logger.info("  %s Zone Lookup CSV (HTTP %s)", "✓" if exists else "✗", status)

    available = sum(1 for v in results.values() if v)
    logger.info("Available: %d / %d months", available, len(months))
    return results


def run_download(months: list[str]) -> None:
    """Download all available monthly Parquet files and the zone lookup CSV."""
    DATA_RAW_DIR.mkdir(parents=True, exist_ok=True)

    # Download zone lookup first
    zone_dest = DATA_RAW_DIR / "taxi_zone_lookup.csv"
    download_file(ZONE_LOOKUP_URL, zone_dest)

    # Download monthly Parquet files
    for ym in months:
        url = build_parquet_url(ym)
        dest = DATA_RAW_DIR / f"yellow_tripdata_{ym}.parquet"
        try:
            download_file(url, dest)
        except Exception:
            logger.error("Skipping %s due to download failure", ym)
            continue

    logger.info("Download complete.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download NYC TLC Yellow Taxi data")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Only check URL availability, do not download",
    )
    parser.add_argument(
        "--month",
        type=str,
        default=None,
        help="Download a single month (e.g. 2024-01)",
    )
    args = parser.parse_args()

    months = [args.month] if args.month else TARGET_MONTHS

    if args.check_only:
        run_check_only(months)
    else:
        run_download(months)


if __name__ == "__main__":
    main()
