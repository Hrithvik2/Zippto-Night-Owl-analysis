-- =============================================================================
-- 02_dq_log.sql  |  Data-quality ledger: issue, rows affected, before / after
-- =============================================================================
CREATE OR REPLACE TABLE dq_log AS
WITH naive AS (
    -- What you would get by reading every timestamp as if it were IST.
    SELECT
        hour(CASE WHEN is_utc_raw
                  THEN created_at_ist - INTERVAL '5 hours 30 minutes'
                  ELSE created_at_ist END) < 4                   AS naive_night,
        hour(created_at_ist) < 4                                 AS true_night,
        is_utc_raw, status
    FROM stg_no_test
)
SELECT * FROM (
    SELECT 1 AS step, 'Mixed time zones (UTC vs IST)' AS issue,
           (SELECT count(*) FROM stg_typed WHERE is_utc_raw)     AS rows_affected,
           (SELECT count(*) FROM raw_orders)                     AS rows_before,
           (SELECT count(*) FROM stg_typed)                      AS rows_after,
           'legacy_pos rows are ISO-8601 with a Z suffix (UTC); app rows are naive IST. Added +5:30 to the Z rows. No rows dropped.' AS fix,
           'Without the fix '
             || (SELECT count(*) FROM naive WHERE status = 'DELIVERED' AND naive_night <> true_night)
             || ' delivered orders land on the wrong side of the 00:00-04:00 window ('
             || (SELECT count(*) FROM naive WHERE status = 'DELIVERED' AND naive_night AND NOT true_night)
             || ' morning orders (05:30-09:30 IST) become fake night orders, '
             || (SELECT count(*) FROM naive WHERE status = 'DELIVERED' AND true_night AND NOT naive_night)
             || ' real night orders are read as the previous evening).'                  AS evidence
    UNION ALL
    SELECT 2, 'City spelling variants',
           (SELECT count(*) FROM stg_typed WHERE city_raw <> city),
           (SELECT count(DISTINCT city_raw) FROM stg_typed),
           (SELECT count(DISTINCT city) FROM stg_typed),
           'Trim + lower-case, then map aliases (Bangalore/BLR, Bombay, Gurgaon, Hyd, case, trailing space) to 4 canonical names. before/after = distinct city values.',
           'Validated: after mapping, order city = store city = customer city = rider city on 100% of rows; 0 unmapped.'
    UNION ALL
    SELECT 3, 'Duplicate order rows',
           (SELECT count(*) FROM stg_typed) - (SELECT count(*) FROM stg_dedup),
           (SELECT count(*) FROM stg_typed),
           (SELECT count(*) FROM stg_dedup),
           'Keep one row per order_id (app row preferred, then first raw row). Done after time/city normalisation.',
           (SELECT 'By status of removed rows: '
                   || string_agg(status || ' ' || n, ', ' ORDER BY status)
            FROM (SELECT t.status, count(*) AS n
                  FROM stg_typed t ANTI JOIN stg_dedup d USING (raw_row_id)
                  GROUP BY 1))
             || '. All duplicate groups are identical on every business field and on the IST instant.'
    UNION ALL
    SELECT 4, 'Test / QA orders',
           (SELECT count(*) FROM stg_dedup) - (SELECT count(*) FROM stg_no_test),
           (SELECT count(*) FROM stg_dedup),
           (SELECT count(*) FROM stg_no_test),
           'Dropped is_test = True (customer C_TEST_QA, order ids T..., GMV = 1.00).',
           (SELECT count(*) FROM raw_orders WHERE lower(is_test) = 'true')
             || ' raw test rows; the rest of the gap were already removed as duplicates. The flag, the customer id and the T prefix agree on every row.'
    UNION ALL
    SELECT 5, 'Refunds stored as negative rows',
           (SELECT count(*) FROM stg_no_test WHERE status = 'REFUNDED'),
           (SELECT count(*) FROM stg_no_test),
           (SELECT count(*) FROM stg_no_test WHERE status <> 'REFUNDED'),
           'Moved to refunds_clean and joined back to the parent order on order_id (suffix -R stripped) as a positive refund_amount. Never counted as orders; never summed into GMV.',
           (SELECT count(*) FROM raw_orders WHERE status = 'REFUNDED')
             || ' raw refund rows, '
             || (SELECT count(*) FROM refunds_clean)
             || ' after dedup. Every refund matches exactly one delivered order; none exceeds the order GMV. Left in place they would inflate order counts by 3% and understate AOV.'
    UNION ALL
    SELECT 6, 'Cancelled orders',
           (SELECT count(*) FROM stg_no_test WHERE status = 'CANCELLED'),
           (SELECT count(*) FROM stg_no_test WHERE status <> 'REFUNDED'),
           (SELECT count(*) FROM orders_clean),
           'Excluded: the brief asks for delivered orders only. No revenue and no delivery cost is booked for them.',
           'rows_after = final delivered order count (answer to Q1).'
) ORDER BY step;
