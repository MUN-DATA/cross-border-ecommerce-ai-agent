BEGIN;

-- V2 deterministic data for two-window operations investigation cases.
-- Analysis date: 2026-08-14 (Asia/Shanghai)
-- Previous window: 2026-06-16 through 2026-07-15
-- Current window:  2026-07-16 through 2026-08-14

-- The original seed already contains one eligible SKU-001 order in the
-- previous window (order_id=1). Add nine more previous-window orders so the
-- eligible order-line denominator is exactly 10.
INSERT INTO orders (
    order_id,
    customer_id,
    order_status,
    order_date,
    total_amount,
    sales_channel
) VALUES
    (9,  1, 'delivered', '2026-06-17 10:00:00+08', 299.00, 'app'),
    (10, 2, 'delivered', '2026-06-20 10:00:00+08', 299.00, 'web'),
    (11, 3, 'delivered', '2026-06-23 10:00:00+08', 299.00, 'app'),
    (12, 4, 'delivered', '2026-06-26 10:00:00+08', 299.00, 'web'),
    (13, 5, 'delivered', '2026-06-29 10:00:00+08', 299.00, 'app'),
    (14, 1, 'delivered', '2026-07-02 10:00:00+08', 299.00, 'web'),
    (15, 2, 'delivered', '2026-07-06 10:00:00+08', 299.00, 'app'),
    (16, 3, 'delivered', '2026-07-10 10:00:00+08', 299.00, 'web'),
    (17, 4, 'refunded',  '2026-07-14 10:00:00+08', 299.00, 'app'),
    (18, 5, 'refunded',  '2026-07-17 10:00:00+08', 299.00, 'app'),
    (19, 1, 'delivered', '2026-07-20 10:00:00+08', 299.00, 'web'),
    (20, 2, 'refunded',  '2026-07-23 10:00:00+08', 299.00, 'app'),
    (21, 3, 'delivered', '2026-07-26 10:00:00+08', 299.00, 'web'),
    (22, 4, 'delivered', '2026-07-29 10:00:00+08', 299.00, 'app'),
    (23, 5, 'delivered', '2026-08-01 10:00:00+08', 299.00, 'web'),
    (24, 1, 'delivered', '2026-08-04 10:00:00+08', 299.00, 'app'),
    (25, 2, 'delivered', '2026-08-07 10:00:00+08', 299.00, 'web'),
    (26, 3, 'delivered', '2026-08-10 10:00:00+08', 299.00, 'app'),
    (27, 4, 'delivered', '2026-08-13 10:00:00+08', 299.00, 'web'),
    -- Paid orders are intentionally excluded from the eligible denominator.
    (28, 5, 'paid',      '2026-08-14 10:00:00+08', 299.00, 'app')
ON CONFLICT (order_id) DO NOTHING;

INSERT INTO order_items (
    order_item_id,
    order_id,
    product_id,
    quantity,
    unit_price
) VALUES
    (11, 9,  1, 1, 299.00),
    (12, 10, 1, 1, 299.00),
    (13, 11, 1, 1, 299.00),
    (14, 12, 1, 1, 299.00),
    (15, 13, 1, 1, 299.00),
    (16, 14, 1, 1, 299.00),
    (17, 15, 1, 1, 299.00),
    (18, 16, 1, 1, 299.00),
    (19, 17, 1, 1, 299.00),
    (20, 18, 1, 1, 299.00),
    (21, 19, 1, 1, 299.00),
    (22, 20, 1, 1, 299.00),
    (23, 21, 1, 1, 299.00),
    (24, 22, 1, 1, 299.00),
    (25, 23, 1, 1, 299.00),
    (26, 24, 1, 1, 299.00),
    (27, 25, 1, 1, 299.00),
    (28, 26, 1, 1, 299.00),
    (29, 27, 1, 1, 299.00),
    (30, 28, 1, 1, 299.00)
ON CONFLICT (order_item_id) DO NOTHING;

