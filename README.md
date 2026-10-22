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
- [ ] **Phase 3:** Forecasting (3 models)
- [ ] **Phase 4:** Anomaly detection (3 detectors)
- [ ] **Phase 5:** Root-cause ranking
- [ ] **Phase 6:** FastAPI endpoints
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

# 6. Run tests
pytest tests/ -v
```

## Project Structure

```
nyc-taxi-kpi-anomaly-rca/
├── data/raw/              # DVC-tracked, gitignored
├── data/processed/
├── sql/
│   └── schema.sql         # Aggregated fact table + ingestion log
├── src/pipeline/
│   ├── config.py           # Centralized env-var configuration
│   ├── download.py         # Data download with availability check
│   ├── inspect_schema.py   # Parquet schema inspection tool
│   ├── clean.py            # Documented cleaning rules
│   ├── aggregate.py        # Daily aggregation by borough/payment/vendor
│   ├── db.py               # Postgres connection and upsert logic
│   └── run_ingestion.py    # Main pipeline orchestrator
├── src/models/             # (Phase 3-4)
├── src/rca/                # (Phase 5)
├── src/api/                # (Phase 6)
├── tests/
│   ├── test_clean.py       # 11 tests for cleaning rules
│   ├── test_aggregate.py   # 6 tests for aggregation logic
│   └── test_download.py    # 4 tests for URL construction
├── docs/
│   ├── decisions.md        # Design decisions with tradeoffs
│   └── interview_notes.md  # Interview prep with Q&A
├── docker-compose.yml
├── Makefile
├── requirements.txt
└── pyproject.toml          # ruff + pytest config
```

## Tech Stack

Python 3.11+ · pandas · pyarrow · PostgreSQL · SQLAlchemy · scikit-learn · LightGBM · Prophet · MLflow · DVC · FastAPI · Docker

## License

MIT
