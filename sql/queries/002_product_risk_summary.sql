-- 汇总每件商品的销量、评论和退款指标。
-- 各类指标先分别聚合，再进行连接，避免多张一对多表直接连接时重复计数。
WITH sales_stats AS (
    SELECT
        product_id,
        SUM(quantity) AS units_sold,
        COUNT(DISTINCT order_id) AS order_count,
        SUM(quantity * unit_price) AS sales_amount
    FROM order_items
    GROUP BY product_id
),

review_stats AS (
    SELECT
        oi.product_id,
        COUNT(r.review_id) AS review_count,
        ROUND(AVG(r.rating), 2) AS average_rating,
        COUNT(*) FILTER (WHERE r.rating <= 2) AS low_rating_count
    FROM reviews AS r
    JOIN order_items AS oi
        ON r.order_item_id = oi.order_item_id
    GROUP BY oi.product_id
),

refund_stats AS (
    SELECT
        oi.product_id,
        COUNT(DISTINCT rf.order_item_id) AS refunded_item_count,
        SUM(rf.refund_amount) AS refund_amount
    FROM refunds AS rf
    JOIN order_items AS oi
        ON rf.order_item_id = oi.order_item_id
    GROUP BY oi.product_id
)

SELECT
    p.sku,
    p.product_name,
    COALESCE(s.units_sold, 0) AS units_sold,
    COALESCE(s.sales_amount, 0) AS sales_amount,
    COALESCE(rv.review_count, 0) AS review_count,
    rv.average_rating,
    COALESCE(rv.low_rating_count, 0) AS low_rating_count,
    COALESCE(rf.refunded_item_count, 0) AS refunded_item_count,
    COALESCE(rf.refund_amount, 0) AS refund_amount,
    ROUND(
        100.0 * COALESCE(rf.refunded_item_count, 0)
        / NULLIF(s.units_sold, 0),
        2
    ) AS refund_rate_percent
FROM products AS p
LEFT JOIN sales_stats AS s
    ON p.product_id = s.product_id
LEFT JOIN review_stats AS rv
    ON p.product_id = rv.product_id
LEFT JOIN refund_stats AS rf
    ON p.product_id = rf.product_id
ORDER BY
    refund_rate_percent DESC,
    rv.average_rating ASC NULLS LAST;
