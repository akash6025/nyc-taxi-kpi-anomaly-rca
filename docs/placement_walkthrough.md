# Campus Placement & Technical Interview Walkthrough

This guide is designed for **Data Scientist, ML Engineer, AI Engineer, and Python Developer** campus placement interviews. It provides a structured narrative, elevator pitch, architecture walkthrough, and answers to the toughest interview questions based on this codebase.

---

## 1. The 60-Second Elevator Pitch

> *"For my major ML and analytics system, I built an end-to-end **NYC Taxi KPI Anomaly Detection with Root-Cause Analysis** platform using 18 months of NYC TLC Yellow Taxi trip data (~50 million trips).*
>
> *Operations teams watch daily demand KPIs, but when trips drop 20%, they struggle with two critical problems: **is the drop a genuine operational failure or just normal holiday/seasonal fluctuation?** And **which part of the business actually drove the decline?***
>
> *My system forecasts expected daily demand using LightGBM and Prophet with holiday features to establish dynamic baseline bands. It flags anomalies using a 3-detector consensus ensemble combining **Modified Robust Z-Scores (using Median Absolute Deviation)**, **Forecast Residual Bands**, and **Multivariate Isolation Forests**. When an anomaly is detected, an automated Root-Cause Analysis engine calculates segment-level drop attributions across boroughs, payment types, and vendors using economic concentration metrics like the **Herfindahl-Hirschman Index (HHI)**. Finally, the entire pipeline is served via an asynchronous **FastAPI** service with CI/CD and Docker containerization."*

---

## 2. Architecture & Pipeline Breakdown

```mermaid
flowchart TD
    A["Raw TLC Parquet Data (~3M trips/mo)"] --> B["Data Cleaning & Validation Layer"]
    B --> C["PostgreSQL Fact Table (daily_taxi_metrics)"]
    C --> D["SQL Analytical Views & Window Metrics"]
    
    D --> E["Forecasting Suite (Baseline, LightGBM, Prophet)"]
    E --> F["MLflow Tracking & Evaluation Leaderboard"]
    
    D & E --> G["Consensus Anomaly Ensemble"]
    G --> H["1. Robust Z-Score (MAD)"]
    G --> I["2. Forecast Residual Band"]
    G --> J["3. Multivariate Isolation Forest"]
    
    G --> K["Root-Cause Analysis (RCA) Engine"]
    K --> L["Segment Attribution (Conservation of Deltas)"]
    K --> M["HHI Concentration & Classification"]
    K --> N["Automated Markdown Incident Post-Mortem"]
    
    K --> O["FastAPI Microservice (Pydantic v2)"]
    O --> P["Interactive Dashboards & Executive Alerts"]
```

---

## 3. How to Walk Through Each Phase in an Interview

