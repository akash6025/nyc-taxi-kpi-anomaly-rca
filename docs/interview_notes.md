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

---

## Phase 4 — Anomaly Detection Engine

### 3-Sentence Summary
We built an ensemble anomaly detection framework uniting three complementary paradigms: Day-of-Week adjusted Robust Z-Scores using Median Absolute Deviation (MAD), ML forecast residual confidence interval breaches, and multi-metric Isolation Forest. By requiring consensus voting (2 of 3 detectors) and scaling severity from 0.0 to 1.0, the system reliably distinguishes legitimate operational drops and surges from ordinary weekend and holiday demand variations. Flagged anomalies are persisted and categorized with directionality (`DROP` vs `SURGE`) to directly feed the Root-Cause Analysis (RCA) pipeline.

### 5 Likely Interview Questions

**Q1: What is "outlier masking" and why does standard Z-score fail on extreme anomalies?**
A: Standard Z-score uses sample mean $\mu$ and standard deviation $\sigma$. When an extreme outlier occurs (e.g. daily trips dropping from 10,000 to 2,000), that single point heavily inflates $\sigma$ and pulls down $\mu$. As a result, the distance $(x - \mu) / \sigma$ is compressed (masked), causing severe outliers to yield Z-scores of only $-2.4$ rather than $-5.0+$. We solve this by using the **Modified Robust Z-Score** with **Median Absolute Deviation (MAD)**, which has a 50% breakdown point and is immune to variance inflation.

**Q2: Why do you adjust statistical rolling windows by day of the week rather than using a continuous 7-day rolling window?**
A: Taxi demand fluctuates dramatically by day of the week: NYC yellow taxi volume on Sunday is typically 30-40% lower than on Friday. A continuous 7-day rolling window averages high-volume Fridays with low-volume Sundays; comparing a Sunday against that 7-day mean causes false "drop" alerts every Sunday, and comparing Friday causes false "surge" alerts. Grouping by day of week normalizes the baseline across identical business conditions.

**Q3: How does the forecast residual detector handle expected holiday demand drops without raising false anomaly alarms?**
A: Purely statistical detectors flag holidays (e.g., Thanksgiving or Christmas Day) as major drops because volume is far below typical weekdays. However, our forecast models (Prophet and LightGBM) explicitly include US/NYC holiday indicators and historical holiday regressors. Because the forecaster already *expects* a 40% drop on Thanksgiving, the actual volume lands comfortably inside the model's $[lower\_bound, upper\_bound]$ prediction band, correctly classifying the day as `NORMAL` rather than an operational crisis.

**Q4: What specific types of operational failures does the multi-metric Isolation Forest catch that volume-only detectors miss?**
A: Univariate detectors only observe total trip count. The multi-metric Isolation Forest simultaneously evaluates `[total_trips, total_revenue, avg_fare_per_trip, avg_distance]`. It detects silent multidimensional bugs: for example, if total trips remain normal (10,000) but payment processing or meter rate card glitches cause average fare to crash to $0.10, Isolation Forest isolates this anomalous multivariate coordinate immediately.

**Q5: How does the ensemble combine votes and severity scores to prevent alert fatigue in operations teams?**
A: Operations teams suffer from "alert fatigue" when noisy detectors fire false alarms on borderline days. Our ensemble implements a **2-of-3 majority voting rule** (requiring agreement across statistical, model-residual, and unsupervised tree methods), with an override for extreme single-model residual breaches (>0.5 severity). The severity score $[0.0, 1.0]$ ranks alerts by operational impact, allowing teams to filter out low-severity fluctuations.

### One Thing That Could Go Wrong
**Consecutive multi-day anomalies causing baseline contamination:** If a major disruption lasts for multiple weeks (e.g., transit strike or severe hurricane season), trailing statistical windows and forecasters will absorb the depressed numbers as training data, gradually shifting the expected baseline downwards. This can cause late-stage anomaly days to be treated as "normal." To prevent this in enterprise architectures, confirmed anomaly dates must be masked or imputated before updating model baselines.

