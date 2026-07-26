BEGIN;

-- Products
INSERT INTO products (
    product_id, sku, product_name, category, unit_price, status
) VALUES
    (1, 'SKU-001', '无线蓝牙耳机', '数码配件', 299.00, 'active'),
    (2, 'SKU-002', '便携榨汁杯', '小家电', 159.00, 'active'),
    (3, 'SKU-003', '人体工学键盘', '办公设备', 499.00, 'active'),
    (4, 'SKU-004', '智能体脂秤', '智能家居', 219.00, 'active'),
    (5, 'SKU-005', '旅行双肩包', '箱包', 269.00, 'active'),
    (6, 'SKU-006', 'USB-C 充电器', '数码配件', 129.00, 'active')
ON CONFLICT (product_id) DO NOTHING;

-- Customers
INSERT INTO customers (
    customer_id, email, full_name, region
) VALUES
    (1, 'alice@example.com', '陈悦', '上海'),
    (2, 'bob@example.com', '李明', '深圳'),
    (3, 'carol@example.com', '王琳', '北京'),
    (4, 'david@example.com', '赵凯', '广州'),
    (5, 'emma@example.com', '周宁', '杭州')
ON CONFLICT (customer_id) DO NOTHING;

-- Orders
INSERT INTO orders (
    order_id,
    customer_id,
    order_status,
    order_date,
    total_amount,
    sales_channel
) VALUES
    (1, 1, 'delivered', '2026-07-01 10:00:00+08', 299.00, 'app'),
    (2, 2, 'delivered', '2026-07-03 14:30:00+08', 159.00, 'web'),
    (3, 3, 'delivered', '2026-07-05 09:20:00+08', 628.00, 'app'),
    (4, 1, 'refunded',  '2026-07-08 16:10:00+08', 159.00, 'app'),
    (5, 4, 'delivered', '2026-07-10 11:40:00+08', 488.00, 'web'),
    (6, 5, 'shipped',   '2026-07-15 18:05:00+08', 269.00, 'app'),
    (7, 2, 'refunded',  '2026-07-18 13:15:00+08', 219.00, 'web'),
    (8, 3, 'paid',      '2026-07-22 20:00:00+08', 129.00, 'app')
ON CONFLICT (order_id) DO NOTHING;

-- Items purchased in each order
INSERT INTO order_items (
    order_item_id, order_id, product_id, quantity, unit_price
) VALUES
    (1, 1, 1, 1, 299.00),
    (2, 2, 2, 1, 159.00),
    (3, 3, 3, 1, 499.00),
    (4, 3, 6, 1, 129.00),
    (5, 4, 2, 1, 159.00),
    (6, 5, 4, 1, 219.00),
    (7, 5, 5, 1, 269.00),
    (8, 6, 5, 1, 269.00),
    (9, 7, 4, 1, 219.00),
    (10, 8, 6, 1, 129.00)
ON CONFLICT (order_item_id) DO NOTHING;

-- Reviews: products 2 and 4 deliberately contain negative signals
INSERT INTO reviews (
    review_id,
    order_item_id,
    customer_id,
    rating,
    review_text,
    review_date
) VALUES
    (1, 1, 1, 5, '音质清晰，连接速度很快。', '2026-07-08 12:00:00+08'),
    (2, 2, 2, 2, '物流晚了三天，杯盖还有轻微漏水。', '2026-07-12 09:30:00+08'),
    (3, 3, 3, 4, '键盘手感不错，但体积比预期大。', '2026-07-14 15:20:00+08'),
    (4, 5, 1, 1, '使用两次后电机停止工作，申请退款。', '2026-07-16 18:40:00+08'),
    (5, 6, 4, 2, '测量结果不稳定，每次数字差距较大。', '2026-07-18 11:10:00+08'),
    (6, 7, 4, 5, '容量大，背起来也很舒服。', '2026-07-18 11:20:00+08')
ON CONFLICT (review_id) DO NOTHING;

