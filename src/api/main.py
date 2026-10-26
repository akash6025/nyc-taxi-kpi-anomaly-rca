"""
FastAPI application for NYC Taxi Demand Forecasting, Anomaly Alerting, and Root-Cause Analysis.
"""

import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.api.schemas import (
    AnomalyItem,
    AnomalyResponse,
    DailyKPIItem,
    DailyKPIResponse,
    ForecastItem,
    ForecastResponse,
    HealthResponse,
    RCAResponse,
)
from src.models.anomaly_detector import EnsembleAnomalyDetector
from src.models.baseline_forecaster import BaselineForecaster
from src.models.lightgbm_forecaster import LightGBMForecaster
from src.models.prophet_forecaster import ProphetForecaster
from src.models.train import load_data_from_db_or_sample
from src.pipeline.config import DATA_PROCESSED_DIR
from src.pipeline.db import get_engine
from src.pipeline.queries import fetch_daily_totals
from src.rca.report import RCAReportGenerator
from src.rca.run_rca import resolve_data_source

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(
    title="NYC Taxi KPI Anomaly Detection & RCA Service",
    description="Production REST API for daily taxi demand forecasting, multi-detector anomaly detection, and automated root-cause attribution.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory forecaster cache to avoid re-fitting on every request
_CACHED_MODELS: dict = {}


def get_cached_forecaster(model_type: str = "baseline"):
    """Fetch or lazily fit and cache the requested forecaster."""
    model_key = model_type.lower()
    if model_key not in _CACHED_MODELS:
        df = load_data_from_db_or_sample()
        if model_key == "lightgbm":
            model = LightGBMForecaster()
        elif model_key == "prophet":
            model = ProphetForecaster()
        else:
            model = BaselineForecaster()
        model.fit(df)
        _CACHED_MODELS[model_key] = model
    return _CACHED_MODELS[model_key]


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health_check():
    """Verify system status, database availability, and model readiness."""
    db_status = "offline_fallback"
    try:
        engine = get_engine()
        with engine.connect() as conn:
            from sqlalchemy import text

            conn.execute(text("SELECT 1"))
            db_status = "connected"
    except Exception:
        db_status = "offline_fallback"

    return HealthResponse(
        status="ok",
        timestamp=datetime.now(UTC).isoformat(),
        database_status=db_status,
        model_service_ready=True,
        version="1.0.0",
    )


@app.get("/kpis/daily", response_model=DailyKPIResponse, tags=["Analytics"])
def get_daily_kpis(
    start_date: str | None = Query(None, description="Filter start date 'YYYY-MM-DD'"),
    end_date: str | None = Query(None, description="Filter end date 'YYYY-MM-DD'"),
    limit: int = Query(100, ge=1, le=1000, description="Max rows to return"),
):
    """Retrieve daily citywide KPI totals (trips, revenue, fare, distance, tip%)."""
    try:
        engine = get_engine()
        df = fetch_daily_totals(engine, start_date=start_date, end_date=end_date)
        if df.empty:
            df = load_data_from_db_or_sample()
    except Exception:
        df = load_data_from_db_or_sample()

    if start_date:
        df = df[df["trip_date"] >= pd.to_datetime(start_date)]
    if end_date:
        df = df[df["trip_date"] <= pd.to_datetime(end_date)]

    df = df.head(limit)
    items = []
    for _, row in df.iterrows():
        items.append(
            DailyKPIItem(
                trip_date=str(pd.to_datetime(row["trip_date"]).date()),
                total_trips=int(row["total_trips"]),
                total_revenue=float(row.get("total_revenue", row["total_trips"] * 22.0)),
                avg_fare_per_trip=float(row.get("avg_fare_per_trip", 22.0)),
                avg_distance=float(row.get("avg_distance", 3.2)),
                avg_tip_pct=float(row["avg_tip_pct"])
                if pd.notna(row.get("avg_tip_pct"))
                else None,
                active_boroughs=int(row.get("active_boroughs", 5)),
            )
        )

    return DailyKPIResponse(total_records=len(items), data=items)


@app.get("/forecast", response_model=ForecastResponse, tags=["Forecasting"])
def get_demand_forecast(
    model_type: Literal["baseline", "lightgbm", "prophet"] = Query(
        "baseline", description="Forecasting model to use"
    ),
    days_ahead: int = Query(14, ge=1, le=60, description="Number of days to forecast"),
    confidence_level: float = Query(0.95, ge=0.80, le=0.99),
):
    """Generate daily trip demand forecasts with lower and upper confidence bounds."""
    forecaster = get_cached_forecaster(model_type)

    # Build future horizon dates
    df_hist = load_data_from_db_or_sample()
    last_date = pd.to_datetime(df_hist["trip_date"]).max()
    future_dates = [last_date + pd.Timedelta(days=i) for i in range(1, days_ahead + 1)]
    future_df = pd.DataFrame({"trip_date": future_dates})

    preds = forecaster.predict(future_df)
    items = []
    for _, row in preds.iterrows():
        items.append(
            ForecastItem(
                trip_date=str(pd.to_datetime(row["trip_date"]).date()),
                predicted_trips=float(row["predicted_trips"]),
                lower_bound=float(row["lower_bound"]),
                upper_bound=float(row["upper_bound"]),
            )
        )

    return ForecastResponse(
        model_name=model_type,
        confidence_level=confidence_level,
        total_days=len(items),
        forecast=items,
    )


@app.get("/anomalies", response_model=AnomalyResponse, tags=["Anomaly Detection"])
def get_detected_anomalies(
    min_severity: float = Query(0.2, ge=0.0, le=1.0, description="Minimum severity filter"),
    anomaly_type: Literal["ALL", "DROP", "SURGE"] = Query(
        "ALL", description="Filter by anomaly direction"
    ),
    limit: int = Query(50, ge=1, le=500),
):
    """Retrieve days flagged as anomalies by the multi-detector ensemble."""
    anom_file = DATA_PROCESSED_DIR / "detected_anomalies.csv"

    if anom_file.exists():
        df_anom = pd.read_csv(anom_file)
    else:
        # Run detection if file not present
        df = load_data_from_db_or_sample()
        forecaster = get_cached_forecaster("baseline")
        ensemble = EnsembleAnomalyDetector(forecaster=forecaster)
        ensemble.fit(df)
        df_anom = ensemble.get_flagged_anomalies(df)

    # Filter by severity and type
    filtered = df_anom[df_anom["severity_score"] >= min_severity]
    if anomaly_type != "ALL":
        filtered = filtered[filtered["anomaly_type"] == anomaly_type]

    filtered = filtered.sort_values("severity_score", ascending=False).head(limit)
    items = []
    for _, row in filtered.iterrows():
        items.append(
            AnomalyItem(
                trip_date=str(pd.to_datetime(row["trip_date"]).date()),
                actual_trips=float(row["actual_trips"]),
                expected_trips=float(row["expected_trips"]),
                residual=float(row["residual"]),
                pct_deviation=float(row["pct_deviation"]),
                is_anomaly=bool(row["is_anomaly"]),
                anomaly_type=str(row["anomaly_type"]),
                severity_score=float(row["severity_score"]),
                detector_votes=int(row["detector_votes"]),
            )
        )

    return AnomalyResponse(total_anomalies=len(items), anomalies=items)


@app.get("/rca/{incident_date}", response_model=RCAResponse, tags=["Root-Cause Analysis"])
def get_root_cause_analysis(
    incident_date: str,
    baseline_type: Literal["rolling_4w", "prior_week"] = Query(
        "rolling_4w", description="Baseline methodology"
    ),
):
    """Perform full Root-Cause Analysis on a specific anomaly date.

    Returns waterfall deltas, dimension concentration scores, and prescriptive recommendations.
    """
    data_source = resolve_data_source()
    generator = RCAReportGenerator()

    try:
        report_data = generator.generate_report_data(
            data_source,
            target_date=incident_date,
            baseline_type=baseline_type,
        )
    except Exception as e:
        logger.error("RCA failed for date %s: %s", incident_date, e)
        raise HTTPException(
            status_code=404,
            detail=f"Unable to perform root-cause analysis for date '{incident_date}'. Ensure date exists within data range.",
        ) from e

    # Add recommendations list from generator
    primary_dim = (
        report_data["dimension_concentration"][0]["dimension_type"]
        if report_data["dimension_concentration"]
        else "general"
    )
    direction = "DROP" if report_data["city_metrics"]["trip_delta"] < 0 else "SURGE"
    recommendations = generator._generate_recommendations(primary_dim, direction)

    return RCAResponse(
        incident_date=report_data["incident_date"],
        baseline_type=report_data["baseline_type"],
        severity_score=report_data["severity_score"],
        city_metrics=report_data["city_metrics"],
        executive_summary=report_data["executive_summary"],
        dimension_concentration=report_data["dimension_concentration"],
        top_drivers_by_dimension=report_data["top_drivers_by_dimension"],
        operational_recommendations=recommendations,
    )


@app.get("/rca/{incident_date}/markdown", tags=["Root-Cause Analysis"])
def get_root_cause_markdown(
    incident_date: str,
    baseline_type: Literal["rolling_4w", "prior_week"] = Query(
        "rolling_4w", description="Baseline methodology"
    ),
):
    """Retrieve rendered Markdown Root-Cause Incident Report for executive sharing."""
    data_source = resolve_data_source()
    generator = RCAReportGenerator()

    try:
        report_data = generator.generate_report_data(
            data_source,
            target_date=incident_date,
            baseline_type=baseline_type,
        )
        md_text = generator.render_markdown_report(report_data)
        return Response(content=md_text, media_type="text/markdown")
    except Exception as e:
        raise HTTPException(
            status_code=404,
            detail=f"Report not available for date '{incident_date}': {e}",
        ) from e
