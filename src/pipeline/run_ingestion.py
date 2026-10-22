"""
Main ingestion pipeline: reads raw Parquet files, cleans, aggregates, and loads to Postgres.

Design:
- Processes one month at a time to keep memory usage low (~3M rows per month,
  but only one month is in memory at a time).
- Idempotent: safe to re-run; existing rows are updated via ON CONFLICT.
- Skips months already ingested unless --force is passed.
- Logs row counts and cleaning statistics for every month.

Usage:
    python src/pipeline/run_ingestion.py                    # all available months
    python src/pipeline/run_ingestion.py --month 2024-01    # single month
    python src/pipeline/run_ingestion.py --force             # re-ingest all
    python src/pipeline/run_ingestion.py --init-schema       # create tables first
"""

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.pipeline.aggregate import aggregate_to_daily, load_zone_lookup
from src.pipeline.clean import clean_month
from src.pipeline.config import DATA_RAW_DIR, TARGET_MONTHS
from src.pipeline.db import get_engine, get_ingested_months, init_schema, load_aggregated_to_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)


def parse_year_month(year_month: str) -> tuple[int, int]:
    """Parse 'YYYY-MM' string into (year, month) integers."""
    parts = year_month.split("-")
    return int(parts[0]), int(parts[1])


def ingest_single_month(
    year_month: str,
    zone_lookup: pd.DataFrame,
    engine,
) -> bool:
    """Ingest one month of data: read -> clean -> aggregate -> load.

    Returns True if successful, False if the file was not found.
    """
    year, month = parse_year_month(year_month)
    parquet_path = DATA_RAW_DIR / f"yellow_tripdata_{year_month}.parquet"

    if not parquet_path.exists():
        logger.warning("File not found, skipping: %s", parquet_path)
        return False

    logger.info("=== Processing %s ===", year_month)

    # 1. Read raw Parquet
    logger.info("Reading %s...", parquet_path.name)
    df = pd.read_parquet(parquet_path)
    logger.info("Read %d rows, %d columns", len(df), len(df.columns))

    # 2. Clean
    df_clean, report = clean_month(df, year, month)
    del df  # free memory immediately

    # 3. Aggregate
    df_agg = aggregate_to_daily(df_clean, zone_lookup)
    del df_clean  # free memory

    # 4. Load to Postgres
    rows_loaded = load_aggregated_to_db(
        engine=engine,
        df=df_agg,
        year_month=year_month,
        cleaning_report_dict=report.summary(),
    )

    logger.info(
        "=== %s complete: %d raw -> %d clean -> %d aggregated rows loaded ===",
        year_month,
        report.input_rows,
        report.output_rows,
        rows_loaded,
    )
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="NYC Taxi ingestion pipeline")
    parser.add_argument(
        "--month",
        type=str,
        default=None,
        help="Ingest a single month (e.g. 2024-01). Default: all target months.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-ingest even if month is already in the ingestion log.",
    )
    parser.add_argument(
        "--init-schema",
        action="store_true",
        help="Create/reset database tables before ingestion.",
    )
    args = parser.parse_args()

    engine = get_engine()

    # Optionally initialize schema
    if args.init_schema:
        init_schema(engine)

    # Load zone lookup
    zone_csv = DATA_RAW_DIR / "taxi_zone_lookup.csv"
    if not zone_csv.exists():
        logger.error(
            "Zone lookup CSV not found at %s. Run 'make download' first.",
            zone_csv,
        )
        sys.exit(1)
    zone_lookup = load_zone_lookup(zone_csv)

    # Determine which months to process
    months = [args.month] if args.month else TARGET_MONTHS

    if not args.force:
        already_ingested = set(get_ingested_months(engine))
        skipped = [m for m in months if m in already_ingested]
        months = [m for m in months if m not in already_ingested]
        if skipped:
            logger.info("Skipping already-ingested months: %s", skipped)

    if not months:
        logger.info("No new months to ingest. Use --force to re-ingest.")
        return

    logger.info("Will ingest %d months: %s", len(months), months)

    # Process each month
    success_count = 0
    for ym in months:
        try:
            if ingest_single_month(ym, zone_lookup, engine):
                success_count += 1
        except Exception:
            logger.exception("Failed to ingest %s", ym)
            continue

    logger.info(
        "Ingestion finished: %d / %d months processed successfully.",
        success_count,
        len(months),
    )


if __name__ == "__main__":
    main()
