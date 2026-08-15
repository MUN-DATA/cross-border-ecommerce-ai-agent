BEGIN;

-- V2 deterministic data for the two-window SKU-001 operations investigation.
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
