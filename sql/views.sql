-- ============================================================================
-- NYC Taxi KPI Anomaly Detection — Analytical Views
-- ============================================================================
-- Purpose: Provides analytical views on top of daily_trips for:
-- 1. Citywide daily KPI totals (volume, revenue, tip%, distance)
-- 2. Daily breakdowns by borough, payment type, and vendor with market share
-- 3. Trailing rolling baselines (7d & 28d moving averages, WoW deltas)
-- 4. Segment contribution table for Root-Cause Analysis (RCA)
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. Citywide Daily Totals
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_daily_taxi_totals;

CREATE VIEW vw_daily_taxi_totals AS
SELECT
    trip_date,
    SUM(trip_count) AS total_trips,
    ROUND(SUM(total_revenue), 2) AS total_revenue,
    ROUND(SUM(total_revenue) / NULLIF(SUM(trip_count), 0), 2) AS avg_fare_per_trip,
    ROUND(SUM(avg_distance * trip_count) / NULLIF(SUM(trip_count), 0), 2) AS avg_distance,
    -- Weighted average tip percentage only over credit card trips where tip is tracked
    ROUND(
        SUM(CASE WHEN avg_tip_pct IS NOT NULL THEN avg_tip_pct * trip_count ELSE 0 END)
        / NULLIF(SUM(CASE WHEN avg_tip_pct IS NOT NULL THEN trip_count ELSE 0 END), 0),
        2
    ) AS avg_tip_pct,
    COUNT(DISTINCT pickup_borough) AS active_boroughs
FROM daily_trips
GROUP BY trip_date;


-- ----------------------------------------------------------------------------
-- 2. Borough Breakdown with Daily Market Share
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_daily_borough_breakdown;

CREATE VIEW vw_daily_borough_breakdown AS
WITH borough_agg AS (
    SELECT
        trip_date,
        pickup_borough,
        SUM(trip_count) AS borough_trips,
        ROUND(SUM(total_revenue), 2) AS borough_revenue,
        ROUND(SUM(total_revenue) / NULLIF(SUM(trip_count), 0), 2) AS avg_fare,
        ROUND(SUM(avg_distance * trip_count) / NULLIF(SUM(trip_count), 0), 2) AS avg_distance
    FROM daily_trips
    GROUP BY trip_date, pickup_borough
)
SELECT
    trip_date,
    pickup_borough,
    borough_trips,
    borough_revenue,
    avg_fare,
    avg_distance,
    ROUND(100.0 * borough_trips / NULLIF(SUM(borough_trips) OVER (PARTITION BY trip_date), 0), 2) AS trip_share_pct,
    ROUND(100.0 * borough_revenue / NULLIF(SUM(borough_revenue) OVER (PARTITION BY trip_date), 0), 2) AS revenue_share_pct
FROM borough_agg;


-- ----------------------------------------------------------------------------
-- 3. Payment Type Breakdown with Readable Labels
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_daily_payment_breakdown;

CREATE VIEW vw_daily_payment_breakdown AS
WITH payment_agg AS (
    SELECT
        trip_date,
        payment_type,
        CASE payment_type
            WHEN 0 THEN 'Flex Fare'
            WHEN 1 THEN 'Credit Card'
            WHEN 2 THEN 'Cash'
            WHEN 3 THEN 'No Charge'
            WHEN 4 THEN 'Dispute'
            WHEN 5 THEN 'Unknown'
            WHEN 6 THEN 'Voided'
            ELSE 'Other'
        END AS payment_type_name,
        SUM(trip_count) AS payment_trips,
        ROUND(SUM(total_revenue), 2) AS payment_revenue,
        ROUND(
            SUM(CASE WHEN avg_tip_pct IS NOT NULL THEN avg_tip_pct * trip_count ELSE 0 END)
            / NULLIF(SUM(CASE WHEN avg_tip_pct IS NOT NULL THEN trip_count ELSE 0 END), 0),
            2
        ) AS avg_tip_pct
    FROM daily_trips
    GROUP BY trip_date, payment_type
)
SELECT
    trip_date,
    payment_type,
    payment_type_name,
    payment_trips,
    payment_revenue,
    avg_tip_pct,
    ROUND(100.0 * payment_trips / NULLIF(SUM(payment_trips) OVER (PARTITION BY trip_date), 0), 2) AS trip_share_pct,
    ROUND(100.0 * payment_revenue / NULLIF(SUM(payment_revenue) OVER (PARTITION BY trip_date), 0), 2) AS revenue_share_pct
FROM payment_agg;


-- ----------------------------------------------------------------------------
-- 4. Vendor Breakdown with Readable Labels
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_daily_vendor_breakdown;

CREATE VIEW vw_daily_vendor_breakdown AS
WITH vendor_agg AS (
    SELECT
        trip_date,
        vendor_id,
        CASE vendor_id
            WHEN 1 THEN 'Creative Mobile Technologies'
            WHEN 2 THEN 'Curb Mobility'
            WHEN 6 THEN 'Myle Technologies'
            WHEN 7 THEN 'Helix'
            ELSE 'Other'
        END AS vendor_name,
        SUM(trip_count) AS vendor_trips,
        ROUND(SUM(total_revenue), 2) AS vendor_revenue
    FROM daily_trips
    GROUP BY trip_date, vendor_id
)
SELECT
    trip_date,
    vendor_id,
    vendor_name,
    vendor_trips,
    vendor_revenue,
    ROUND(100.0 * vendor_trips / NULLIF(SUM(vendor_trips) OVER (PARTITION BY trip_date), 0), 2) AS trip_share_pct,
    ROUND(100.0 * vendor_revenue / NULLIF(SUM(vendor_revenue) OVER (PARTITION BY trip_date), 0), 2) AS revenue_share_pct