INSERT INTO refunds (
    refund_id,
    order_item_id,
    refund_amount,
    refund_reason,
    refund_status,
    requested_at,
    resolved_at
) VALUES
    -- One previous-window refund request: 1 / 10 = 10%.
    (
        4, 19, 299.00, 'audio_dropout', 'completed',
        '2026-07-15 09:00:00+08', '2026-07-15 18:00:00+08'
    ),
    -- Four current-window refund requests: 4 / 10 = 40%.
    (
        5, 20, 299.00, 'audio_dropout', 'completed',
        '2026-07-20 09:00:00+08', '2026-07-21 18:00:00+08'
    ),
    (
        6, 22, 299.00, 'audio_dropout', 'approved',
        '2026-07-26 09:00:00+08', '2026-07-27 18:00:00+08'
    ),
    (
        7, 25, 299.00, 'battery_failure', 'requested',
        '2026-08-04 09:00:00+08', NULL
    ),
    (
        8, 28, 299.00, 'audio_dropout', 'rejected',
        '2026-08-12 09:00:00+08', '2026-08-13 18:00:00+08'
    ),
    -- Cross-window negative control: the order belongs to the previous window
    -- while the request belongs to the current window, so neither cohort rate
    -- may count it.
    (
        9, 18, 299.00, 'late_request', 'completed',
        '2026-07-18 09:00:00+08', '2026-07-19 18:00:00+08'
    )
ON CONFLICT (refund_id) DO NOTHING;

INSERT INTO reviews (
    review_id,
    order_item_id,
    customer_id,
    rating,
    review_text,
    review_date
) VALUES
    (7, 19, 4, 4, '整体音质不错，暂未遇到连接问题。', '2026-07-15 12:00:00+08'),
    (8, 20, 5, 1, '左耳频繁断连，重新配对后仍然出现。', '2026-07-21 12:00:00+08'),
    (9, 22, 2, 2, '连接不稳定，走动时声音会反复中断。', '2026-07-27 12:00:00+08'),
    (10, 25, 5, 1, '续航明显不足，充满电后很快就没电。', '2026-08-05 12:00:00+08'),
    (11, 29, 4, 4, '佩戴舒适，连接速度也比较快。', '2026-08-14 12:00:00+08')
ON CONFLICT (review_id) DO NOTHING;

-- V2-3 representative trend cases. The three products share twenty orders,
-- while each product still has one distinct order line per order. This keeps
-- every denominator at exactly ten lines per window without duplicating
-- unrelated order headers.
INSERT INTO products (
    product_id, sku, product_name, category, unit_price, status
) VALUES
    (7, 'SKU-007', '桌面补光灯', '数码配件', 100.00, 'active'),
    (8, 'SKU-008', '便携收纳盒', '家居用品', 100.00, 'active'),
    (9, 'SKU-009', '旅行转换插头', '数码配件', 100.00, 'active'),
    (10, 'SKU-010', '磁吸理线器', '办公设备', 80.00, 'active')
ON CONFLICT (product_id) DO NOTHING;

INSERT INTO orders (
    order_id,
    customer_id,
    order_status,
    order_date,
    total_amount,
    sales_channel
)
SELECT
    29 + day_index,
    1 + (day_index % 5),
    'delivered',
    TIMESTAMPTZ '2026-06-17 10:00:00+08'
        + day_index * INTERVAL '3 days',
    300.00,
    CASE WHEN day_index % 2 = 0 THEN 'app' ELSE 'web' END
FROM generate_series(0, 9) AS series(day_index)
UNION ALL
SELECT
    39 + day_index,
    1 + (day_index % 5),
    'delivered',
    TIMESTAMPTZ '2026-07-17 10:00:00+08'
        + day_index * INTERVAL '3 days',
    300.00,
    CASE WHEN day_index % 2 = 0 THEN 'app' ELSE 'web' END
FROM generate_series(0, 9) AS series(day_index)
ON CONFLICT (order_id) DO NOTHING;

