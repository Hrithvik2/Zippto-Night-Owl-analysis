-- =============================================================================
-- 01_clean.sql  |  Zippto Night Owl  |  raw -> clean
-- Engine: DuckDB. Run by src/pipeline.py (which registers the raw_* tables).
--
-- Cleaning order (each stage is its own table so before/after counts are
-- auditable in 02_dq_log.sql):
--   raw_orders  -> stg_typed   : parse timestamps to IST, canonical city, flags
--   stg_typed   -> stg_dedup   : one row per order_id
--   stg_dedup   -> stg_no_test : drop QA/test orders
--   stg_no_test -> orders_clean (DELIVERED) + refunds_clean (REFUNDED)
-- =============================================================================

-- ---------------------------------------------------------------------------
-- 1. Type + normalise. Nothing is dropped here.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE stg_typed AS
SELECT
    raw_row_id,
    order_id,
    -- Refund rows carry the original order id with a "-R" suffix.
    regexp_replace(order_id, '-R$', '')                         AS base_order_id,
    customer_id,
    store_id,
    rider_id,
    city                                                        AS city_raw,
    CASE lower(trim(city))
        WHEN 'bengaluru' THEN 'Bengaluru'
        WHEN 'bangalore' THEN 'Bengaluru'
        WHEN 'blr'       THEN 'Bengaluru'
        WHEN 'mumbai'    THEN 'Mumbai'
        WHEN 'bombay'    THEN 'Mumbai'
        WHEN 'gurugram'  THEN 'Gurugram'
        WHEN 'gurgaon'   THEN 'Gurugram'
        WHEN 'hyderabad' THEN 'Hyderabad'
        WHEN 'hyd'       THEN 'Hyderabad'
    END                                                         AS city,
    created_at                                                  AS created_at_raw,
    source_system,
    -- The trailing "Z" (ISO-8601 Zulu) is the only reliable UTC marker.
    -- In this file it coincides 1:1 with source_system = 'legacy_pos'.
    (created_at LIKE '%Z')                                      AS is_utc_raw,
    CASE
        WHEN created_at LIKE '%Z'
            THEN strptime(created_at, '%Y-%m-%dT%H:%M:%SZ') + INTERVAL '5 hours 30 minutes'
        ELSE strptime(created_at, '%Y-%m-%d %H:%M:%S')
    END                                                         AS created_at_ist,
    status,
    CAST(gmv AS DOUBLE)                                         AS gmv,
    CAST(discount AS DOUBLE)                                    AS discount,
    CAST(delivery_fee AS DOUBLE)                                AS delivery_fee,
    NULLIF(promo_code, '')                                      AS promo_code,
    CAST(promised_minutes AS INTEGER)                           AS promised_minutes,
    CAST(NULLIF(delivered_minutes, '') AS DOUBLE)               AS delivered_minutes,
    (lower(is_test) = 'true')                                   AS is_test
FROM raw_orders;

-- ---------------------------------------------------------------------------
-- 2. De-duplicate on order_id.
--    Verified in profiling: every duplicated order_id has identical business
--    fields (customer, store, gmv, discount, fee, status, minutes) and the
--    same instant once UTC is converted to IST. Duplicates differ only in
--    source_system / timestamp format / city spelling, so keeping any single
--    row is lossless. We keep the app row first (native IST), then lowest
--    raw row id, to make the choice deterministic.
--    Dedup must happen AFTER timestamp + city normalisation, otherwise the
--    same order looks like two different rows.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE stg_dedup AS
SELECT * EXCLUDE (rn)
FROM (
    SELECT *,
           row_number() OVER (
               PARTITION BY order_id
               ORDER BY (source_system = 'app') DESC, raw_row_id
           ) AS rn
    FROM stg_typed
)
WHERE rn = 1;

-- ---------------------------------------------------------------------------
-- 3. Remove test orders (is_test = True; all are customer C_TEST_QA, id T...).
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE stg_no_test AS
SELECT * FROM stg_dedup
WHERE NOT is_test AND customer_id <> 'C_TEST_QA';

-- ---------------------------------------------------------------------------
-- 4. Refunds: separate negative rows -> one positive amount per original order
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE refunds_clean AS
SELECT
    base_order_id                    AS order_id,
    order_id                         AS refund_row_id,
    created_at_ist                   AS refunded_at_ist,
    -gmv                             AS refund_amount      -- stored positive
FROM stg_no_test
WHERE status = 'REFUNDED';

