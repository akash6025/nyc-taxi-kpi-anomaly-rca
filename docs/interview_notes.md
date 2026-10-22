# Interview Notes

Quick-reference guide for explaining this project in interviews.
Updated after every phase with summaries, likely questions, and honest limitations.

---

## Phase 1 — Setup and Ingestion

### 3-Sentence Summary
We built an automated pipeline that downloads NYC Yellow Taxi trip data (monthly Parquet files with ~3 million rows each), applies documented cleaning rules to filter out invalid records, and aggregates the cleaned data into a daily fact table by pickup borough, payment type, and vendor. The pipeline is idempotent — running it twice for the same month updates rather than duplicates. We used PostgreSQL for storage with proper indexes, and every cleaning step logs how many rows it dropped so we can audit data quality.

### 5 Likely Interview Questions

**Q1: Why did you aggregate before loading into the database?**
A: Each month has ~3 million raw trip records. Loading 18 months = 54M rows into a local Postgres would be slow and we'd only query daily aggregates anyway. Aggregating in pandas first reduces each month to ~1K rows, making queries instant. The tradeoff is losing trip-level ad-hoc queries, but that's not needed for daily KPI monitoring.

**Q2: How do you handle tips for non-credit-card payments?**
A: The TLC data dictionary explicitly says tip_amount is only auto-populated for credit card payments — cash tips are not recorded. If we treated zeros as "no tip," the average tip percentage would be artificially low. Instead, we set tip_amount to NaN for non-credit-card payments so the average is computed only over trips where we actually have tip data.

**Q3: What makes the ingestion idempotent?**
A: We use PostgreSQL's `ON CONFLICT ... DO UPDATE` (upsert) with a unique constraint on (trip_date, pickup_borough, payment_type, vendor_id). If you re-run the pipeline for the same month, it overwrites existing rows instead of creating duplicates. An ingestion_log table tracks which months have been loaded and when.

**Q4: How do you handle schema changes between data years?**
A: TLC added a `cbd_congestion_fee` column starting January 2025. Our pipeline handles this because we only reference the columns we need (pickup datetime, fare, distance, tip, etc.) and ignore any extra columns. The inspect_schema.py script lets us verify the actual schema of any file before processing.

**Q5: Why process one month at a time instead of all at once?**
A: Memory. Each Parquet file is about 3M rows, which is ~500MB in pandas. Loading 18 months at once would need 6+ GB. Processing one at a time keeps peak memory usage manageable on a laptop. Each month is independently cleaned, aggregated, and loaded so a failure in one month doesn't affect others.

### One Thing That Could Go Wrong
**Data drift in TLC schema:** If TLC renames a column (e.g., `tpep_pickup_datetime` → `pickup_datetime`), our cleaning code would crash. We mitigate this with the inspect_schema script and explicit column name references, but we don't have an automated schema validation step. A production system would add a schema contract check before processing.