---

## Phase 5 — Root-Cause Analysis (RCA) Engine

### 3-Sentence Summary
We built an automated Root-Cause Analysis (RCA) engine that attributes demand anomalies across three business hierarchies: Pickup Borough, Payment Type, and Vendor. Using trailing 4-week same-weekday baselines, it computes exact segment trip deltas ($\Delta_i$) and drop contribution percentages ($\frac{\Delta_i}{\Delta_{\text{total}}} \times 100\%$), scored via Herfindahl-Hirschman Index (HHI) and Top-1 Concentration Ratio. The engine outputs structured JSON payloads for downstream APIs and executive Markdown incident post-mortems with waterfall tables and tailored operational action items.

### 5 Likely Interview Questions

**Q1: How do you mathematically guarantee that segment-level drop contributions sum to 100% of the overall citywide decline?**
A: By definition, the total dimensional drop is $\Delta_{\text{total}} = \sum_{i=1}^M \Delta_i$. We define each segment's contribution percentage as $\text{Contribution}_i = \frac{\Delta_i}{\Delta_{\text{total}}} \times 100\%$. Summing across all mutually exclusive segments in a dimension yields $\sum_{i=1}^M \frac{\Delta_i}{\Delta_{\text{total}}} \times 100\% = \frac{\Delta_{\text{total}}}{\Delta_{\text{total}}} \times 100\% = 100\%$. This mathematical conservation ensures our waterfall charts balance exactly with the citywide KPI drop without missing trips.

**Q2: Why is a trailing 4-week same-weekday average preferred over a simple 7-day prior-week baseline for root-cause analysis?**
A: A single 7-day prior-week baseline (WoW) is vulnerable to "baseline poisoning." If the prior week's matching day was itself anomalous (for instance, a torrential storm or federal holiday), the prior week's volume was artificially depressed. Comparing against it would either hide a real drop or falsely report an artificial recovery. A trailing 4-week average across identical weekdays dampens isolated shocks and provides an accurate reflection of standard operational demand.

**Q3: How do you programmatically classify whether an anomaly is "concentrated in a single segment" vs "systemic across the entire business"?**
A: We calculate the **Top-1 Concentration Ratio ($CR_1 = \max(s_i)$)** and the **Herfindahl-Hirschman Index ($HHI = \sum s_i^2$)** over positive drop shares $s_i$. If $CR_1 \ge 65\%$ or $HHI \ge 0.50$, the drop is concentrated in a localized segment (e.g., JFK airport shutdown or local street closure), directing teams to targeted interventions. If $HHI < 0.35$ with balanced shares, the drop is systemic (e.g., citywide blizzard, inflation, or macro trend), signaling that local dispatch changes will not fix the issue.

**Q4: How does your attribution engine handle cannibalization or substitution (e.g. cash trips increasing when credit cards drop)?**
A: Our attribution engine preserves signed deltas rather than dropping positive values. If credit card trips drop by $-20,000$ and cash trips increase by $+5,000$ (net drop $-15,000$), Credit Card contribution is $\frac{-20,000}{-15,000} \times 100\% = +133.3\%$, while Cash contribution is $\frac{+5,000}{-15,000} \times 100\% = -33.3\%$. The sum remains exactly $100\%$. This immediately alerts engineers that a substitution effect occurred—suggesting in-vehicle payment terminal offline failures rather than passenger demand destruction.

**Q5: What is the business value of translating raw ML anomaly detection into automated operational action items?**
A: In production analytics and operations centers, alerting someone that "trips dropped by 18%" creates panic without direction. Translating the mathematical root cause into automated prescriptive actions (e.g. *"Dispatch geo-rebalancing incentives to Queens"*, *"Audit VeriFone payment terminal connectivity"*) cuts Mean Time to Resolution (MTTR) from hours to minutes, turning an ML model into an actionable operational decision-support tool.

