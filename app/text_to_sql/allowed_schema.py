"""Machine-readable V2-5A allowlist for future SQL candidate validation.

This module describes policy only. It does not parse or execute SQL.
"""

from dataclasses import dataclass


ANALYTICS_SCHEMA = "text2sql_analytics"
DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_JOINS = 3


@dataclass(frozen=True)
class AllowedRelation:
    """One logical read-only relation exposed to Text-to-SQL."""

    name: str
    columns: frozenset[str]


ALLOWED_RELATIONS = {
    "products": AllowedRelation(
        name="products",
        columns=frozenset(
            {"product_id", "sku", "product_name", "category", "status"}
        ),
    ),
    "order_lines": AllowedRelation(
        name="order_lines",
        columns=frozenset(
            {
                "order_item_id",
                "order_id",
                "product_id",
                "order_date",
                "order_status",
                "quantity",
                "unit_price",
            }
        ),
    ),
    "reviews": AllowedRelation(
        name="reviews",
        columns=frozenset(
            {"review_id", "order_item_id", "rating", "review_date"}
        ),
    ),
    "refunds": AllowedRelation(
        name="refunds",
        columns=frozenset(
            {
                "refund_id",
                "order_item_id",
                "refund_amount",
                "refund_reason",
                "refund_status",
                "requested_at",
                "resolved_at",
            }
        ),
    ),
}

# Each tuple is directional only for stable representation. A future validator
# may accept either side as the left relation while requiring equality between
# exactly these two columns.
ALLOWED_JOINS = frozenset(
    {
        ("products", "product_id", "order_lines", "product_id"),
        ("order_lines", "order_item_id", "reviews", "order_item_id"),
        ("order_lines", "order_item_id", "refunds", "order_item_id"),
    }
)
ALLOWED_FUNCTIONS = frozenset(
    {
        "avg",
        "coalesce",
        "count",
        "date_trunc",
        "max",
        "min",
        "nullif",
        "round",
        "sum",
    }
)

# Kept explicit so a future validator fails closed even if name resolution or
# parser behavior changes.
FORBIDDEN_SCHEMAS = frozenset({"information_schema", "pg_catalog", "public"})
FORBIDDEN_RELATIONS = frozenset(
    {
        "agent_runs",
        "agent_trace_steps",
        "agent_trace_attempts",
        "customers",
        "shipments",
        "support_tickets",
    }
)
FORBIDDEN_COLUMNS = frozenset(
    {
        "customer_id",
        "email",
        "full_name",
        "review_text",
        "tracking_number",
        "description",
        "query",
        "arguments",
        "result",
        "final_answer",
    }
)
