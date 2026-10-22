"""
Inspect the Parquet schema and zone lookup CSV.

Why: NYC TLC has changed column names and types between years. We must
read the actual schema from a downloaded file before writing cleaning code.
This script prints the schema, sample data, and value distributions for
key columns so we can verify against the data dictionary.

Usage:
    python src/pipeline/inspect_schema.py data/raw/yellow_tripdata_2024-01.parquet
"""

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def inspect_parquet(filepath: Path) -> None:
    """Print schema, shape, and value distributions for a Parquet file.

    Why we use pyarrow directly for schema: Avoids loading the full file
    into memory. We only read metadata + a small sample.
    """
    logger.info("=== Inspecting: %s ===", filepath.name)

    # Schema from metadata (no data loaded)
    pf = pq.ParquetFile(filepath)
    schema = pf.schema_arrow
    logger.info("Number of row groups: %d", pf.metadata.num_row_groups)
    logger.info("Total rows: %d", pf.metadata.num_rows)
    logger.info("\nSchema (%d columns):", len(schema))
    for i, field in enumerate(schema):
        logger.info("  %2d. %-30s %s", i, field.name, field.type)

    # Read a small sample for value inspection
    sample = pf.read_row_group(0).to_pandas().head(10_000)
    logger.info("\nSample shape: %s", sample.shape)
    logger.info("\nColumn dtypes in pandas:")
    for col in sample.columns:
        logger.info("  %-30s %s", col, sample[col].dtype)

    # Value distributions for key categorical columns
    key_cols = ["VendorID", "payment_type", "RatecodeID", "store_and_fwd_flag"]
    for col in key_cols:
        if col in sample.columns:
            logger.info("\nValue counts for '%s':", col)
            counts = sample[col].value_counts(dropna=False)
            for val, count in counts.items():
                logger.info("  %s: %d (%.1f%%)", val, count, 100 * count / len(sample))

    # Null counts
    logger.info("\nNull counts:")
    nulls = sample.isnull().sum()
    for col, n in nulls.items():
        if n > 0:
            logger.info("  %-30s %d (%.1f%%)", col, n, 100 * n / len(sample))

    # Date range
    if "tpep_pickup_datetime" in sample.columns:
        logger.info(
            "\nPickup datetime range: %s to %s",
            sample["tpep_pickup_datetime"].min(),
            sample["tpep_pickup_datetime"].max(),
        )

    # Fare statistics
    numeric_cols = ["fare_amount", "total_amount", "trip_distance", "tip_amount"]
    for col in numeric_cols:
        if col in sample.columns:
            logger.info(
                "\n%s: min=%.2f, max=%.2f, mean=%.2f, median=%.2f",
                col,
                sample[col].min(),
                sample[col].max(),
                sample[col].mean(),
                sample[col].median(),
            )


def inspect_zone_lookup(filepath: Path) -> None:
    """Print zone lookup CSV structure and borough distribution."""
    logger.info("\n=== Inspecting zone lookup: %s ===", filepath.name)
    df = pd.read_csv(filepath)
    logger.info("Shape: %s", df.shape)
    logger.info("Columns: %s", list(df.columns))
    logger.info("\nBorough distribution:")
    for borough, count in df["Borough"].value_counts().items():
        logger.info("  %-20s %d zones", borough, count)
    logger.info("\nLocationID range: %d to %d", df["LocationID"].min(), df["LocationID"].max())
    logger.info("\nSample rows:")
    logger.info("\n%s", df.head(5).to_string())


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect TLC data files")
    parser.add_argument("filepath", type=Path, help="Path to a Parquet file or zone CSV")
    args = parser.parse_args()

    if not args.filepath.exists():
        logger.error("File not found: %s", args.filepath)
        sys.exit(1)

    if args.filepath.suffix == ".parquet":
        inspect_parquet(args.filepath)
    elif args.filepath.suffix == ".csv":
        inspect_zone_lookup(args.filepath)
    else:
        logger.error("Unsupported file type: %s", args.filepath.suffix)
        sys.exit(1)


if __name__ == "__main__":
    main()
