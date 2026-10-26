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

---

## Phase 2 — SQL Analytical Views & Baseline Metrics

### Decision 7: Virtual SQL Views vs Precomputed Physical Tables
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Maintain separate physical summary tables populated via daily cron. (B) Virtual SQL Views on top of `daily_trips`. (C) Materialized views with scheduled refresh. |
| **Choice** | Option B — Virtual SQL Views. |
| **Why** | The underlying `daily_trips` table is compact (~18,000 rows for 18 months). Standard SQL aggregation and window functions execute in <5ms. Virtual views guarantee that any update or re-ingestion in the fact table is instantly reflected in all KPI totals and baselines without cache invalidation logic. |
| **Tradeoff** | Computations run on every query read, but given the small row count (<20K), the execution overhead is negligible compared to cache synchronization complexity. |

### Decision 8: Window Frame Specification (`ROWS` vs `RANGE`)
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) `RANGE BETWEEN INTERVAL '6 days' PRECEDING AND CURRENT ROW`. (B) `ROWS BETWEEN 6 PRECEDING AND CURRENT ROW`. |
| **Choice** | Option B — `ROWS BETWEEN 6 PRECEDING AND CURRENT ROW`. |
| **Why** | `ROWS` framing is deterministic, universally supported across both PostgreSQL and SQLite/DuckDB engines, and explicitly models a 7-day rolling window when dates are continuous. |
| **Tradeoff** | If a calendar day was completely missing from the table, `ROWS 6 PRECEDING` would take the previous 6 records rather than 6 calendar days. Our ingestion pipeline guarantees continuous daily records for all active dates. |

### Decision 9: Unified RCA Contribution View via UNION ALL
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) 3 separate queries in Python for borough, payment, and vendor drops. (B) A single polymorphic view `vw_segment_daily_contribution` uniting dimensions. |
| **Choice** | Option B — Single unified view. |
| **Why** | Allows the RCA engine to fetch and rank root causes across all three dimensions simultaneously in a single indexed query. Provides a standardized interface `(trip_date, dimension_type, segment_name, segment_trips, trip_share_pct)` for anomaly attribution. |
| **Tradeoff** | Combines heterogeneous categories into a single column, requiring consumers to filter by `dimension_type` if dimensional isolation is desired. |

---

## Phase 3 — Time-Series Demand Forecasting

### Decision 10: Multi-Model Architecture (Baseline vs Prophet vs LightGBM)
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Only LightGBM. (B) Only Prophet. (C) 3-tier suite: Heuristic Baseline + Prophet + LightGBM. |
| **Choice** | Option C — 3-tier model suite under an abstract interface `BaseForecaster`. |
| **Why** | In real ML engineering and placement interviews, one must prove that complex ML outperforms simple heuristics. The Day-of-Week baseline provides a zero-maintenance benchmark; Prophet explicitly decomposes holiday and seasonal cycles; LightGBM captures non-linear tabular interactions with fast inference. |
| **Tradeoff** | Requires maintaining three training pipelines and model wrappers instead of a single algorithm. |

### Decision 11: Target Leakage Prevention in Feature Engineering
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Direct rolling window on target `y.rolling(7).mean()`. (B) Shifted rolling window `y.shift(1).rolling(7).mean()`. |
| **Choice** | Option B — Strict positive shifts (`shift(1)`) on all rolling statistics and lags. |
| **Why** | In time-series forecasting, calculating rolling mean on today's target includes today's actual volume in today's feature, causing catastrophic target leakage and false near-zero training errors that fail in production. |
| **Tradeoff** | The first 28 days of history have `NaN` values for `lag_28` and must either be backfilled or dropped from training. |

### Decision 12: Primary Metric Selection: WAPE over MAPE
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) MAPE (Mean Absolute Percentage Error). (B) WAPE (Weighted Absolute Percentage Error). (C) RMSE alone. |
| **Choice** | Option B — WAPE as the primary business ranking metric, alongside MAE/RMSE. |
| **Why** | In daily taxi volume, severe drops (e.g. blizzards, major holidays) create small denominators where MAPE artificially explodes even for small absolute errors. WAPE weights errors by true demand volume ($\frac{\sum |y - \hat{y}|}{\sum y}$), reflecting aggregate business accuracy. |
| **Tradeoff** | WAPE is less universally recognized by non-technical stakeholders than standard percentage error, so we present both in reports. |