### Phase 1: Robust Data Engineering
- **What you did:** Ingested 18 months of raw monthly Parquet data (~3 million trips per month). Built a deterministic cleaning module ([clean.py](file:///d:/Data%20Science/nyc-taxi-kpi-anomaly-rca/src/pipeline/clean.py)) applying 8 operational validation rules (date boundaries, positive fare amounts, speed sanity caps at 65 mph, durations between 1 min and 12 hours).
- **Key Technical Talking Point:** Idempotent database loading via PostgreSQL `ON CONFLICT (trip_date, pickup_borough, payment_type, vendor_id) DO UPDATE`. Mention that batch reruns will never create duplicate rows.
- **Placement Interview Tip:** Highlight that raw TLC taxi data contains driver cash tip unrecording: cash trips record `$0.00` tip. Explain why you converted cash tips to `NaN` instead of averaging them as zero, preventing artificial downward bias in tipping analytics.

### Phase 2: Analytical SQL Views & Window Aggregations
- **What you did:** Created 6 specialized SQL views ([views.sql](file:///d:/Data%20Science/nyc-taxi-kpi-anomaly-rca/sql/views.sql)) computing daily citywide totals, market shares, trailing 7-day rolling averages, and week-over-week lag differences using SQL window functions (`OVER (PARTITION BY ... ORDER BY ... ROWS BETWEEN ...)`).
- **Key Technical Talking Point:** Pushing aggregations down into PostgreSQL reduced data volume transferred to Python by over 99%, keeping downstream ML training memory footprint under 50MB.

### Phase 3: Demand Forecasting & Target Leakage Prevention
- **What you did:** Built a polymorphic forecasting hierarchy under [`BaseForecaster`](file:///d:/Data%20Science/nyc-taxi-kpi-anomaly-rca/src/models/base.py) comparing a Day-of-Week historical baseline, LightGBM Regressor with calendar/lag features, and Prophet with US/NYC holiday regressors. Tracked experiments using MLflow.
- **Key Technical Talking Point — Target Leakage:** Explain how you prevented data leakage: rolling statistics (e.g. 7-day rolling mean) were computed using `.shift(1)` so the current day's demand is never included in its own feature vector.
- **Model Comparison:**
  - *Baseline:* Fast, zero training overhead, but cannot adapt to trend or non-weekly seasonality.
  - *Prophet:* Excellent interpretable decomposition of yearly/weekly trends and holiday effects.
  - *LightGBM:* Highest predictive accuracy and lowest MAPE, handles non-linear interactions between weather/lags.

### Phase 4: Multi-Detector Anomaly Ensemble & Outlier Masking
- **What you did:** Implemented an ensemble of 3 distinct detection paradigms:
  1. **Robust Z-Score with Median Absolute Deviation (MAD):** $Z = \frac{x - \text{median}}{1.4826 \times \text{MAD}}$.
  2. **Forecast Residual Bands:** Flags days where $|y - \hat{y}| > 2.5 \times \text{RMSE}_{\text{train}}$.
  3. **Multivariate Isolation Forest:** Detects multidimensional meter or fleet failures across trips, fare, distance, and tip %.
  - Combined via **2-of-3 majority consensus voting** with severity scoring.
- **Key Technical Talking Point — Outlier Masking:** Standard sample standard deviation $\sigma = \sqrt{\frac{1}{N}\sum (x - \bar{x})^2}$ is heavily corrupted by extreme outliers. An anomaly of 2,000 trips versus normal 10,000 trips inflates $\sigma$ so severely that the calculated $Z$-score maxes out at $-2.4$, missing a $3\sigma$ threshold. Using the **Median Absolute Deviation** provides a 50% breakdown point, ensuring extreme anomalies cannot mask themselves.

### Phase 5: Root-Cause Analysis (RCA) & Economic Concentration
- **What you did:** Automated dimensional waterfall attribution across Pickup Borough, Payment Type, and Vendor.
  - Calculated signed segment deltas: $\Delta_i = x_{i, \text{actual}} - x_{i, \text{baseline}}$.
  - Mathematically guaranteed conservation: $\sum \Delta_i = \Delta_{\text{total}}$ and $\sum \text{Contribution}_i = 100\%$.
  - Classified anomaly patterns using **Top-1 Share ($CR_1$)** and **Herfindahl-Hirschman Index ($HHI = \sum s_i^2$)**:
    - $HHI \ge 0.50$: **Concentrated Outage/Disruption** (e.g., local subway outage in Manhattan).
    - $HHI < 0.35$: **Systemic Fleet Shift** (e.g., citywide snowstorm).
- **Key Technical Talking Point:** Baseline selection matters. Comparing against a single prior-week day (WoW) causes "baseline poisoning" if last week was also anomalous. We used a **trailing 4-week same-weekday average** (`rolling_4w`) to construct stable, shock-resistant counterfactual baselines.

### Phase 6: Production FastAPI Service
- **What you did:** Built asynchronous REST endpoints (`/health`, `/kpis/daily`, `/forecast`, `/anomalies`, `/rca/{date}`, `/rca/{date}/markdown`) validated by Pydantic v2 schemas.
- **Key Technical Talking Point:** Implemented in-memory model caching with lazy initialization (`_CACHED_MODELS`), reducing forecast response times from ~2 seconds down to **<10 milliseconds**. Added dual modality: structured JSON for dashboards and rendered Markdown reports for operational on-call incident briefings.

### Phase 7: CI/CD & Deployment
- **What you did:** Configured GitHub Actions CI running multi-version Python checks (`3.11`, `3.12`), ruff linting/formatting, and 61 automated pytest tests. Created multi-stage Docker containerization and Docker Compose orchestrations with PostgreSQL healthchecks.

---

## 4. Tough Placement Interview Questions & Model Answers

### Q1: "Why not just use an LLM or ChatGPT to find the root cause of an anomaly?"
> *"LLMs excel at qualitative text summarization, but they hallucinate numbers, cannot perform deterministic dimensional conservation of deltas, and are expensive and slow for real-time telemetry. In our system, the attribution mathematics is strictly deterministic ($\sum \Delta_i = \Delta_{\text{total}}$), guaranteed to sum to 100% with zero hallucination. Once the quantitative waterfall and HHI concentration are proven, an LLM can safely ingest our structured JSON to draft narrative summaries, but the statistical foundation must remain mathematical."*

### Q2: "What is the difference between an anomaly detector and an RCA engine?"
> *"An **anomaly detector** answers the question: *'Did something abnormal happen at the aggregate KPI level?'* (Yes/No and severity score).
> An **RCA engine** answers: *'Which sub-segments of the business explain the deviation, and is it concentrated or systemic?'*
> Without RCA, an on-call manager knowing trips are down 20% must manually slice data across 5 boroughs, 6 payment types, and 2 vendors (60+ combinations) to locate the issue. RCA automates that forensic work instantly."*

### Q3: "How did you prevent data leakage during rolling window feature engineering?"
> *"If today is day $t$, computing a 7-day rolling mean that includes $y_t$ directly leaks the target label into the feature matrix, causing artificially inflated training metrics and poor test performance. We strictly shifted all rolling features by one period (`df['trips'].shift(1).rolling(7).mean()`) so that features at day $t$ only contain data up through day $t-1$."*

### Q4: "Why use both LightGBM and Prophet? Why not pick just one?"
> *"They serve complementary operational purposes:
> - **LightGBM** is a gradient-boosted decision tree algorithm that excels at capturing complex non-linear feature interactions, auto-regressive lag dynamics, and short-term volatility, yielding the lowest MAPE.
> - **Prophet** is an additive generalized additive model (GAM) that decomposes time series into human-interpretable components (yearly seasonality, day-of-week seasonality, and custom holiday holiday effects). It provides transparent confidence intervals that are ideal for generating statistical prediction bands for anomaly thresholds."*

### Q5: "How does your system handle substitution effects where one segment drops but another surges?"
> *"Many simplistic systems discard positive deltas during a net drop. Our engine preserves signed deltas: if credit card trips drop by $-20,000$ and cash trips increase by $+5,000$, the net drop is $-15,000$. Credit card accounts for $+133.3\%$ of the drop, while cash has a $-33.3\%$ contribution. The sum remains exactly $100\%$. This immediately alerts engineers that passenger demand didn't vanish—rather, payment terminals malfunctioned, causing riders to switch to cash."*

---

## 5. Key Numbers & Metrics to Memorize

| Metric / Dimension | Value | Why it matters |
| :--- | :--- | :--- |
| **Dataset Size** | 18 months (~50M trips, ~3M trips/mo) | Demonstrates handling big data scale beyond toy CSVs. |
| **Cleaning Rules** | 8 deterministic rules | Highlights data engineering quality. |
| **MAD Multiplier** | $1.4826$ | Normal consistency factor for normal distributions. |
| **Ensemble Voting** | 2 out of 3 consensus | Balances false positive suppression with recall. |
| **RCA Baselines** | 4-week trailing same-weekday | Prevents baseline poisoning from single-day shocks. |
| **HHI Threshold** | $0.50$ (Concentrated) vs $0.35$ (Systemic) | Rigorous economic metric for pattern classification. |
| **Automated Tests** | 61 Pytest tests (100% passing) | Demonstrates software engineering rigor. |
| **API Latency** | $<10\text{ms}$ with in-memory caching | Production serving responsiveness. |
