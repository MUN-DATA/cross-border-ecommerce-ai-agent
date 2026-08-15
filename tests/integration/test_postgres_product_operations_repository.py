"""Real PostgreSQL integration test for the V2 operations Repository."""

import os
from datetime import date
from decimal import Decimal

import pytest

if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_POSTGRES_INTEGRATION=1 to run real PostgreSQL tests.",
        allow_module_level=True,
    )


from app.database import engine  # noqa: E402
from app.repositories.product_operations import (  # noqa: E402
    fetch_product_operations,
)
from app.tools.product_operations import ProductOperationsTool  # noqa: E402
from app.tools.registry import ToolRegistry  # noqa: E402
from app.main import tool_registry as application_tool_registry  # noqa: E402


def test_fetch_product_operations_matches_v2_truth_in_postgres() -> None:
    result = fetch_product_operations(
        engine,
        sku="SKU-001",
        as_of_date=date(2026, 8, 14),
    )

    assert result is not None
    assert result["previous_period"]["eligible_order_line_count"] == 10
    assert result["previous_period"]["refund_request_line_count"] == 1
    assert result["previous_period"]["refund_request_line_rate_percent"] == Decimal(
        "10.00"
    )
    assert result["current_period"]["eligible_order_line_count"] == 10
    assert result["current_period"]["refund_request_line_count"] == 4
    assert result["current_period"]["refund_request_line_rate_percent"] == Decimal(
        "40.00"
    )
    assert result["trend"] == {
        "direction": "increased",
        "rate_change_percentage_points": Decimal("30.00"),
    }
    assert [row["share_percent"] for row in result["refund_reason_breakdown"]] == [
        Decimal("75.00"),
        Decimal("25.00"),
    ]
    assert [row["review_id"] for row in result["negative_review_evidence"]] == [
        10,
        8,
        9,
    ]


def test_registry_invokes_product_operations_tool_against_postgres() -> None:
    registry = ToolRegistry()
    registry.register(ProductOperationsTool(engine))

    result = registry.invoke(
        "analyze_product_operations",
        {
            "sku": "SKU-001",
            "window_days": 30,
            "as_of_date": "2026-08-14",
        },
    )

    assert result.status == "success"
    assert result.evidence_quality == "sufficient"
    assert result.data is not None
    assert result.data.current_period.refund_request_line_rate_percent == Decimal(
        "40.00"
    )
    assert result.data.trend is not None
    assert result.data.trend.rate_change_percentage_points == Decimal("30.00")


def test_application_registry_exposes_product_operations_against_postgres() -> None:
    assert "analyze_product_operations" in {
        definition.name
        for definition in application_tool_registry.list_definitions()
    }

    result = application_tool_registry.invoke(
        "analyze_product_operations",
        {
            "sku": "SKU-001",
            "window_days": 30,
            "as_of_date": "2026-08-14",
        },
    )

    assert result.status == "success"
    assert result.evidence[0].evidence_id == (
        "data:product-operations:SKU-001:2026-08-14:trend"
    )
