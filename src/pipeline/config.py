"""
Centralized configuration loaded from environment variables.

Why: Keeps all tunable settings in one place. Every module imports from here
instead of reading os.environ directly, which makes testing easier and
prevents scattered env-var references.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ---------- Paths ----------
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_RAW_DIR = PROJECT_ROOT / os.getenv("DATA_RAW_DIR", "data/raw")
DATA_PROCESSED_DIR = PROJECT_ROOT / os.getenv("DATA_PROCESSED_DIR", "data/processed")

# ---------- Database ----------
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.getenv("POSTGRES_DB", "nyc_taxi")
POSTGRES_USER = os.getenv("POSTGRES_USER", "taxi_user")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "changeme_in_production")

DATABASE_URL = (
    f"postgresql+psycopg2://{POSTGRES_USER}:{POSTGRES_PASSWORD}"
    f"@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
)

# ---------- MLflow ----------
MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000")

# ---------- Data download ----------
TLC_BASE_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data"
ZONE_LOOKUP_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv"

# Target window: Jan 2024 – Jun 2025 (18 months) for yearly seasonality.
# Adjust if some months turn out to be unavailable.
TARGET_MONTHS: list[str] = [
    f"{year}-{month:02d}"
    for year in (2024, 2025)
    for month in range(1, 13)
    if not (year == 2025 and month > 6)
]

# ---------- Cleaning thresholds ----------
MAX_TRIP_DISTANCE_MILES = 200.0  # NYC to Albany is ~150 miles
MAX_TRIP_DURATION_HOURS = 6.0
MIN_FARE_AMOUNT = 0.01  # fares must be positive
MAX_FARE_AMOUNT = 5000.0  # catch data-entry errors

# Payment type codes (from TLC data dictionary)
PAYMENT_TYPES = {
    0: "Flex Fare",
    1: "Credit Card",
    2: "Cash",
    3: "No Charge",
    4: "Dispute",
    5: "Unknown",
    6: "Voided",
}

# VendorID codes
VENDORS = {
    1: "Creative Mobile Technologies",
    2: "Curb Mobility",
    6: "Myle Technologies",
    7: "Helix",
}
