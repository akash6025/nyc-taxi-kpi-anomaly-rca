-- ============================================================================
-- NYC Taxi KPI Anomaly Detection — Database Schema
-- ============================================================================
-- Grain: one row per (trip_date, pickup_borough, payment_type, vendor_id)
--
-- Design decisions:
-- 1. We store pre-aggregated daily data, not raw trips. Raw trips are millions
--    of rows per month; we only need ~500-1000 aggregated rows per month.
-- 2. avg_tip_pct is NULL for non-credit-card payment types because the TLC
--    only records tips for credit card payments (cash tips are untracked).
-- 3. We use ON CONFLICT for idempotent upserts so the same month can be
--    re-ingested without duplicates.
-- ============================================================================

-- Drop and recreate for clean initialization
DROP TABLE IF EXISTS daily_trips CASCADE;

CREATE TABLE daily_trips (
    id              SERIAL PRIMARY KEY,
    trip_date       DATE         NOT NULL,
    pickup_borough  VARCHAR(50)  NOT NULL,
    payment_type    SMALLINT     NOT NULL,  -- 0=Flex,1=Credit,2=Cash,3=NoCharge,4=Dispute,5=Unknown,6=Voided
    vendor_id       SMALLINT     NOT NULL,  -- 1=CMT, 2=Curb, 6=Myle, 7=Helix
    trip_count      INTEGER      NOT NULL,
    total_revenue   NUMERIC(12,2) NOT NULL,
    avg_fare        NUMERIC(8,2)  NOT NULL,
    avg_distance    NUMERIC(8,2)  NOT NULL,
    avg_tip_pct     NUMERIC(5,2),           -- NULL for non-credit-card payments

    -- Ensure one row per unique combination (supports idempotent upserts)
    CONSTRAINT uq_daily_trips UNIQUE (trip_date, pickup_borough, payment_type, vendor_id)
);

-- Index for common queries: filter/group by date
CREATE INDEX idx_daily_trips_date ON daily_trips (trip_date);

-- Index for borough-level queries
CREATE INDEX idx_daily_trips_borough ON daily_trips (pickup_borough, trip_date);

-- Index for payment-type analysis
CREATE INDEX idx_daily_trips_payment ON daily_trips (payment_type, trip_date);

-- Index for vendor analysis
CREATE INDEX idx_daily_trips_vendor ON daily_trips (vendor_id, trip_date);

-- Composite index for the full breakdown query
CREATE INDEX idx_daily_trips_composite
    ON daily_trips (trip_date, pickup_borough, payment_type, vendor_id);


-- ============================================================================
-- Ingestion log: tracks which months have been loaded and when
-- ============================================================================
DROP TABLE IF EXISTS ingestion_log CASCADE;

CREATE TABLE ingestion_log (
    id              SERIAL PRIMARY KEY,
    year_month      VARCHAR(7)   NOT NULL UNIQUE,  -- e.g. '2024-01'
    rows_ingested   INTEGER      NOT NULL,
    rows_dropped    INTEGER      NOT NULL,
    ingested_at     TIMESTAMP    NOT NULL DEFAULT NOW(),
    cleaning_report JSONB                          -- full cleaning stats
);
