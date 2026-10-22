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

---

## Phase 2 — SQL Views & Analytical Baseline Metrics

### 3-Sentence Summary
We built a production-grade analytical SQL layer featuring 6 database views that compute citywide KPI totals, dimensional market shares (borough, payment, vendor), and trailing baseline metrics. Using standard SQL window functions (`AVG(...) OVER (ORDER BY trip_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)`) and `LAG()`, we compute 7-day and 28-day rolling averages and Week-over-Week (WoW) lags directly in the database engine. We also implemented a unified segment contribution view that feeds mathematical drop attribution percentages directly into our upcoming Root-Cause Analysis engine.

### 5 Likely Interview Questions

**Q1: What is the difference between `ROWS` and `RANGE` in SQL window functions?**
A: `ROWS` counts a fixed physical number of rows before or after the current row, regardless of duplicate or missing values (e.g., `ROWS BETWEEN 6 PRECEDING AND CURRENT ROW` always examines exactly up to 7 rows). `RANGE` considers logical values within an offset (e.g., `RANGE BETWEEN INTERVAL '6 days' PRECEDING AND CURRENT ROW`). `ROWS` is universally supported, predictable, and faster when the time series is continuous.

**Q2: How do you correctly calculate a weighted average when aggregating pre-aggregated rows?**
A: You cannot take the simple average of averages—that produces mathematically biased results. For example, for tip percentage, we multiply each segment's average tip percentage by its trip count, sum those products, and divide by the sum of trip counts (excluding cash trips where tip is untracked): `SUM(avg_tip_pct * trip_count) / NULLIF(SUM(CASE WHEN avg_tip_pct IS NOT NULL THEN trip_count ELSE 0 END), 0)`.

**Q3: Why compute rolling baselines and Week-over-Week differences in SQL rather than purely in pandas?**
A: Moving business logic and transformations closer to the data storage reduces data transfer and makes baseline metrics queryable by any downstream consumer (FastAPI, Grafana/BI dashboards, reporting scripts) without re-implementing pandas rolling window logic. It also ensures consistent mathematical definitions across both offline ML and online inference.

**Q4: How does your system handle the "cold start" period for the first 7 days in rolling metrics?**
A: For `LAG(total_trips, 7)`, the first 7 days naturally return `NULL` because no prior-week comparison exists. For `AVG(total_trips) OVER (ORDER BY trip_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)`, SQL dynamically computes the mean over available preceding rows (e.g. Day 1 averages 1 day, Day 2 averages 2 days) until 7 rows are available. Our downstream anomaly detection code explicitly checks for `NULL` prior-week values to avoid false anomaly flags during cold starts.

**Q5: How does the unified RCA view enable segment drop attribution across dimensions?**
A: By unioning borough, payment type, and vendor dimensions into a uniform schema `(trip_date, dimension_type, segment_name, segment_trips, trip_share_pct)`, our RCA query can compare any target anomaly date with its corresponding day from the prior week. It computes each segment's trip delta ($\Delta_{\text{segment}}$) and divides it by the total citywide drop ($\Delta_{\text{city}}$) to rank which segment drove the largest percentage of the drop.

### One Thing That Could Go Wrong
**Missing calendar dates in `ROWS` windowing:** `ROWS BETWEEN 6 PRECEDING AND CURRENT ROW` operates on row positions, not calendar dates. If the pipeline ever missed a date entirely (for example, if data ingestion failed for a single Tuesday), the 7-row window would span 8 calendar days, slightly distorting day-of-week alignment. To make this bulletproof in enterprise systems, we would join against a continuous calendar date dimension table (`dim_calendar`).

---

## Phase 3 — Time-Series Demand Forecasting

### 3-Sentence Summary
We developed and backtested three distinct forecasting architectures (Day-of-Week + Momentum Baseline, Meta Prophet, and LightGBM Regressor) behind a shared `BaseForecaster` interface to predict expected daily taxi demand. We engineered leak-free lag features ($t-1$ through $t-28$), shifted rolling statistics, cyclical calendar features, and official US/NYC holiday indicators. Models were trained and evaluated using strict chronological train/test splits, tracked with MLflow, and scored on MAE, RMSE, MAPE, and WAPE to create an objective leaderboard.

### 5 Likely Interview Questions

**Q1: Why did you use a chronological train/test split instead of standard K-fold cross-validation?**
A: Standard K-fold randomly shuffles data, allowing future observations to be used to predict past observations. In time-series production environments, you only ever predict into the future given past history. A temporal split (e.g. 2024 train, 2025 test) prevents future information leakage and provides a realistic estimate of out-of-sample generalization error.

**Q2: How did you prevent target leakage when constructing lag and rolling window features?**
A: All rolling features (7-day and 28-day moving means and standard deviations) were calculated on `total_trips.shift(1)` rather than `total_trips`. If you calculate `df["total_trips"].rolling(7).mean()` on unshifted data, today's actual target volume is included in today's feature, causing catastrophic target leakage and false 0% training errors.

**Q3: Why is WAPE often preferred over MAPE in demand forecasting and supply chain?**
A: MAPE divides each absolute error by the true volume ($|y - \hat{y}| / y$). On low-volume days (like severe weather days or major holidays), a small numerical error produces massive percentage errors that unfairly distort the mean. WAPE divides the total absolute error by total true volume ($\sum |y - \hat{y}| / \sum y$), weighting each day by its business significance.

**Q4: How do you generate upper and lower prediction bounds for point forecasters like LightGBM?**
A: Point forecasters output a single expected value $\hat{y}$. To establish statistical prediction intervals, we calculate the standard deviation of in-sample training residuals ($\sigma_{\text{res}}$). Assuming Gaussian or near-Gaussian residual errors, the $95\%$ prediction interval is $[\hat{y} - 1.96\sigma_{\text{res}}, \hat{y} + 1.96\sigma_{\text{res}}]$, clipped at zero to guarantee physically valid trip counts. (Alternatively, quantile regression with pinball loss can predict separate percentiles).

**Q5: What are the key architectural tradeoffs between Prophet and LightGBM for demand forecasting?**
A: Prophet is an interpretable additive model that excels at decomposable trend changepoints, annual seasonality, and built-in calendar holidays with minimal feature engineering. LightGBM is a gradient boosted decision tree model that excels at tabular non-linear interactions and autoregressive lag patterns ($t-1, t-7, t-14, t-28$) with lightning-fast inference (<5ms). Having both allows comparison against an empirical baseline.

### One Thing That Could Go Wrong
**Tree-based extrapolation limits:** Tree models like LightGBM split on feature thresholds and cannot extrapolate a trend above the maximum target value seen during training. If NYC taxi volume experienced sustained post-pandemic growth exceeding 2024 peak levels, LightGBM would predict flat maximum values unless trend detrending or differencing was applied beforehand. Prophet handles global linear/logistic trend extrapolation more naturally.
