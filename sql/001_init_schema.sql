BEGIN;

-- 1. Product catalogue
CREATE TABLE IF NOT EXISTS products (
    product_id BIGSERIAL PRIMARY KEY,
    sku VARCHAR(50) NOT NULL UNIQUE,
    product_name VARCHAR(200) NOT NULL,
    category VARCHAR(100) NOT NULL,
    unit_price NUMERIC(12, 2) NOT NULL CHECK (unit_price >= 0),
    status VARCHAR(20) NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive', 'discontinued')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. Customers who place orders and submit reviews
CREATE TABLE IF NOT EXISTS customers (
    customer_id BIGSERIAL PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    full_name VARCHAR(150) NOT NULL,
    region VARCHAR(100),
    registered_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 3. One order belongs to one customer
CREATE TABLE IF NOT EXISTS orders (
    order_id BIGSERIAL PRIMARY KEY,
    customer_id BIGINT NOT NULL
        REFERENCES customers(customer_id),
    order_status VARCHAR(20) NOT NULL
        CHECK (
            order_status IN (
                'pending',
                'paid',
                'shipped',
                'delivered',
                'cancelled',
                'refunded'
            )
        ),
    order_date TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    total_amount NUMERIC(12, 2) NOT NULL CHECK (total_amount >= 0),
    sales_channel VARCHAR(50) NOT NULL DEFAULT 'online'
);

-- 4. One order can contain multiple products
CREATE TABLE IF NOT EXISTS order_items (
    order_item_id BIGSERIAL PRIMARY KEY,
    order_id BIGINT NOT NULL
        REFERENCES orders(order_id) ON DELETE CASCADE,
    product_id BIGINT NOT NULL
        REFERENCES products(product_id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(12, 2) NOT NULL CHECK (unit_price >= 0),
    UNIQUE (order_id, product_id)
);

-- 5. A customer can review a purchased product once per order
CREATE TABLE IF NOT EXISTS reviews (
    review_id BIGSERIAL PRIMARY KEY,
    order_item_id BIGINT NOT NULL
        REFERENCES order_items(order_item_id) ON DELETE CASCADE,
    customer_id BIGINT NOT NULL
        REFERENCES customers(customer_id),
    rating SMALLINT NOT NULL CHECK (rating BETWEEN 1 AND 5),
    review_text TEXT NOT NULL CHECK (char_length(review_text) >= 3),
    review_date TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (order_item_id, customer_id)
);

-- 6. Refund requests are tied to a specific purchased item
CREATE TABLE IF NOT EXISTS refunds (
    refund_id BIGSERIAL PRIMARY KEY,
    order_item_id BIGINT NOT NULL
        REFERENCES order_items(order_item_id),
    refund_amount NUMERIC(12, 2) NOT NULL CHECK (refund_amount > 0),
    refund_reason VARCHAR(100) NOT NULL,
    refund_status VARCHAR(20) NOT NULL
        CHECK (refund_status IN ('requested', 'approved', 'rejected', 'completed')),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMPTZ,
    CHECK (resolved_at IS NULL OR resolved_at >= requested_at)
);

-- 7. Shipment information for an order
CREATE TABLE IF NOT EXISTS shipments (
    shipment_id BIGSERIAL PRIMARY KEY,
    order_id BIGINT NOT NULL UNIQUE
        REFERENCES orders(order_id) ON DELETE CASCADE,
    carrier VARCHAR(100) NOT NULL,
    tracking_number VARCHAR(100) UNIQUE,
    shipment_status VARCHAR(30) NOT NULL
        CHECK (
            shipment_status IN (
                'preparing',
                'in_transit',
                'delivered',
                'delayed',
                'lost'
            )
        ),
    shipped_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ,
    CHECK (
        delivered_at IS NULL
        OR shipped_at IS NULL
        OR delivered_at >= shipped_at
    )
);

-- 8. Customer-service cases; an order is optional for general enquiries
CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id BIGSERIAL PRIMARY KEY,
    customer_id BIGINT NOT NULL
        REFERENCES customers(customer_id),
    order_id BIGINT
        REFERENCES orders(order_id) ON DELETE SET NULL,
    issue_type VARCHAR(50) NOT NULL,
    priority VARCHAR(10) NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
    ticket_status VARCHAR(20) NOT NULL DEFAULT 'open'
        CHECK (ticket_status IN ('open', 'in_progress', 'resolved', 'closed')),
    description TEXT NOT NULL CHECK (char_length(description) >= 3),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMPTZ,
    CHECK (resolved_at IS NULL OR resolved_at >= created_at)
);

-- Foreign-key and analysis indexes used by common business queries
CREATE INDEX IF NOT EXISTS idx_orders_customer_id
    ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_order_date
    ON orders(order_date);
CREATE INDEX IF NOT EXISTS idx_order_items_product_id
    ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_reviews_rating
    ON reviews(rating);
CREATE INDEX IF NOT EXISTS idx_reviews_review_date
    ON reviews(review_date);
CREATE INDEX IF NOT EXISTS idx_refunds_order_item_id
    ON refunds(order_item_id);
CREATE INDEX IF NOT EXISTS idx_refunds_requested_at
    ON refunds(requested_at);
CREATE INDEX IF NOT EXISTS idx_support_tickets_customer_id
    ON support_tickets(customer_id);

COMMIT;
