# NYC Taxi KPI Anomaly Detection with Root-Cause Analysis

An end-to-end ML system that forecasts daily NYC yellow taxi demand, flags anomalous days, and ranks which business segments (borough, payment type, vendor) explain the deviation.

## Problem Statement

Operations teams monitoring daily KPIs face two challenges:
1. **Is today's drop real?** Demand varies by day-of-week, holidays, and season, making it hard to judge whether a drop is abnormal.
2. **What caused it?** Even if a drop is flagged, finding which segment of the business drove it is manual work.

This system automates both: it forecasts expected daily trip counts, flags statistically significant deviations, and produces a ranked root-cause breakdown.


## Dataset

[NYC TLC Yellow Taxi Trip Records](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) — monthly Parquet files (~3M rows each) plus [Taxi Zone Lookup CSV](https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv).

Target window: **January 2024 – June 2025** (18 months). Currently ingested & benchmarked locally: **January 2024 – April 2024** (4 months, **12,859,320 cleaned trips** across 121 days).

## Quick Start

### Option A: Local Python Environment
```bash
# 1. Clone and set up
git clone <repo-url>
cd nyc-taxi-kpi-anomaly-rca
cp .env.example .env
python -m venv .venv
.venv\Scripts\activate    # On Windows (or source .venv/bin/activate on Linux/macOS)
pip install -r requirements.txt

# 2. Check data availability & download
python src/pipeline/download.py --check-only
python src/pipeline/download.py

# 3. Run ingestion and initialize SQL schema
python src/pipeline/run_ingestion.py --init-schema

# 4. Run automated test suite (61 tests)
pytest tests/ -v

# 5. Start FastAPI development server
uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload
```

### Option B: Docker Compose Single-Command Stack
```bash
# Provision PostgreSQL 16 + FastAPI service with healthchecks
docker compose up --build -d

# Check service health
curl http://localhost:8000/health
```

Explore interactive Swagger UI at: **`http://localhost:8000/docs`**

---

## API Endpoints Reference

| Method | Endpoint | Description | Key Query Parameters |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | System health, database connectivity, model readiness. | None |
| `GET` | `/kpis/daily` | Historical citywide totals (trips, revenue, fare, tip %). | `start_date`, `end_date`, `limit` |
| `GET` | `/forecast` | Demand forecast with confidence intervals. | `model_type` (`baseline`, `lightgbm`, `prophet`), `days_ahead` (1–60) |
| `GET` | `/anomalies` | Detected anomaly records filtered by severity. | `min_severity` (0.0–1.0), `anomaly_type` (`ALL`, `DROP`, `SURGE`), `limit` |
| `GET` | `/rca/{incident_date}` | Structured JSON waterfall attribution and HHI concentration scores. | `baseline_type` (`rolling_4w`, `prior_week`) |
| `GET` | `/rca/{incident_date}/markdown` | Formatted Markdown Root-Cause Incident Report for executive sharing. | `baseline_type` (`rolling_4w`, `prior_week`) |

---

## Real-Data Results & Benchmarks

All results below come from real runs on **12.86M cleaned NYC Yellow Taxi trips (Jan 1 – Apr 30, 2024)**.

### Forecasting Benchmark (Train: Jan–Mar 2024 | Test: Apr 2024, 30 days)

| Model | MAE (Trips) | RMSE (Trips) | MAPE | WAPE | 95% PI Coverage |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **LightGBM** | **6,410.14** | **7,586.16** | **5.54%** | **5.57%** | **86.7%** |
| **Seasonal Naive (DoW)** | 12,555.90 | 14,688.46 | 10.51% | 10.91% | 86.7% |
| **Prophet** *(see note)* | 96,740.21 | 102,029.24 | 84.96% | 84.07% | 3.3% |

> **Honest Limitation:** `ProphetForecaster` enables `yearly_seasonality=True`, which overfits when trained on only 91 days of history (<2 years). LightGBM outperforms both baselines by roughly 2× on 1-month real holdouts.

![Forecast Comparison](docs/images/forecast_comparison.png)

### Real Anomaly Detection & Root-Cause Attribution (Feb 13, 2024 Winter Storm)

Running the 3-detector consensus ensemble on the 121 real days flagged **5 anomalous days**, including the **February 13, 2024 NYC winter storm** (`-33.66%` vs expected, `3/3` detector votes, severity `0.75`). Root-cause attribution against a 4-week same-weekday baseline shows:
- **Citywide Net Drop:** **-29,754 trips (-30.42%)** (68,061 actual vs 97,814 expected)
- **Top Borough Driver:** **Manhattan** accounted for **90.1%** of the decline (**-26,797 trips**, HHI `0.817`)
- **Top Payment Driver:** **Credit Card** accounted for **82.8%** (**-24,645 trips**)

![Detected Anomalies and Feb 13 RCA Breakdown](docs/images/anomaly_rca_storm.png)

---

## System Architecture

```
+-----------------------------------------------------------------+
|                       Data Ingestion Layer                      |
|  - Monthly TLC Parquet Ingestion (January 2024 - June 2025)     |
|  - 8 Deterministic Cleaning Rules & Outlier Filtering           |
|  - Idempotent PostgreSQL Upserts (daily_taxi_metrics)           |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|                 PostgreSQL Analytics & SQL Views                |
|  - Daily Totals (Trips, Revenue, Average Fare, Distance, Tip %) |
|  - Market Share Breakdowns (Borough, Payment Type, Vendor)      |
|  - Baseline Windows (7-Day Rolling Averages, WoW Lags)          |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|                    Machine Learning Suite                       |
|  - Forecasters: Baseline, LightGBM Regressor, Prophet           |
|  - Target Leakage Prevention via 1-Day Lag Shifts               |
|  - MLflow Experiment Tracking & Accuracy Leaderboard            |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|                  Consensus Anomaly Ensemble                     |
|  - Detector 1: Day-of-Week Robust Z-Score with MAD (Outlier Cap)|
|  - Detector 2: Forecast Residual Prediction Bands (2.5x RMSE)   |
|  - Detector 3: Multivariate Isolation Forest (Meter Glitches)   |
|  - Consensus Voting (2-of-3 majority) & Severity Scoring [0, 1] |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|               Root-Cause Analysis (RCA) Engine                  |
|  - Segment-Level Waterfall Attribution (Sum = 100% of Net Drop) |
|  - Trailing 4-Week Same-Weekday Baselines (Shock Resistant)     |
|  - Concentration Scoring: Top-1 Share & HHI Index               |
|  - Pattern Classifier: Concentrated Outage vs Systemic Shift    |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|                    FastAPI Serving Tier                         |
|  - Typed Pydantic v2 Contracts & In-Memory Inference Cache      |
|  - Dual Output: JSON Dashboards & Rendered Markdown Reports     |
|  - GitHub Actions CI (Py 3.11/3.12) & Docker Compose Stack      |
+-----------------------------------------------------------------+

---

## Tech Stack

Python 3.11+ · pandas · pyarrow · PostgreSQL 16 · SQLAlchemy · scikit-learn · LightGBM · Prophet · MLflow · FastAPI · Uvicorn · Docker · GitHub Actions

## License

MIT
