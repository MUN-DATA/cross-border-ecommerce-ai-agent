from datetime import date, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError, SQLAlchemyError

import app.tools.product_operations as tool_module
from app.tools.product_operations import (
    ProductOperationsTool,
    ProductOperationsToolInput,
)
from app.tools.registry import ToolRegistry


def build_repository_row(
    *,
    current_count: int = 10,
    previous_count: int = 10,
    include_evidence: bool = True,
) -> dict:
    return {
        "product_id": 1,
        "sku": "SKU-001",
        "product_name": "无线蓝牙耳机",
        "timezone": "Asia/Shanghai",
        "as_of_date": date(2026, 8, 14),
        "window_days": 30,
        "current_period": {
            "start_date": date(2026, 7, 16),
            "end_date": date(2026, 8, 14),
            "eligible_order_line_count": current_count,
            "refund_request_line_count": 4 if current_count else 0,
            "refund_request_line_rate_percent": (
                Decimal("40.00") if current_count else None
            ),
        },
        "previous_period": {
            "start_date": date(2026, 6, 16),
            "end_date": date(2026, 7, 15),
            "eligible_order_line_count": previous_count,
            "refund_request_line_count": 1 if previous_count else 0,
            "refund_request_line_rate_percent": (
                Decimal("10.00") if previous_count else None
            ),
        },
        "trend": {
            "direction": "increased",
            "rate_change_percentage_points": Decimal("30.00"),
        },
        "refund_reason_breakdown": (
            [
                {
                    "reason": "audio_dropout",
                    "refund_record_count": 3,
                    "share_percent": Decimal("75.00"),
                }
            ]
            if include_evidence
            else []
        ),
        "negative_review_evidence": (
            [
                {
                    "review_id": 10,
                    "rating": 1,
                    "review_text": "续航明显不足。",
                    "review_date": datetime.fromisoformat(
                        "2026-08-05T12:00:00+08:00"
                    ),
                }
            ]
            if include_evidence
            else []
        ),
    }


def test_product_operations_tool_succeeds_through_registry(monkeypatch) -> None:
    captured: dict = {}

    def fetch_stub(_engine, **parameters):
        captured.update(parameters)
        return build_repository_row()

    monkeypatch.setattr(tool_module, "fetch_product_operations", fetch_stub)
    registry = ToolRegistry()
    registry.register(ProductOperationsTool(Mock(spec=Engine)))

    result = registry.invoke(
        "analyze_product_operations",
        {
            "sku": "  SKU-001  ",
            "window_days": 30,
            "as_of_date": "2026-08-14",
        },
    )

    assert result.status == "success"
    assert result.evidence_quality == "sufficient"
    assert result.data is not None
    assert result.data.trend is not None
    assert result.data.trend.rate_change_percentage_points == Decimal("30.00")
    assert [item.evidence_id for item in result.evidence] == [
        "data:product-operations:SKU-001:2026-08-14:trend",
        (
            "data:product-operations:SKU-001:2026-08-14:"
            "refund-reason:audio_dropout"
        ),
        "data:review:10",
    ]
    assert result.evidence[0].evidence_type == "metric"
    assert captured == {
        "sku": "SKU-001",
        "window_days": 30,
        "as_of_date": date(2026, 8, 14),
    }
    definitions = registry.list_definitions()
    assert definitions[0].name == "analyze_product_operations"
    assert "refund-anomaly" in definitions[0].description


def test_product_operations_tool_marks_missing_cause_evidence_partial(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        tool_module,
        "fetch_product_operations",
        lambda _engine, **_parameters: build_repository_row(
            include_evidence=False
        ),
    )
    tool = ProductOperationsTool(Mock(spec=Engine))

    result = tool.run(
        ProductOperationsToolInput(
            sku="SKU-001",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "success"
    assert result.evidence_quality == "partial"
    assert [item.evidence_id for item in result.evidence] == [
        "data:product-operations:SKU-001:2026-08-14:trend"
    ]
    assert result.retryable is False


def test_product_operations_tool_returns_not_found(monkeypatch) -> None:
    monkeypatch.setattr(
        tool_module,
        "fetch_product_operations",
        lambda _engine, **_parameters: None,
    )
    tool = ProductOperationsTool(Mock(spec=Engine))

    result = tool.run(
        ProductOperationsToolInput(
            sku="SKU-999",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "not_found"
    assert result.data is None
    assert result.error_code == "product_not_found"
    assert result.retryable is False


@pytest.mark.parametrize(
    ("current_count", "previous_count"),
    [(10, 2), (2, 10)],
)
def test_product_operations_tool_suppresses_conclusions_when_history_is_short(
    monkeypatch,
    current_count: int,
    previous_count: int,
) -> None:
    monkeypatch.setattr(
        tool_module,
        "fetch_product_operations",
        lambda _engine, **_parameters: build_repository_row(
            current_count=current_count,
            previous_count=previous_count,
        ),
    )
    tool = ProductOperationsTool(Mock(spec=Engine))

    result = tool.run(
        ProductOperationsToolInput(
            sku="SKU-001",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "insufficient_data"
    assert result.error_code == "insufficient_history"
    assert result.data is not None
    assert min(
        result.data.previous_period.eligible_order_line_count,
        result.data.current_period.eligible_order_line_count,
    ) == 2
    assert result.data.trend is None
    assert result.data.refund_reason_breakdown == []
    assert result.data.negative_review_evidence == []
    assert result.evidence == []
    assert result.retryable is False


def test_product_operations_tool_retries_transient_database_error(
    monkeypatch,
) -> None:
    def raise_transient_error(_engine, **_parameters):
        raise OperationalError("SELECT", {}, Exception("connection lost"))

    monkeypatch.setattr(
        tool_module,
        "fetch_product_operations",
        raise_transient_error,
    )
    tool = ProductOperationsTool(Mock(spec=Engine))

    result = tool.run(
        ProductOperationsToolInput(
            sku="SKU-001",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "database_unavailable"
    assert result.retryable is True


def test_product_operations_tool_does_not_retry_permanent_database_error(
    monkeypatch,
) -> None:
    def raise_permanent_error(_engine, **_parameters):
        raise SQLAlchemyError("invalid controlled query")

    monkeypatch.setattr(
        tool_module,
        "fetch_product_operations",
        raise_permanent_error,
    )
    tool = ProductOperationsTool(Mock(spec=Engine))

    result = tool.run(
        ProductOperationsToolInput(
            sku="SKU-001",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "internal_error"
    assert result.retryable is False


@pytest.mark.parametrize(
    "arguments",
    [
        {"sku": "", "as_of_date": "2026-08-14"},
        {"sku": "SKU-001", "window_days": 7, "as_of_date": "2026-08-14"},
        {
            "sku": "SKU-001",
            "as_of_date": "2026-08-14",
            "sql": "SELECT * FROM refunds",
        },
    ],
)
def test_product_operations_tool_rejects_unsafe_or_unsupported_input(
    arguments,
) -> None:
    tool = ProductOperationsTool(Mock(spec=Engine))

    with pytest.raises(ValidationError):
        tool.invoke(arguments)