---

## Phase 4 — Anomaly Detection Engine

### Decision 13: 3-Tier Multi-Method Anomaly Detection Suite
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Only forecast residual thresholding. (B) Only Isolation Forest. (C) 3-tier suite: Day-of-Week Robust Z-Score/IQR + Forecast Residual Bands + Multivariate Isolation Forest. |
| **Choice** | Option C — 3-tier detector suite. |
| **Why** | Single-method detectors suffer from distinct blind spots: Z-scores fail during structural trends; residual bands depend on forecaster accuracy; Isolation Forest is unsupervised and cannot assign statistical confidence bounds. The combination covers univariate demand drops, seasonal trend deviations, and multidimensional operational failures (e.g. fare glitches). |
| **Tradeoff** | Higher compute overhead than a single heuristic threshold. |

### Decision 14: Robust Z-Score via Median Absolute Deviation (MAD)
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Standard Gaussian Z-Score $\frac{x - \mu}{\sigma}$. (B) Modified Robust Z-Score $\frac{x - \text{median}}{1.4826 \times \text{MAD}}$. |
| **Choice** | Option B — Modified Robust Z-Score with MAD. |
| **Why** | Extreme outliers contaminate and inflate sample standard deviation $\sigma$ ("outlier masking"), bounding the Z-score and causing severe anomalies to be missed. MAD has a breakdown point of 50%, guaranteeing that severe drops/surges do not distort the dispersion scale. |
| **Tradeoff** | Slightly more expensive to compute than raw sample standard deviation. |

### Decision 15: Ensemble Consensus Voting (2 of 3) and Continuous Severity Scaling
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Union (ANY detector flags $\implies$ anomaly). (B) Intersection (ALL 3 detectors must agree). (C) Majority Consensus (at least 2 of 3 votes) + Strong Residual Override. |
| **Choice** | Option C — Majority Consensus with severity pooling $[0.0, 1.0]$. |
| **Why** | Union generates excessive false alarms, burning out operations teams. Intersection misses subtle multi-metric anomalies. A 2-of-3 majority consensus balances precision and recall, while pooled severity scores allow downstream consumers (and RCA) to prioritize high-impact disruptions. |
| **Tradeoff** | Borderline events with exactly 1 vote are silenced unless the model residual breach is severe. |

---

## Phase 5 — Root-Cause Analysis (RCA) Engine

### Decision 16: Baseline Reference Selection for Segment Attribution
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Prior week same day (7-day WoW). (B) Trailing 4-week same-weekday average. |
| **Choice** | Option B as primary (`rolling_4w`), with Option A as secondary fallback. |
| **Why** | If the prior week's matching day was itself anomalous (e.g., Labor Day holiday, severe rainstorm), a single-day WoW comparison compares an anomaly against an anomaly, generating misleading positive or negative segment deltas. A 4-week same-weekday average dampens single-day baseline contamination. |
| **Tradeoff** | Requires 28 days of historical segment depth rather than 7 days. |

### Decision 17: Dimension Concentration Scoring via HHI and Top-1 Share
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Subjective rule-based thresholds. (B) Top-1 Share ($CR_1$) combined with Herfindahl-Hirschman Index ($HHI = \sum s_i^2$). |
| **Choice** | Option B — Economic concentration indices. |
| **Why** | Automatically differentiates between **"Concentrated Disruptions"** (e.g. single-borough subway closure where Manhattan is 90% of the drop) and **"Systemic Fleet Shifts"** (e.g. citywide blizzard where all boroughs drop equally with low HHI). |
| **Tradeoff** | Requires explaining HHI intuition in reports (we translate it into an executive-friendly label). |

### Decision 18: Handling Offsetting Sub-Segment Movement
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Exclude positive segments during a drop. (B) Include full waterfall where $\sum \Delta_i = \Delta_{\text{total}}$, allowing negative contribution percentages for gaining segments. |
| **Choice** | Option B — Full conservation of deltas ($\sum \text{Contribution}_i = 100\%$). |
| **Why** | In real business operations, a drop in one segment often drives substitution into another (e.g., Credit Card terminal failure causing Cash trips to surge). Full conservation preserves the true net business impact. |
| **Tradeoff** | Gaining segments have negative contribution percentages to a drop, which must be clearly labeled in UI/reports. |

