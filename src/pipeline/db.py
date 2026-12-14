"""
Database operations: connect to Postgres and load aggregated data.

Why SQLAlchemy: Provides a clean Python API for parameterized queries
and connection pooling. We use raw SQL for upserts (ON CONFLICT) because
it's the simplest way to achieve idempotent loads.
"""

import json
import logging
import re

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from src.pipeline.config import DATABASE_URL

logger = logging.getLogger(__name__)


def get_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine connected to the Postgres (or specified) instance.

    Why pool_pre_ping: Detects stale connections and reconnects automatically,
    which matters when the DB restarts between ingestion runs.
    """
    url = database_url or DATABASE_URL
    if url.startswith("sqlite"):
        return create_engine(url)
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 3})


def _execute_sql_file(engine: Engine, filepath: str) -> None:
    """Execute a SQL file that may contain multiple DDL/DML statements."""
    with open(filepath, encoding="utf-8") as f:
        sql = f.read()

    # Remove single-line comments to avoid splitting on semicolons in comments
    clean_sql = re.sub(r"--.*?\n", "\n", sql)
    statements = [stmt.strip() for stmt in clean_sql.split(";") if stmt.strip()]

    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))


def init_schema(
    engine: Engine,
    schema_path: str = "sql/schema.sql",
    create_analytical_views: bool = True,
    views_path: str = "sql/views.sql",
) -> None:
    """Execute schema.sql file to create/reset tables, and optionally create views.

    Why: Ensures the database schema matches what we expect before ingestion.
    Called manually or on first run; not called during normal ingestion to
    avoid dropping data.
    """
    _execute_sql_file(engine, schema_path)
    logger.info("Schema initialized from %s", schema_path)

    if create_analytical_views:
        create_views(engine, views_path=views_path)


def create_views(engine: Engine, views_path: str = "sql/views.sql") -> None:
    """Execute views.sql to create analytical views."""
    _execute_sql_file(engine, views_path)
    logger.info("Analytical views created from %s", views_path)


def load_aggregated_to_db(
    engine: Engine,
    df: pd.DataFrame,
    year_month: str,
    cleaning_report_dict: dict,
) -> int:
    """Insert aggregated daily data into Postgres with upsert (ON CONFLICT).

    Why upsert: If we re-run ingestion for the same month, existing rows get
    updated instead of causing duplicate key errors. This makes the pipeline
    idempotent — you can run it multiple times safely.

    Args:
        engine: SQLAlchemy engine.
        df: Aggregated DataFrame with daily_trips columns.
        year_month: String like '2024-01' for the ingestion log.
        cleaning_report_dict: Cleaning statistics to store in the log.

    Returns:
        Number of rows upserted.
    """
    if df.empty:
        logger.warning("No rows to insert for %s", year_month)
        return 0

    upsert_sql = text("""
        INSERT INTO daily_trips
            (trip_date, pickup_borough, payment_type, vendor_id,
             trip_count, total_revenue, avg_fare, avg_distance, avg_tip_pct)
        VALUES
            (:trip_date, :pickup_borough, :payment_type, :vendor_id,
             :trip_count, :total_revenue, :avg_fare, :avg_distance, :avg_tip_pct)
        ON CONFLICT ON CONSTRAINT uq_daily_trips
        DO UPDATE SET
            trip_count     = EXCLUDED.trip_count,
            total_revenue  = EXCLUDED.total_revenue,
            avg_fare       = EXCLUDED.avg_fare,
            avg_distance   = EXCLUDED.avg_distance,
            avg_tip_pct    = EXCLUDED.avg_tip_pct
    """)

    # Convert DataFrame to list of dicts for parameterized insert
    records = df.to_dict("records")

    # Replace NaN with None for SQL NULLs
    for rec in records:
        for key, val in rec.items():
            if pd.isna(val):
                rec[key] = None

    with engine.begin() as conn:
        conn.execute(upsert_sql, records)

    logger.info("Upserted %d rows for %s", len(records), year_month)

    # Log this ingestion
    log_sql = text("""
        INSERT INTO ingestion_log (year_month, rows_ingested, rows_dropped, cleaning_report)
        VALUES (:year_month, :rows_ingested, :rows_dropped, CAST(:cleaning_report AS jsonb))
        ON CONFLICT (year_month)
        DO UPDATE SET
            rows_ingested   = EXCLUDED.rows_ingested,
            rows_dropped    = EXCLUDED.rows_dropped,
            ingested_at     = NOW(),
            cleaning_report = EXCLUDED.cleaning_report
    """)

    rows_dropped = cleaning_report_dict.get("input_rows", 0) - cleaning_report_dict.get(
        "output_rows", 0
    )
    with engine.begin() as conn:
        conn.execute(
            log_sql,
            {
                "year_month": year_month,
                "rows_ingested": len(records),
                "rows_dropped": rows_dropped,
                "cleaning_report": json.dumps(cleaning_report_dict),
            },
        )

    logger.info("Ingestion log updated for %s", year_month)
    return len(records)


def get_ingested_months(engine: Engine) -> list[str]:
    """Return list of year_month strings already in the ingestion log.

    Why: Used to skip already-ingested months for faster re-runs.
    """
    with engine.connect() as conn:
        result = conn.execute(text("SELECT year_month FROM ingestion_log ORDER BY year_month"))
        return [row[0] for row in result]