### One Thing That Could Go Wrong
**Small-base denominator distortion in minor segments:** In low-volume segments (e.g., Staten Island with ~50 trips/day), a tiny natural fluctuation of $\pm 25$ trips represents a massive $\pm 50\%$ relative swing. If an algorithm ranked root causes by relative percentage change alone, minor segments would dominate every alert. We mitigate this by ranking root causes strictly by **absolute trip volume impact** ($\Delta_i$) and drop contribution share.

---

## Phase 6 — Production FastAPI REST Service

### 3-Sentence Summary
We built a production-grade asynchronous REST API using FastAPI and Pydantic v2 to serve historical KPIs, demand forecasts, ensemble anomaly alerts, and root-cause incident analyses. The service implements typed validation contracts, in-memory forecaster caching for sub-10ms inference, resilient database offline fallback, and CORS middleware for frontend dashboards. In addition to typed JSON payloads, the API exposes an executive Markdown post-mortem endpoint (`/rca/{date}/markdown`) ready for immediate operational dissemination during incidents.

### 5 Likely Interview Questions

**Q1: Why choose FastAPI over Flask or Django for serving an ML analytics and anomaly detection system?**
A: FastAPI is built on Starlette and Pydantic, providing native asynchronous ASGI concurrency, automated JSON schema serialization, request validation (`Query(ge=..., le=...)`), and self-documenting interactive Swagger UI (`/docs`) out of the box. For ML services where input validation on dates, model parameters, and forecast horizons is critical, Pydantic prevents silent type errors and invalid inference queries before reaching model code, with minimal overhead and high throughput.

**Q2: How do you handle model inference latency and avoid re-training models on every incoming HTTP forecast request?**
A: We implemented an in-memory forecaster cache (`_CACHED_MODELS`). On the initial request for a specific forecaster (e.g., LightGBM or Prophet), the model is fitted once (or loaded from serialized storage) and cached in worker memory. Subsequent HTTP requests execute pure inference against future date vectors, reducing response times from seconds down to under 10 milliseconds, which is critical for interactive dashboard usability.

**Q3: How does the API service guarantee high availability if the PostgreSQL analytics warehouse experiences an outage?**
A: All endpoints implement resilient fallback patterns (`load_data_from_db_or_sample` and `resolve_data_source`). If PostgreSQL is unreachable or credentials are unconfigured, the service logs a warning, sets `database_status="offline_fallback"` on the `/health` endpoint, and routes queries through high-fidelity synthetic generators or local CSV fallbacks without crashing or returning 500 Internal Server Errors to clients.

**Q4: Why provide both a structured JSON endpoint and a raw Markdown endpoint for Root-Cause Analysis?**
A: Downstream consumers have different operational needs. Frontend analytics dashboards (React/Vue/Streamlit) require structured, strongly-typed JSON (`/rca/{date}`) to render interactive waterfall charts, metric cards, and dimensional breakdown graphs. Meanwhile, on-call incident commanders and operations managers responding to alerts in Slack, Microsoft Teams, or email require immediate, formatted human-readable incident summaries (`/rca/{date}/markdown`) with Markdown tables and bulleted action items without writing client-side rendering code.

**Q5: How do you structure integration tests for FastAPI to ensure high test reliability in CI/CD pipelines?**
A: We use FastAPI's `TestClient` (backed by `httpx`) within Pytest fixtures. Tests validate HTTP status codes, schema adherence, parameter boundary enforcement (e.g., asserting HTTP 422 when `days_ahead=100` exceeds the maximum allowed horizon of 60), and edge cases (e.g., asserting HTTP 404 with structured error details when requesting an out-of-range incident date). Running these tests locally and in CI verifies contract stability without requiring a live web server or network port binding.

### One Thing That Could Go Wrong
**Worker memory bloat with multiple cached heavy forecasters:** If multiple large models (e.g. deep learning sequence models or multi-series Prophet instances) are cached in memory across multiple Uvicorn worker processes (`--workers 4`), each worker process duplicates the model weights in its private address space. In high-concurrency production deployments, this can lead to memory exhaustion (OOM). The solution is either using lightweight tree models like LightGBM, running model inference in a dedicated microservice (or Triton Inference Server / TorchServe), or sharing read-only weights via memory mapping (`joblib.load(mmap_mode='r')`).

