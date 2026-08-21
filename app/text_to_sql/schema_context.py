"""Render the minimum allowlisted schema exposed to SQL generation."""

from typing import Any

from app.text_to_sql.allowed_schema import (
    ALLOWED_FUNCTIONS,
    ALLOWED_JOINS,
    ALLOWED_RELATIONS,
    ANALYTICS_SCHEMA,
    DEFAULT_LIMIT,
    MAX_JOINS,
    MAX_LIMIT,
)


_COLUMN_TYPES = {
    "products": {
        "product_id": "bigint",
        "sku": "varchar",
        "product_name": "varchar",
        "category": "varchar",
        "status": "varchar",
    },
    "order_lines": {
        "order_item_id": "bigint",
        "order_id": "bigint",
        "product_id": "bigint",
        "order_date": "timestamptz",
        "order_status": "varchar",
        "quantity": "integer",
        "unit_price": "numeric",
    },
    "reviews": {
        "review_id": "bigint",
        "order_item_id": "bigint",
        "rating": "smallint",
        "review_date": "timestamptz",
    },
    "refunds": {
        "refund_id": "bigint",
        "order_item_id": "bigint",
        "refund_amount": "numeric",
        "refund_reason": "varchar",
        "refund_status": "varchar",
        "requested_at": "timestamptz",
        "resolved_at": "timestamptz",
    },
}

_BUSINESS_SEMANTICS = {
    "text2sql_analytics.products.status": {
        "allowed_values": ["active", "inactive", "discontinued"],
    },
    "text2sql_analytics.order_lines.order_status": {
        "allowed_values": [
            "pending",
            "paid",
            "shipped",
            "delivered",
            "cancelled",
            "refunded",
        ],
        "completed_sales_values": ["delivered", "refunded"],
    },
    "text2sql_analytics.refunds.refund_status": {
        "allowed_values": ["requested", "approved", "rejected", "completed"],
    },
    "sales_amount": {
        "expression": "order_lines.quantity * order_lines.unit_price",
    },
}


def build_sql_generation_schema_context() -> dict[str, Any]:
    """Return deterministic metadata derived only from the public allowlist."""

    if set(_COLUMN_TYPES) != set(ALLOWED_RELATIONS):
        raise RuntimeError("SQL generation schema metadata is out of sync.")

    relations: list[dict[str, Any]] = []
    for relation_name in sorted(ALLOWED_RELATIONS):
        relation = ALLOWED_RELATIONS[relation_name]
        type_map = _COLUMN_TYPES[relation_name]
        if set(type_map) != set(relation.columns):
            raise RuntimeError(
                f"Column metadata is out of sync for {relation_name}."
            )
        relations.append(
            {
                "name": f"{ANALYTICS_SCHEMA}.{relation_name}",
                "columns": [
                    {"name": column, "type": type_map[column]}
                    for column in sorted(relation.columns)
                ],
            }
        )

    joins = [
        {
            "left": f"{ANALYTICS_SCHEMA}.{left_relation}.{left_column}",
            "right": f"{ANALYTICS_SCHEMA}.{right_relation}.{right_column}",
        }
        for (
            left_relation,
            left_column,
            right_relation,
            right_column,
        ) in sorted(ALLOWED_JOINS)
    ]
    return {
        "dialect": "postgres",
        "schema": ANALYTICS_SCHEMA,
        "relations": relations,
        "allowed_joins": joins,
        "allowed_functions": sorted(ALLOWED_FUNCTIONS),
        "business_semantics": _BUSINESS_SEMANTICS,
        "query_rules": {
            "single_select_only": True,
            "explicit_columns_only": True,
            "max_joins": MAX_JOINS,
            "default_limit": DEFAULT_LIMIT,
            "max_limit": MAX_LIMIT,
            "cte_allowed": False,
            "subquery_allowed": False,
            "set_operations_allowed": False,
            "window_functions_allowed": False,
        },
    }
