# NYC Taxi KPI Anomaly Detection with Root-Cause Analysis

An end-to-end ML system that forecasts daily NYC yellow taxi demand, flags anomalous days, and ranks which business segments (borough, payment type, vendor) explain the deviation.

## Problem Statement

Operations teams monitoring daily KPIs face two challenges:
1. **Is today's drop real?** Demand varies by day-of-week, holidays, and season, making it hard to judge whether a drop is abnormal.
2. **What caused it?** Even if a drop is flagged, finding which segment of the business drove it is manual work.

This system automates both: it forecasts expected daily trip counts, flags statistically significant deviations, and produces a ranked root-cause breakdown.

## Status

- [x] **Phase 1:** Setup, ingestion pipeline, data cleaning
- [x] **Phase 2:** SQL views and analysis queries
- [x] **Phase 3:** Forecasting (3 models)
- [x] **Phase 4:** Anomaly detection (3 detectors)
- [x] **Phase 5:** Root-cause ranking
- [x] **Phase 6:** FastAPI endpoints
- [ ] **Phase 7:** CI/CD, documentation, deployment guide

## Dataset

[NYC TLC Yellow Taxi Trip Records](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) — monthly Parquet files (~3M rows each) plus [Taxi Zone Lookup CSV](https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv).

Target window: **January 2024 – June 2025** (18 months).

## Quick Start

```bash
# 1. Clone and set up
git clone <repo-url>
cd nyc-taxi-kpi-anomaly-rca
cp .env.example .env
python -m venv .venv
.venv\Scripts\activate    # Windows
pip install -r requirements.txt

# 2. Start Postgres
docker compose up -d

# 3. Check data availability
python src/pipeline/download.py --check-only

# 4. Download data (after confirming)
python src/pipeline/download.py

# 5. Run ingestion
python src/pipeline/run_ingestion.py --init-schema

# 6. Run test suite (61 tests)
pytest tests/ -v

# 7. Start FastAPI service & explore Swagger UI (http://localhost:8000/docs)
uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload
```

## Project Structure

```
nyc-taxi-kpi-anomaly-rca/
├── data/raw/              # DVC-tracked, gitignored
├── data/processed/
├── sql/
│   ├── schema.sql         # Aggregated fact table + ingestion log
│   └── views.sql          # Analytical views & baseline metrics
├── src/pipeline/
│   ├── config.py          # Centralized env-var configuration
│   ├── download.py        # Data download with availability check
│   ├── inspect_schema.py  # Parquet schema inspection tool
│   ├── clean.py           # Documented cleaning rules
│   ├── aggregate.py       # Daily aggregation by borough/payment/vendor
│   ├── db.py              # Postgres connection and upsert logic
│   ├── queries.py         # Analytical queries & DataFrame loaders
│   └── run_ingestion.py   # Main pipeline orchestrator
├── src/models/            # Forecasting & Anomaly Detection
│   ├── base.py            # Abstract BaseForecaster interface
│   ├── baseline_forecaster.py
│   ├── lightgbm_forecaster.py
│   ├── prophet_forecaster.py
│   ├── train.py           # MLflow experiment training pipeline
│   ├── evaluate.py        # Forecasting evaluation & leaderboard
│   ├── statistical_detector.py
│   ├── residual_detector.py
│   ├── isolation_forest_detector.py
│   ├── anomaly_detector.py # Consensus ensemble detector
│   └── run_anomaly_detection.py
├── src/rca/               # Root-Cause Analysis Engine
│   ├── attribution.py     # Waterfall attribution deltas
│   ├── ranker.py          # HHI concentration & classification
│   ├── report.py          # JSON & Markdown incident reports
│   └── run_rca.py         # RCA CLI runner
├── src/api/               # FastAPI Production Service
│   ├── schemas.py         # Pydantic v2 typed request/response models
│   └── main.py            # REST endpoints (/health, /kpis, /forecast, /anomalies, /rca)
├── tests/                 # 61 Automated Pytest Unit & Integration Tests
│   ├── test_clean.py
│   ├── test_aggregate.py
│   ├── test_download.py
│   ├── test_views.py
│   ├── test_forecasting.py
│   ├── test_anomalies.py
│   ├── test_rca.py
│   └── test_api.py
├── docs/
│   ├── decisions.md       # Design decisions with tradeoffs (21 decisions)
│   └── interview_notes.md # Interview prep Q&A across all phases
├── docker-compose.yml
├── Makefile
├── requirements.txt
└── pyproject.toml         # ruff + pytest config
```

## Tech Stack

Python 3.11+ · pandas · pyarrow · PostgreSQL · SQLAlchemy · scikit-learn · LightGBM · Prophet · MLflow · DVC · FastAPI · Docker

## License

MIT