---

## Phase 7 — Production CI/CD, Containerization & Deployment

### 3-Sentence Summary
We established an enterprise-grade CI/CD and production deployment infrastructure, including a GitHub Actions automated workflow testing across Python 3.11 and 3.12 with attached PostgreSQL service containers. The entire system is containerized via a multi-stage Dockerfile and orchestrated through Docker Compose with declarative service health dependency checks (`pg_isready`). We documented end-to-end cloud deployment architectures for AWS and GCP alongside a campus placement walkthrough detailing system-level tradeoffs and interview talking points.

### 5 Likely Interview Questions

**Q1: How does your GitHub Actions CI pipeline ensure that regressions are caught before PRs are merged?**
A: Our CI workflow runs on every push and pull request against `main` and `master`. It executes a multi-version Python matrix (`3.11` and `3.12`) to catch compatibility regressions, spins up an isolated PostgreSQL 16 service container with automated health probing, executes `ruff format --check` and `ruff check` for strict linting adherence, and runs the entire 61-test pytest suite. A PR cannot be merged unless all checks pass green.

**Q2: Why did you choose Debian Slim (`python:3.11-slim`) over Alpine Linux (`python:3.11-alpine`) for the production Docker container?**
A: Alpine uses `musl` libc instead of standard GNU `glibc`. Complex compiled scientific packages (`lightgbm`, `prophet`, `pyarrow`) distribute pre-compiled binary wheels built against `glibc` (`manylinux`). In Alpine, `pip` is forced to compile these packages from source, requiring OpenMP and CMake compilers, blowing up build times to over 20 minutes or failing due to musl incompatibilities. Debian Slim includes `glibc`, installs wheels instantly in seconds, and keeps final image sizes lean (~350MB).

**Q3: Why is `depends_on: {postgres: {condition: service_healthy}}` necessary in Docker Compose instead of simple `depends_on: [postgres]`?**
A: Simple `depends_on` only verifies that the PostgreSQL container process has started, not that the database engine is accepting TCP connections or that initialization scripts have finished running. If the FastAPI API container boots simultaneously, its database connection pool throws connection refused errors and exits. Using condition `service_healthy` combined with `pg_isready` guarantees that the API only starts once PostgreSQL is fully initialized and operational.

**Q4: How would you scale this architecture to handle 1,000 requests per second in an enterprise production setting?**
A: We would decouple the stateless API tier from storage and compute:
1. **Container Scaling:** Deploy the FastAPI container on AWS ECS Fargate or Kubernetes behind an Application Load Balancer with horizontal pod autoscaling based on CPU and request latency.
2. **Database Read Replicas:** Route analytical view queries (`/kpis/daily`) to PostgreSQL read replicas using PgBouncer connection pooling.
3. **Model Serving Layer:** Offload heavy model inference to dedicated model servers (Triton or SageMaker endpoints), caching recent predictions in Redis with 1-hour TTLs.

**Q5: How do you design tests to run reliably in both local offline environments and cloud CI/CD pipelines?**
A: We built resilient fallback architectures into our test harnesses. Tests requiring database state use SQLAlchemy engines connected to PostgreSQL when available, but automatically fall back to SQLite or high-fidelity synthetic generators when offline. This ensures that unit tests never produce flaky failures during local offline development while still testing real PostgreSQL behavior in CI and containerized testbeds.

### One Thing That Could Go Wrong
**Docker build cache invalidation on frequent code updates:** If the `COPY . /app` instruction is placed before `RUN pip install -r requirements.txt`, every trivial one-line edit to code or documentation busts Docker's build cache, forcing a complete reinstall of large ML packages (`lightgbm`, `prophet`, `torch`) on every build. We avoid this by copying `requirements.txt` first, running `pip install`, and only then copying application code.