INSERT INTO order_items (
    order_item_id,
    order_id,
    product_id,
    quantity,
    unit_price
)
SELECT
    31 + (order_id - 29) * 3 + product_offset,
    order_id,
    7 + product_offset,
    1,
    100.00
FROM generate_series(29, 48) AS orders(order_id)
CROSS JOIN generate_series(0, 2) AS products(product_offset)
ON CONFLICT (order_item_id) DO NOTHING;

-- SKU-010 has ten previous-window lines but only two current-window lines,
-- providing the opposite insufficient-history boundary from SKU-006.
INSERT INTO order_items (
    order_item_id,
    order_id,
    product_id,
    quantity,
    unit_price
)
SELECT
    91 + (order_id - 29),
    order_id,
    10,
    1,
    80.00
FROM generate_series(29, 40) AS orders(order_id)
ON CONFLICT (order_item_id) DO NOTHING;

INSERT INTO refunds (
    refund_id,
    order_item_id,
    refund_amount,
    refund_reason,
    refund_status,
    requested_at,
    resolved_at
) VALUES
    -- SKU-007 decreases from 4 / 10 (40%) to 1 / 10 (10%).
    (10, 31, 100.00, 'damaged_packaging', 'completed',
        '2026-06-18 09:00:00+08', '2026-06-18 18:00:00+08'),
    (11, 34, 100.00, 'damaged_packaging', 'completed',
        '2026-06-21 09:00:00+08', '2026-06-21 18:00:00+08'),
    (12, 37, 100.00, 'damaged_packaging', 'completed',
        '2026-06-24 09:00:00+08', '2026-06-24 18:00:00+08'),
    (13, 40, 100.00, 'damaged_packaging', 'completed',
        '2026-06-27 09:00:00+08', '2026-06-27 18:00:00+08'),
    (14, 61, 100.00, 'damaged_packaging', 'requested',
        '2026-07-18 09:00:00+08', NULL),
    -- SKU-008 remains unchanged at 2 / 10 (20%) in both windows.
    (15, 32, 100.00, 'size_mismatch', 'completed',
        '2026-06-18 09:10:00+08', '2026-06-18 18:10:00+08'),
    (16, 35, 100.00, 'size_mismatch', 'completed',
        '2026-06-21 09:10:00+08', '2026-06-21 18:10:00+08'),
    (17, 62, 100.00, 'size_mismatch', 'requested',
        '2026-07-18 09:10:00+08', NULL),
    (18, 65, 100.00, 'size_mismatch', 'approved',
        '2026-07-21 09:10:00+08', '2026-07-21 18:10:00+08'),
    -- SKU-009 decreases from 3 / 10 (30%) to 0 / 10 (0%). The current
    -- window intentionally has no refund reason or low-rating review, so the
    -- Tool must report a valid trend with partial cause evidence.
    (19, 33, 100.00, 'compatibility_issue', 'completed',
        '2026-06-18 09:20:00+08', '2026-06-18 18:20:00+08'),
    (20, 36, 100.00, 'compatibility_issue', 'completed',
        '2026-06-21 09:20:00+08', '2026-06-21 18:20:00+08'),
    (21, 39, 100.00, 'compatibility_issue', 'completed',
        '2026-06-24 09:20:00+08', '2026-06-24 18:20:00+08')
ON CONFLICT (refund_id) DO NOTHING;

SELECT setval(
    pg_get_serial_sequence('products', 'product_id'),
    (SELECT MAX(product_id) FROM products)
);
SELECT setval(
    pg_get_serial_sequence('orders', 'order_id'),
    (SELECT MAX(order_id) FROM orders)
);
SELECT setval(
    pg_get_serial_sequence('order_items', 'order_item_id'),
    (SELECT MAX(order_item_id) FROM order_items)
);
SELECT setval(
    pg_get_serial_sequence('refunds', 'refund_id'),
    (SELECT MAX(refund_id) FROM refunds)
);
SELECT setval(
    pg_get_serial_sequence('reviews', 'review_id'),
    (SELECT MAX(review_id) FROM reviews)
);

COMMIT;
