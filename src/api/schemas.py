"""
Pydantic schemas for FastAPI request validation and typed JSON responses.
"""

from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """System health check and component status."""

    status: str = Field(default="ok", examples=["ok"])
    timestamp: str = Field(..., examples=["2024-09-19T10:00:00Z"])
    database_status: str = Field(..., examples=["connected"])
    model_service_ready: bool = Field(default=True, examples=[True])
    version: str = Field(default="1.0.0", examples=["1.0.0"])


class DailyKPIItem(BaseModel):
    """Daily citywide taxi KPI summary."""

    trip_date: str = Field(..., examples=["2024-01-15"])
    total_trips: int = Field(..., examples=[115200])
    total_revenue: float = Field(..., examples=[2534400.0])
    avg_fare_per_trip: float = Field(..., examples=[22.0])
    avg_distance: float = Field(..., examples=[3.2])
    avg_tip_pct: float | None = Field(default=None, examples=[18.5])
    active_boroughs: int = Field(..., examples=[5])


class DailyKPIResponse(BaseModel):
    """Paginated or filtered list of daily KPI records."""

    total_records: int
    data: list[DailyKPIItem]


class ForecastItem(BaseModel):
    """Single day forecast with confidence intervals."""

    trip_date: str = Field(..., examples=["2025-01-15"])
    predicted_trips: float = Field(..., examples=[105000.0])
    lower_bound: float = Field(..., examples=[98500.0])
    upper_bound: float = Field(..., examples=[111500.0])


class ForecastResponse(BaseModel):
    """Forecasting response payload."""

    model_name: str = Field(..., examples=["lightgbm"])
    confidence_level: float = Field(default=0.95, examples=[0.95])
    total_days: int = Field(..., examples=[14])
    forecast: list[ForecastItem]


class AnomalyItem(BaseModel):
    """Detected demand anomaly record."""

    trip_date: str = Field(..., examples=["2024-09-19"])
    actual_trips: float = Field(..., examples=[75000.0])
    expected_trips: float = Field(..., examples=[100000.0])
    residual: float = Field(..., examples=[-25000.0])
    pct_deviation: float = Field(..., examples=[-25.0])
    is_anomaly: bool = Field(..., examples=[True])
    anomaly_type: str = Field(..., examples=["DROP"])
    severity_score: float = Field(..., examples=[0.85])
    detector_votes: int = Field(..., examples=[3])


class AnomalyResponse(BaseModel):
    """Response containing filtered anomaly records."""

    total_anomalies: int
    anomalies: list[AnomalyItem]


class RCADriverItem(BaseModel):
    """Individual segment driver impact."""

    segment_name: str = Field(..., examples=["Manhattan"])
    segment_trips_actual: float = Field(..., examples=[45000.0])
    segment_trips_baseline: float = Field(..., examples=[70000.0])
    trip_delta: float = Field(..., examples=[-25000.0])
    relative_decline_pct: float = Field(..., examples=[-35.7])
    contribution_pct: float = Field(..., examples=[76.9])


class DimensionConcentrationItem(BaseModel):
    """Dimensional concentration and pattern classification."""

    dimension_type: str = Field(..., examples=["borough"])
    total_dimension_delta: float = Field(..., examples=[-32500.0])
    top_1_driver: str = Field(..., examples=["Manhattan"])
    top_1_driver_delta: float = Field(..., examples=[-25000.0])
    top_1_share_pct: float = Field(..., examples=[76.9])
    concentration_hhi: float = Field(..., examples=[0.616])
    anomaly_pattern: str = Field(..., examples=["Concentrated Outage/Disruption"])


class RCAResponse(BaseModel):
    """Complete Root-Cause Analysis incident response payload."""

    incident_date: str = Field(..., examples=["2024-09-19"])
    baseline_type: str = Field(..., examples=["rolling_4w"])
    severity_score: float = Field(..., examples=[0.85])
    city_metrics: dict[str, Any]
    executive_summary: str
    dimension_concentration: list[DimensionConcentrationItem]
    top_drivers_by_dimension: dict[str, list[RCADriverItem]]
    operational_recommendations: list[str]
