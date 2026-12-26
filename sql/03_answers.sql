-- =============================================================================
-- 03_answers.sql  |  The 12 business questions
-- Each block starts with "-- @Qn | title" and is one standalone query against
-- the clean tables built by 01_clean.sql. src/pipeline.py runs every block
-- and writes reports/answers.md (answer + the query that produced it).
--
-- Definitions (from questions.md):
--   night        = is_night      = 00:00 <= created_at_ist < 04:00
--   since launch = since_launch  = created_at_ist >= 2026-09-28 00:00 IST
--   orders_clean = delivered, de-duplicated, non-test orders, timestamps in IST
-- =============================================================================

-- @Q1 | Delivered orders after cleaning (all 16 weeks)
SELECT count(*) AS delivered_orders
FROM orders_clean;

-- @Q2 | Net GMV (GMV minus refunds) by city since launch, ranked
SELECT
    rank() OVER (ORDER BY sum(gmv) - sum(refund_amount) DESC) AS rnk,
    city,
    round(sum(gmv), 2)                        AS gmv,
    round(sum(refund_amount), 2)              AS refunds,
    round(sum(gmv) - sum(refund_amount), 2)   AS net_gmv
FROM orders_clean
WHERE since_launch
GROUP BY city
ORDER BY net_gmv DESC;

-- @Q3 | Share of orders since launch that are night orders (%)
SELECT
    count(*) FILTER (WHERE is_night)                              AS night_orders,
    count(*)                                                      AS all_orders,
    round(100.0 * count(*) FILTER (WHERE is_night) / count(*), 2) AS night_share_pct
FROM orders_clean
WHERE since_launch;

-- @Q4 | Average order value (GMV) of night and of day orders since launch
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
    count(*)                                       AS orders,
    round(avg(gmv), 2)                             AS aov_gmv
FROM orders_clean
WHERE since_launch
GROUP BY 1
ORDER BY 1 DESC;

-- @Q5 | On-time % (delivered_minutes <= promised_minutes), night vs day, since launch
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
    count(*)                                       AS orders,
    round(100.0 * avg(CAST(on_time AS INTEGER)), 2) AS on_time_pct
FROM orders_clean
WHERE since_launch
GROUP BY 1
ORDER BY 1 DESC;

-- @Q6 | Contribution margin per order, night vs day, since launch
-- net revenue = 22% x (GMV - discount) + delivery fee
-- CM          = net revenue - rider cost (by IST hour) - packaging - night store cost
-- Night store cost comes from the store_nights calendar grid (16 night-enabled
-- stores x every night since launch x INR 2,300), so store-nights with zero
-- orders are still charged.
WITH o AS (
    SELECT
        CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
        count(*)               AS orders,
        sum(net_revenue)       AS net_revenue,
        sum(rider_cost)        AS rider_cost,
        sum(packaging_cost)    AS packaging_cost
    FROM orders_clean
    WHERE since_launch
    GROUP BY 1
),
s AS (
    SELECT 'night' AS period, sum(store_night_cost) AS store_cost FROM store_nights
)
SELECT
    o.period,
    o.orders,
    round(o.net_revenue / o.orders, 2)                 AS net_revenue_per_order,
    round(o.rider_cost / o.orders, 2)                  AS rider_per_order,
    round(o.packaging_cost / o.orders, 2)              AS packaging_per_order,
    round(COALESCE(s.store_cost, 0) / o.orders, 2)     AS store_cost_per_order,
    round((o.net_revenue - o.rider_cost - o.packaging_cost
           - COALESCE(s.store_cost, 0)) / o.orders, 2) AS contribution_margin_per_order
FROM o LEFT JOIN s USING (period)
ORDER BY o.period DESC;

-- @Q7 | City with the most negative contribution margin per night order
WITH o AS (
    SELECT city, count(*) AS night_orders, sum(cm_before_store) AS cm_before_store
    FROM orders_clean
    WHERE since_launch AND is_night
    GROUP BY city
),
s AS (
    SELECT city, sum(store_night_cost) AS store_cost FROM store_nights GROUP BY city
)
SELECT
    o.city,
    o.night_orders,
    round(o.cm_before_store / o.night_orders, 2)                 AS cm_before_store_per_order,
    round(s.store_cost / o.night_orders, 2)                      AS store_cost_per_order,
    round((o.cm_before_store - s.store_cost) / o.night_orders, 2) AS cm_per_night_order
FROM o JOIN s USING (city)
ORDER BY cm_per_night_order ASC;

-- @Q8 | Night repeat rate: of customers with >= 1 night order since launch, % with >= 2
WITH c AS (
    SELECT customer_id, count(*) AS night_orders
    FROM orders_clean
    WHERE since_launch AND is_night
    GROUP BY customer_id
)
SELECT
    count(*)                                                        AS night_customers,
    count(*) FILTER (WHERE night_orders >= 2)                       AS repeat_customers,
    round(100.0 * count(*) FILTER (WHERE night_orders >= 2) / count(*), 2) AS night_repeat_rate_pct
FROM c;

-- @Q9 | Refund rate (refunded GMV as % of GMV), night vs day, since launch
-- Refunds are attributed to the order they refund (its city, its hour),
-- not to the moment the refund row was written.
SELECT
    CASE WHEN is_night THEN 'night' ELSE 'day' END     AS period,
    round(sum(refund_amount), 2)                       AS refunded_gmv,
    round(sum(gmv), 2)                                 AS gmv,
    round(100.0 * sum(refund_amount) / sum(gmv), 2)    AS refund_rate_pct
FROM orders_clean
WHERE since_launch
GROUP BY 1
ORDER BY 1 DESC;

-- @Q10 | Duplicate order rows removed
SELECT
    (SELECT count(*) FROM stg_typed) - (SELECT count(*) FROM stg_dedup) AS duplicate_rows_removed,
    (SELECT count(*) FROM stg_typed)                                    AS raw_rows,
    (SELECT count(*) FROM stg_dedup)                                    AS distinct_order_ids;

-- @Q11 | Raw rows with timestamps stamped in UTC
SELECT
    count(*) FILTER (WHERE created_at LIKE '%Z') AS utc_rows,
    count(*)                                     AS raw_rows
FROM raw_orders;

-- @Q12 | Experiment: night orders per assigned user since launch, and % lift
-- Denominator = every assigned user (intention-to-treat), not just buyers.
WITH a AS (
    SELECT experiment_group, count(*) AS assigned_users
    FROM raw_experiment
    GROUP BY 1
),
n AS (
    SELECT experiment_group, count(*) AS night_orders
    FROM orders_clean
    WHERE since_launch AND is_night
    GROUP BY 1
),
g AS (
    SELECT a.experiment_group, a.assigned_users, n.night_orders,
           n.night_orders * 1.0 / a.assigned_users AS night_orders_per_user
    FROM a JOIN n USING (experiment_group)
)
SELECT
    experiment_group,
    assigned_users,
    night_orders,
    round(night_orders_per_user, 4) AS night_orders_per_user,
    round(100.0 * (night_orders_per_user
          / max(night_orders_per_user) FILTER (WHERE experiment_group = 'control') OVER () - 1), 2)
        AS lift_vs_control_pct
FROM g
ORDER BY experiment_group DESC;
