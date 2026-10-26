# NYC Taxi KPI Anomaly Detection & RCA — Production Deployment Guide

This document describes how to deploy, configure, and maintain the NYC Taxi Demand Forecasting, Anomaly Alerting, and Root-Cause Analysis system across local, Docker, and enterprise cloud environments.

---

## 1. System Topology & Architecture

```
                    +---------------------------+
                    |  NYC TLC Data Repository  |
                    |  (Monthly Parquet Files)  |
                    +-------------+-------------+
                                  |
                                  v (Monthly Ingestion Pipeline)
                       +---------------------+
                       |   Data Ingestion    |
                       | & Validation Layer  |
                       +----------+----------+
                                  |
                                  v
+-----------------------------------------------------------------+
|                       Storage Tier                              |
|  PostgreSQL 16 (Fact Tables + 6 Materialized Analytical Views)  |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|                   Machine Learning Engine                       |
|  - Demand Forecasters (Baseline, LightGBM, Prophet)             |
|  - Consensus Anomaly Detector (MAD Z-Score, Residual, IF)       |
|  - Root-Cause Waterfall Attribution & HHI Concentration Ranker  |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|                       API Serving Tier                          |
|         FastAPI + Uvicorn (In-Memory Inference Cache)           |
|      Endpoints: /health, /kpis, /forecast, /anomalies, /rca     |
+-------------------------------+---------------------------------+
                                |
             +------------------+------------------+
             |                                     |
             v                                     v
+------------------------+             +-------------------------+
| Executive Reports /    |             |  Interactive Dashboards |
| Slack / Email Alerts   |             |  (React, Vue, Tableau)  |
+------------------------+             +-------------------------+
```

---

## 2. Local Deployment

### Prerequisites
- Python 3.11+
- Git
- Docker & Docker Compose (optional, for containerized database)

### Option A: Virtual Environment + Local Services
```bash
# 1. Clone repository
git clone <repo-url>
cd nyc-taxi-kpi-anomaly-rca

# 2. Configure environment
cp .env.example .env
# Edit .env with your PostgreSQL credentials

# 3. Create virtual environment & install dependencies
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 4. Initialize database schema & analytical views
python src/pipeline/run_ingestion.py --init-schema

# 5. Run automated test suite
pytest tests/ -v

# 6. Launch the FastAPI service
uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload
```
Interactive API documentation will be available at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

---

## 3. Docker Compose Single-Command Deployment

The repository includes a production-ready `docker-compose.yml` that provisions PostgreSQL 16 (with automatic schema and analytical view bootstrap) and the containerized FastAPI service.

```bash
# 1. Build and start containers in the background
docker compose up --build -d

# 2. Verify container statuses
docker compose ps

# 3. Inspect container logs
docker compose logs -f api

# 4. Check API health endpoint
curl http://localhost:8000/health
```

Output:
```json
{
  "status": "ok",
  "timestamp": "2026-10-26T04:15:00Z",
  "database_status": "connected",
  "model_service_ready": true,
  "version": "1.0.0"
}
```

To stop containers:
```bash
docker compose down
```

---

## 4. Production Cloud Deployment (AWS / GCP / Azure)

### Container Architecture
The application is packaged as a standard OCI container via `Dockerfile`:
- Base: `python:3.11-slim`
- Multi-worker ASGI server: `uvicorn` or `gunicorn -k uvicorn.workers.UvicornWorker`
- Configurable environment-driven database connectivity.

### Deployment Targets

#### A. AWS Deployment (ECS Fargate + Amazon RDS PostgreSQL)
1. **Database:** Provision Amazon RDS PostgreSQL 16 instance inside a private VPC subnet.
2. **Container Registry:** Push the Docker image to Amazon ECR:
   ```bash
   aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin <aws_account_id>.dkr.ecr.us-east-1.amazonaws.com
   docker build -t nyc-taxi-api .
   docker tag nyc-taxi-api:latest <account_id>.dkr.ecr.us-east-1.amazonaws.com/nyc-taxi-api:latest
   docker push <account_id>.dkr.ecr.us-east-1.amazonaws.com/nyc-taxi-api:latest
   ```