FROM vendor_agg;


-- ----------------------------------------------------------------------------
-- 5. Baseline & Rolling Seasonality Metrics
-- ----------------------------------------------------------------------------
-- Uses standard SQL window functions to compute 7-day and 28-day rolling averages
-- and Week-over-Week (WoW) lags. Essential for anomaly detection baselines.
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_daily_baseline_metrics;

CREATE VIEW vw_daily_baseline_metrics AS
WITH daily_totals AS (
    SELECT
        trip_date,
        SUM(trip_count) AS total_trips,
        ROUND(SUM(total_revenue), 2) AS total_revenue
    FROM daily_trips
    GROUP BY trip_date
),
windowed AS (
    SELECT
        trip_date,
        total_trips,
        total_revenue,
        -- Trailing 7-day average (includes current day + 6 previous days)
        ROUND(AVG(total_trips) OVER (
            ORDER BY trip_date
            ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
        ), 2) AS rolling_7d_avg_trips,
        -- Trailing 28-day average (includes current day + 27 previous days)
        ROUND(AVG(total_trips) OVER (
            ORDER BY trip_date
            ROWS BETWEEN 27 PRECEDING AND CURRENT ROW
        ), 2) AS rolling_28d_avg_trips,
        -- Same day of prior week (7 days ago)
        LAG(total_trips, 7) OVER (ORDER BY trip_date) AS prior_week_same_day_trips,
        -- 7-day rolling revenue
        ROUND(AVG(total_revenue) OVER (
            ORDER BY trip_date
            ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
        ), 2) AS rolling_7d_avg_revenue,
        -- Prior week revenue
        LAG(total_revenue, 7) OVER (ORDER BY trip_date) AS prior_week_same_day_revenue
    FROM daily_totals
)
SELECT
    trip_date,
    total_trips,
    total_revenue,
    rolling_7d_avg_trips,
    rolling_28d_avg_trips,
    prior_week_same_day_trips,
    (total_trips - prior_week_same_day_trips) AS wow_trip_diff,
    ROUND(
        100.0 * (total_trips - prior_week_same_day_trips)
        / NULLIF(prior_week_same_day_trips, 0),
        2
    ) AS wow_trip_growth_pct,
    rolling_7d_avg_revenue,
    prior_week_same_day_revenue,
    ROUND(total_revenue - prior_week_same_day_revenue, 2) AS wow_revenue_diff
FROM windowed;


-- ----------------------------------------------------------------------------
-- 6. Unified Segment Daily Contribution (for RCA Drop Attribution)
-- ----------------------------------------------------------------------------
-- Unifies borough, payment_type, and vendor into a single normalized structure.
-- This allows Root-Cause Analysis to score all three dimensions in a single query.
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_segment_daily_contribution;

CREATE VIEW vw_segment_daily_contribution AS
WITH city_totals AS (
    SELECT
        trip_date,
        SUM(trip_count) AS city_trips,
        SUM(total_revenue) AS city_revenue
    FROM daily_trips
    GROUP BY trip_date
),
borough_segments AS (
    SELECT
        dt.trip_date,
        'borough' AS dimension_type,
        dt.pickup_borough AS segment_name,
        SUM(dt.trip_count) AS segment_trips,
        ROUND(SUM(dt.total_revenue), 2) AS segment_revenue,
        ct.city_trips,
        ROUND(100.0 * SUM(dt.trip_count) / NULLIF(ct.city_trips, 0), 2) AS trip_share_pct
    FROM daily_trips dt
    JOIN city_totals ct ON dt.trip_date = ct.trip_date
    GROUP BY dt.trip_date, dt.pickup_borough, ct.city_trips
),
payment_segments AS (
    SELECT
        dt.trip_date,
        'payment_type' AS dimension_type,
        CASE dt.payment_type
            WHEN 0 THEN 'Flex Fare'
            WHEN 1 THEN 'Credit Card'
            WHEN 2 THEN 'Cash'
            WHEN 3 THEN 'No Charge'
            WHEN 4 THEN 'Dispute'
            WHEN 5 THEN 'Unknown'
            WHEN 6 THEN 'Voided'
            ELSE 'Other'
        END AS segment_name,
        SUM(dt.trip_count) AS segment_trips,
        ROUND(SUM(dt.total_revenue), 2) AS segment_revenue,
        ct.city_trips,
        ROUND(100.0 * SUM(dt.trip_count) / NULLIF(ct.city_trips, 0), 2) AS trip_share_pct
    FROM daily_trips dt
    JOIN city_totals ct ON dt.trip_date = ct.trip_date
    GROUP BY dt.trip_date, dt.payment_type, ct.city_trips
),
vendor_segments AS (
    SELECT
        dt.trip_date,
        'vendor' AS dimension_type,
        CASE dt.vendor_id
            WHEN 1 THEN 'Creative Mobile Technologies'
            WHEN 2 THEN 'Curb Mobility'
            WHEN 6 THEN 'Myle Technologies'
            WHEN 7 THEN 'Helix'
            ELSE 'Other'
        END AS segment_name,
        SUM(dt.trip_count) AS segment_trips,
        ROUND(SUM(dt.total_revenue), 2) AS segment_revenue,
        ct.city_trips,
        ROUND(100.0 * SUM(dt.trip_count) / NULLIF(ct.city_trips, 0), 2) AS trip_share_pct
    FROM daily_trips dt
    JOIN city_totals ct ON dt.trip_date = ct.trip_date
    GROUP BY dt.trip_date, dt.vendor_id, ct.city_trips
)
SELECT * FROM borough_segments
UNION ALL
SELECT * FROM payment_segments
UNION ALL
SELECT * FROM vendor_segments;