-- Refunds
INSERT INTO refunds (
    refund_id,
    order_item_id,
    refund_amount,
    refund_reason,
    refund_status,
    requested_at,
    resolved_at
) VALUES
    (
        1, 5, 159.00, 'product_defect', 'completed',
        '2026-07-16 19:00:00+08', '2026-07-18 10:00:00+08'
    ),
    (
        2, 9, 219.00, 'inaccurate_measurement', 'completed',
        '2026-07-23 08:30:00+08', '2026-07-24 16:00:00+08'
    ),
    (
        3, 2, 159.00, 'leaking_lid', 'requested',
        '2026-07-24 10:15:00+08', NULL
    )
ON CONFLICT (refund_id) DO NOTHING;

-- One shipment per applicable order
INSERT INTO shipments (
    shipment_id,
    order_id,
    carrier,
    tracking_number,
    shipment_status,
    shipped_at,
    delivered_at
) VALUES
    (
        1, 1, '顺丰', 'SF100001', 'delivered',
        '2026-07-02 09:00:00+08', '2026-07-04 14:00:00+08'
    ),
    (
        2, 2, '中通', 'ZT100002', 'delivered',
        '2026-07-04 10:00:00+08', '2026-07-10 18:00:00+08'
    ),
    (
        3, 3, '京东物流', 'JD100003', 'delivered',
        '2026-07-06 08:30:00+08', '2026-07-08 12:00:00+08'
    ),
    (
        4, 4, '圆通', 'YT100004', 'delivered',
        '2026-07-09 09:20:00+08', '2026-07-12 16:00:00+08'
    ),
    (
        5, 5, '顺丰', 'SF100005', 'delivered',
        '2026-07-11 10:30:00+08', '2026-07-13 13:00:00+08'
    ),
    (
        6, 6, '申通', 'ST100006', 'in_transit',
        '2026-07-16 09:00:00+08', NULL
    ),
    (
        7, 7, '中通', 'ZT100007', 'delayed',
        '2026-07-19 10:00:00+08', NULL
    )
ON CONFLICT (shipment_id) DO NOTHING;

-- Customer support cases
INSERT INTO support_tickets (
    ticket_id,
    customer_id,
    order_id,
    issue_type,
    priority,
    ticket_status,
    description,
    created_at,
    resolved_at
) VALUES
    (
        1, 2, 2, 'delivery_delay', 'medium', 'resolved',
        '订单物流长时间没有更新。',
        '2026-07-08 09:00:00+08', '2026-07-10 19:00:00+08'
    ),
    (
        2, 1, 4, 'product_defect', 'high', 'resolved',
        '榨汁杯电机无法启动，要求退款。',
        '2026-07-16 18:50:00+08', '2026-07-18 10:00:00+08'
    ),
    (
        3, 5, 6, 'delivery_tracking', 'low', 'open',
        '希望查询旅行包当前物流位置。',
        '2026-07-23 12:30:00+08', NULL
    ),
    (
        4, 2, 7, 'product_quality', 'high', 'in_progress',
        '体脂秤测量结果波动较大。',
        '2026-07-23 08:20:00+08', NULL
    )
ON CONFLICT (ticket_id) DO NOTHING;

-- Explicit IDs were used above, so advance the BIGSERIAL sequences.
SELECT setval(
    pg_get_serial_sequence('products', 'product_id'),
    (SELECT MAX(product_id) FROM products)
);
SELECT setval(
    pg_get_serial_sequence('customers', 'customer_id'),
    (SELECT MAX(customer_id) FROM customers)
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
    pg_get_serial_sequence('reviews', 'review_id'),
    (SELECT MAX(review_id) FROM reviews)
);
SELECT setval(
    pg_get_serial_sequence('refunds', 'refund_id'),
    (SELECT MAX(refund_id) FROM refunds)
);
SELECT setval(
    pg_get_serial_sequence('shipments', 'shipment_id'),
    (SELECT MAX(shipment_id) FROM shipments)
);
SELECT setval(
    pg_get_serial_sequence('support_tickets', 'ticket_id'),
    (SELECT MAX(ticket_id) FROM support_tickets)
);

COMMIT;