3. **Task Definition:** Configure an Amazon ECS Fargate service with:
   - Port 8000 mapped to an Application Load Balancer (ALB).
   - Environment secrets passed from AWS Secrets Manager (`POSTGRES_PASSWORD`).
   - ALB health check path set to `/health`.
4. **Auto-Scaling:** Scale task count based on CPU utilization and request count per target.

#### B. Google Cloud Platform (Cloud Run + Cloud SQL)
```bash
# Deploy container to Cloud Run connected to Cloud SQL PostgreSQL
gcloud run deploy nyc-taxi-service \
  --image gcr.io/<PROJECT_ID>/nyc-taxi-api \
  --platform managed \
  --region us-central1 \
  --add-cloudsql-instances <INSTANCE_CONNECTION_NAME> \
  --set-env-vars POSTGRES_DB=nyc_taxi,POSTGRES_USER=taxi_user \
  --set-secrets POSTGRES_PASSWORD=taxi_db_secret:latest \
  --allow-unauthenticated
```

---

## 5. Automated Batch Scheduling (Daily Operations)

In production, taxi trip aggregations and anomaly scans run on a daily batch schedule:

### Scheduled Tasks
| Job | Frequency | Command | Description |
| :--- | :--- | :--- | :--- |
| **Ingestion Sync** | Daily at 02:00 UTC | `python src/pipeline/run_ingestion.py` | Syncs newly published monthly data and updates daily aggregations. |
| **Model Retraining** | Weekly (Sunday 03:00 UTC) | `python src/models/train.py --model lightgbm` | Retrains models on expanded trailing historical data. |
| **Anomaly Scan** | Daily at 04:00 UTC | `python src/models/run_anomaly_detection.py` | Scans trailing 30 days for consensus anomalies and saves `detected_anomalies.csv`. |
| **RCA Report Dispatch** | Triggered on anomaly | `python src/rca/run_rca.py --latest` | Produces Markdown post-mortem and notifies operations team. |

### Airflow / Cron Example
```crontab
# Run daily anomaly detection scan at 04:00 UTC
0 4 * * * cd /opt/nyc-taxi-kpi && /opt/nyc-taxi-kpi/.venv/bin/python src/models/run_anomaly_detection.py >> /var/log/anomaly_scan.log 2>&1
```

---

## 6. Observability, Monitoring & Healthchecks

1. **Liveness & Readiness Probes:**
   - Kubernetes/ECS probe path: `GET /health`
   - Expected status code: `200 OK`
2. **Structured Logging:**
   - Python `logging` module outputs standard timestamps and log levels (`INFO`, `WARNING`, `ERROR`).
   - In containerized deployments, logs stream to `stdout` for ingestion by AWS CloudWatch, Datadog, or ELK Stack.
3. **Metrics Tracking:**
   - Model experiment metrics (MAE, RMSE, MAPE) tracked natively via MLflow.
   - API latency metrics exposed through Uvicorn access logs.

---

## 7. Troubleshooting Runbook

| Symptom | Probable Cause | Action |
| :--- | :--- | :--- |
| `/health` returns `"database_status": "offline_fallback"` | Database credentials incorrect or Postgres down. | Verify `.env` file credentials and test connection with `psql -h $POSTGRES_HOST -U $POSTGRES_USER -d $POSTGRES_DB`. |
| `/forecast` returns 500 error | Forecaster failed during fitting. | Check container memory limits. Ensure at least 1GB RAM is allocated for LightGBM/Prophet training. |
| `/rca/{date}` returns 404 | Date requested is outside dataset range. | Query `/kpis/daily` to check available date range. |
| High latency on `/forecast` | Forecaster cache miss. | Model fits lazily on the first request; subsequent calls utilize in-memory cache `<10ms`. |
