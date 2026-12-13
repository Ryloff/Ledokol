-- Local demo only. A deterministic clock keeps the original daily totals intact.
CREATE OR REPLACE VIEW analytics.sales_feed AS
WITH ticks AS (
    SELECT t AS sold_at, n::integer AS seq
    FROM generate_series(
        '2026-12-11 00:00:00+03'::timestamptz, CURRENT_TIMESTAMP, interval '5 minutes'
    ) WITH ORDINALITY AS stream(t, n)
), recent AS (
    SELECT -seq AS order_id, (sold_at AT TIME ZONE 'Europe/Moscow')::date AS sale_date,
           sample.region, sample.category, sample.manager, sample.qty,
           greatest(1, round(sample.amount / 12.0)::integer) AS amount,
           round(sample.cost / 12.0)::integer AS cost, ticks.sold_at
    FROM ticks
    JOIN analytics.sales sample ON sample.order_id = 1001 + ((seq::bigint * 1543) % 5000)
)
SELECT order_id, sale_date, region, category, manager, qty, amount, cost,
       (sale_date + (order_id::bigint * 7919 % 86400) * interval '1 second')
           AT TIME ZONE 'Europe/Moscow' AS sold_at
FROM analytics.sales
UNION ALL
SELECT * FROM recent;
