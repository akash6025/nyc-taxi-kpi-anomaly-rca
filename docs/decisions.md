# Design Decisions Log

This document records every significant decision made during the project,
including options considered, why we chose what we chose, and tradeoffs.

---

## Phase 1 — Setup and Ingestion

### Decision 1: Aggregate before loading to Postgres
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Load raw trips (~3M rows/month) into Postgres, aggregate with SQL views. (B) Aggregate in Python, load ~1K rows/month. |
| **Choice** | Option B — aggregate in Python before loading. |
| **Why** | Raw yellow taxi data is ~3M rows per month × 18 months = ~54M rows. Loading all of that into a local Postgres instance is slow and wasteful when we only need daily aggregates. Aggregating in pandas (one month at a time) produces ~500-1000 rows per month, which is trivially fast to query. |
| **Tradeoff** | We lose the ability to do ad-hoc queries on individual trips. If we later need trip-level analysis, we'd need to add a separate raw-data pipeline. |

### Decision 2: Fact table grain — (date, borough, payment_type, vendor)
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Daily only. (B) Daily × borough. (C) Daily × borough × payment × vendor. |
| **Choice** | Option C — full breakdown. |
| **Why** | Root-cause analysis needs segment-level data. If we only stored daily totals, we couldn't determine which borough or payment type caused a deviation. The full breakdown costs very little storage (~18K rows for 18 months) and enables all three RCA dimensions. |
| **Tradeoff** | More complex schema and aggregation logic. Some cells will have very low trip counts (e.g., Staten Island + Voided + Vendor 7) which may produce noisy averages. |

### Decision 3: Handle tip_amount by setting NaN for non-credit-card
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Keep tip_amount as-is (zeros for cash). (B) Set NaN for non-credit-card. (C) Drop non-credit-card rows from tip analysis. |
| **Choice** | Option B — NaN for non-credit-card payments. |
| **Why** | Per TLC data dictionary, `tip_amount` is only auto-populated for credit card payments. Cash tips are NOT recorded. If we left zeros, the average tip percentage would be artificially low because cash trips would drag down the mean. Setting NaN lets pandas/SQL correctly compute `AVG(tip_pct)` only over credit card trips where we have real data. |
| **Tradeoff** | avg_tip_pct will be NULL for non-credit-card segments in the fact table. Consumers must handle NULLs. |

### Decision 4: Idempotent ingestion via ON CONFLICT upsert
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Delete-then-insert for each month. (B) Check if month exists and skip. (C) Upsert with ON CONFLICT. |
| **Choice** | Option C — upsert. |
| **Why** | Safest approach. If cleaning rules change and we re-ingest a month, the data is updated in place. No risk of duplicates and no risk of accidentally deleting data that should be kept. |
| **Tradeoff** | Slightly more complex SQL than a simple INSERT. |

### Decision 5: Target 18 months (Jan 2024 – Jun 2025)
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) 12 months. (B) 18 months. (C) 24 months. |
| **Choice** | 18 months — Jan 2024 through Jun 2025. |
| **Why** | 18 months gives us a full year of training data with yearly seasonality patterns, plus 6 months for validation/test. Going back further risks schema changes. The 2025 data introduces `cbd_congestion_fee` column but our code handles this gracefully (we don't use it). |
| **Tradeoff** | Not quite the full 24 months requested, but recent TLC data availability may limit us. We'll confirm actual availability after download. |

### Decision 6: One month at a time processing
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Load all months into memory at once. (B) Process one month at a time. |
| **Choice** | Option B — one month at a time. |
| **Why** | Each monthly Parquet file is ~3M rows. Loading 18 months at once would require ~6 GB+ of RAM. Processing one at a time keeps peak memory at ~500 MB, making it runnable on laptops. |
| **Tradeoff** | Slightly slower overall (repeated file I/O) but memory-safe. |
