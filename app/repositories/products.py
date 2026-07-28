from decimal import Decimal
from typing import TypedDict

from sqlalchemy import text
from sqlalchemy.engine import Engine


class ProductRecord(TypedDict):
    """Product fields returned by the data-access layer."""

    product_id: int
    sku: str
    product_name: str
    category: str
    unit_price: Decimal
    status: str


class ProductRiskRecord(TypedDict):
    """Aggregated sales, review, and refund metrics for one product."""

    product_id: int
    sku: str
    product_name: str
    units_sold: int
    sales_amount: Decimal
    review_count: int
    average_rating: Decimal | None
    low_rating_count: int
    refunded_item_count: int
    refund_amount: Decimal
    refund_rate_percent: Decimal


_ACTIVE_PRODUCTS_QUERY = text(
    """
    SELECT
        product_id,
        sku,
        product_name,
        category,
        unit_price,
        status
    FROM products
    WHERE status = 'active'
    ORDER BY product_id;
    """
)


_PRODUCT_RISK_QUERY = text(
    """
    WITH sales_stats AS (
        SELECT
            product_id,
            SUM(quantity) AS units_sold,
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
        p.product_id,
        p.sku,
        p.product_name,
        COALESCE(s.units_sold, 0) AS units_sold,
        COALESCE(s.sales_amount, 0) AS sales_amount,
        COALESCE(rv.review_count, 0) AS review_count,
        rv.average_rating,
        COALESCE(rv.low_rating_count, 0) AS low_rating_count,
        COALESCE(rf.refunded_item_count, 0) AS refunded_item_count,
        COALESCE(rf.refund_amount, 0) AS refund_amount,
        COALESCE(
            ROUND(
                100.0 * COALESCE(rf.refunded_item_count, 0)
                / NULLIF(s.units_sold, 0),
                2
            ),
            0
        ) AS refund_rate_percent
    FROM products AS p
    LEFT JOIN sales_stats AS s
        ON p.product_id = s.product_id
    LEFT JOIN review_stats AS rv
        ON p.product_id = rv.product_id
    LEFT JOIN refund_stats AS rf
        ON p.product_id = rf.product_id
    WHERE p.product_id = :product_id;
    """
)


def fetch_active_products(database_engine: Engine) -> list[ProductRecord]:
    """Return active products from PostgreSQL."""

    with database_engine.connect() as connection:
        rows = connection.execute(_ACTIVE_PRODUCTS_QUERY).mappings().all()

    return [ProductRecord(**row) for row in rows]


def fetch_product_risk(
    database_engine: Engine,
    product_id: int,
) -> ProductRiskRecord | None:
    """Return aggregated business metrics for one product."""

    with database_engine.connect() as connection:
        row = connection.execute(
            _PRODUCT_RISK_QUERY,
            {"product_id": product_id},
        ).mappings().one_or_none()

    if row is None:
        return None

    return ProductRiskRecord(**row)
