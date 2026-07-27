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


def fetch_active_products(database_engine: Engine) -> list[ProductRecord]:
    """Return active products from PostgreSQL."""

    with database_engine.connect() as connection:
        rows = connection.execute(_ACTIVE_PRODUCTS_QUERY).mappings().all()

    return [ProductRecord(**row) for row in rows]