### Decision 19: FastAPI + Pydantic v2 Schema Validation for Production Serving
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Flask or lightweight WSGI with ad-hoc dictionary serialization. (B) FastAPI with strict Pydantic v2 schemas and OpenAPI/Swagger documentation. |
| **Choice** | Option B — FastAPI with typed Pydantic models and input parameter validation. |
| **Why** | FastAPI delivers asynchronous performance, automated request validation (`Query(ge=..., le=...)`, `Literal[...]`), and generates interactive Swagger/Redoc API documentation out-of-the-box, ensuring robust contract communication with frontend dashboards and incident response tools. |
| **Tradeoff** | Adds FastAPI, Pydantic, and Uvicorn runtime dependencies over minimal WSGI scripts. |

### Decision 20: In-Memory Forecaster Caching for Sub-10ms Inference
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Refit models or reload weights from disk on every incoming HTTP forecast request. (B) In-memory lazy model caching dictionary (`_CACHED_MODELS`). |
| **Choice** | Option B — In-memory caching with lazy initialization. |
| **Why** | Refitting LightGBM or Prophet per HTTP request incurs 500ms–2s latencies, making downstream dashboards sluggish. Caching warm fitted estimators in memory provides sub-10ms response times for operational users. |
| **Tradeoff** | Consumes worker RAM for model state; in multi-worker production deployments, models can also be serialized to Redis or an MLflow model registry. |

### Decision 21: Dual Output Modality (Structured JSON vs Rendered Markdown Reports)
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) JSON-only endpoints, requiring clients to format human-readable summaries. (B) Dual endpoints: `/rca/{date}` (typed JSON for programmatic dashboards) and `/rca/{date}/markdown` (rendered markdown for Slack, email, or executive briefings). |
| **Choice** | Option B — Dual output format endpoints. |
| **Why** | Operational on-call engineers and analytics managers need immediate, copy-pasteable executive summaries with waterfall tables and bulleted action items for incident response channels without needing custom client-side renderers. |
| **Tradeoff** | Requires maintaining both a Pydantic response serializer and a Markdown rendering template. |

### Decision 22: GitHub Actions Multi-Version Matrix (Python 3.11 & 3.12)
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Single Python version workflow. (B) Matrix testing on Python 3.11 and 3.12 with attached PostgreSQL service container. |
| **Choice** | Option B — Matrix testing with service containers. |
| **Why** | Production enterprise environments often lag behind bleeding-edge Python releases (3.14). Matrix testing across 3.11 (LTS standard for many ML libraries) and 3.12 guarantees broad compatibility and prevents version-specific wheel or dependency breaks before merging. |
| **Tradeoff** | Doubles CI runner compute minutes per pull request. |

### Decision 23: Python 3.11 Slim Base with Native Shared Libraries
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Alpine Linux (`python:3.11-alpine`) for smallest footprint. (B) Debian Slim (`python:3.11-slim`) with explicitly installed system dependencies (`libgomp1`, `gcc`). |
| **Choice** | Option B — Debian Slim (`python:3.11-slim`). |
| **Why** | Alpine Linux uses `musl` libc rather than `glibc`. Complex compiled C/C++ scientific libraries like `lightgbm`, `prophet`, and `pyarrow` lack pre-built `musl` wheels, causing 20+ minute source compilations or outright build crashes in Alpine. Debian Slim provides immediate pre-built binary wheel support while keeping image sizes under ~350MB. |
| **Tradeoff** | Slightly larger base image (~150MB larger than Alpine). |

### Decision 24: Declarative Docker Compose Service Health Dependency Chaining
| Aspect | Detail |
|--------|--------|
| **Options considered** | (A) Simple `depends_on: [postgres]` which only waits for container start, not database readiness. (B) Strict healthcheck dependency `depends_on: {postgres: {condition: service_healthy}}` paired with `pg_isready`. |
| **Choice** | Option B — Strict healthcheck dependency. |
| **Why** | Starting the database container does not mean PostgreSQL is accepting socket connections or has finished running initialization DDL scripts. Without healthcheck chaining, the FastAPI API container attempts immediate connection and crashes on startup. Strict health dependency prevents race conditions. |
| **Tradeoff** | Adds 5–10 seconds to initial `docker compose up` stack launch while waiting for PostgreSQL health verification. |