-- ---------------------------------------------------------------------------
-- 5. orders_clean: one row per delivered, real, de-duplicated order,
--    enriched with time bands, costs and experiment group.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE orders_clean AS
WITH p AS (SELECT * FROM cost_params)
SELECT
    o.order_id,
    o.customer_id,
    o.store_id,
    o.rider_id,
    o.city,
    o.source_system,
    o.created_at_ist,
    CAST(o.created_at_ist AS DATE)                              AS order_date,
    hour(o.created_at_ist)                                      AS hour_ist,
    CAST(date_trunc('week', o.created_at_ist) AS DATE)          AS week_start,   -- Monday
    CAST(date_diff('week', DATE '2026-08-03',
         CAST(date_trunc('week', o.created_at_ist) AS DATE)) + 1 AS INTEGER) AS week_no,
    -- Night = 00:00 <= t < 04:00 IST
    (hour(o.created_at_ist) < 4)                                AS is_night,
    CASE
        WHEN hour(o.created_at_ist) < 4  THEN '1. Night 00-04'
        WHEN hour(o.created_at_ist) < 12 THEN '2. Morning 06-12'
        WHEN hour(o.created_at_ist) < 17 THEN '3. Afternoon 12-17'
        WHEN hour(o.created_at_ist) < 22 THEN '4. Evening 17-22'
        ELSE                                  '5. Late evening 22-24'
    END                                                         AS hour_band,
    (o.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00')       AS since_launch,
    o.gmv,
    o.discount,
    o.delivery_fee,
    o.promo_code,
    o.promised_minutes,
    o.delivered_minutes,
    (o.delivered_minutes <= o.promised_minutes)                 AS on_time,
    COALESCE(r.refund_amount, 0)                                AS refund_amount,
    (r.order_id IS NOT NULL)                                    AS is_refunded,
    s.night_enabled,
    COALESCE(e.experiment_group, 'unassigned')                  AS experiment_group,
    -- ---- unit economics (per cost_sheet.json) ----
    p.gross_margin * (o.gmv - o.discount)                       AS goods_margin,
    p.gross_margin * (o.gmv - o.discount) + o.delivery_fee      AS net_revenue,
    rc.rider_cost_per_order                                     AS rider_cost,
    p.packaging_cost                                            AS packaging_cost,
    p.gross_margin * (o.gmv - o.discount) + o.delivery_fee
        - rc.rider_cost_per_order - p.packaging_cost            AS cm_before_store
FROM stg_no_test o
CROSS JOIN p
LEFT JOIN refunds_clean r        ON r.order_id = o.order_id
LEFT JOIN raw_stores s           ON s.store_id = o.store_id
LEFT JOIN raw_experiment e       ON e.customer_id = o.customer_id
LEFT JOIN raw_rider_cost rc      ON rc.hour = hour(o.created_at_ist)
WHERE o.status = 'DELIVERED';

-- ---------------------------------------------------------------------------
-- 6. store_nights: the fixed night cost grid.
--    Every night-enabled store x every night since launch costs INR 2,300,
--    whether or not it took an order. Built from a calendar, NOT from orders,
--    so empty store-nights are still charged.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE store_nights AS
WITH nights AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM generate_series(
        TIMESTAMP '2026-09-28',
        (SELECT date_trunc('day', max(created_at_ist)) FROM orders_clean WHERE is_night),
        INTERVAL 1 DAY) t(d)
),
grid AS (
    SELECT s.store_id, s.city, n.night_date
    FROM raw_stores s CROSS JOIN nights n
    WHERE s.night_enabled
),
cnt AS (
    SELECT store_id, order_date AS night_date, count(*) AS night_orders
    FROM orders_clean
    WHERE is_night AND since_launch
    GROUP BY 1, 2
)
SELECT
    g.store_id,
    g.city,
    g.night_date,
    CAST(date_trunc('week', g.night_date) AS DATE)              AS week_start,
    COALESCE(c.night_orders, 0)                                 AS night_orders,
    (SELECT night_store_cost FROM cost_params)                  AS store_night_cost
FROM grid g
LEFT JOIN cnt c USING (store_id, night_date);

-- ---------------------------------------------------------------------------
-- 7. Order-level allocation of the night store cost ("spread over that
--    store-night's orders"). Day orders carry 0. Empty store-nights cannot be
--    allocated to an order, so aggregate margins always take the store cost
--    from store_nights (see 03_answers.sql Q6), and this column is used only
--    for order-level cuts such as experiment arm.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE orders_enriched AS
SELECT
    o.*,
    CASE WHEN o.is_night AND o.since_launch
         THEN sn.store_night_cost / sn.night_orders ELSE 0 END  AS store_cost_alloc,
    o.cm_before_store
      - CASE WHEN o.is_night AND o.since_launch
             THEN sn.store_night_cost / sn.night_orders ELSE 0 END AS contribution_margin
FROM orders_clean o
LEFT JOIN store_nights sn
       ON sn.store_id = o.store_id AND sn.night_date = o.order_date AND o.is_night;
