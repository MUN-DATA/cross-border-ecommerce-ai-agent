import os
from decimal import Decimal
from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError


os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test_user@localhost:5432/test_agent_bi",
)

import app.tools.product_risk as tool_module  # noqa: E402
from app.tools.product_risk import (  # noqa: E402
    ProductRiskTool,
    ProductRiskToolInput,
)


def test_product_risk_tool_returns_success(monkeypatch) -> None:
    row = {
        "product_id": 2,
        "sku": "SKU-002",
        "product_name": "便携榨汁杯",
        "units_sold": 2,
        "sales_amount": Decimal("318.00"),
        "review_count": 2,
        "average_rating": Decimal("1.50"),
        "low_rating_count": 2,
        "refunded_item_count": 2,
        "refund_amount": Decimal("318.00"),
        "refund_rate_percent": Decimal("100.00"),
    }
    monkeypatch.setattr(
        tool_module,
        "fetch_product_risk",
        lambda _engine, _product_id: row,
    )
    tool = ProductRiskTool(Mock(spec=Engine))

    result = tool.run(ProductRiskToolInput(product_id=2))

    assert result.status == "success"
    assert result.data is not None
    assert result.data.product_id == 2
    assert result.error_code is None
    assert result.retryable is False


def test_product_risk_tool_returns_not_found(monkeypatch) -> None:
    monkeypatch.setattr(
        tool_module,
        "fetch_product_risk",
        lambda _engine, _product_id: None,
    )
    tool = ProductRiskTool(Mock(spec=Engine))

    result = tool.run(ProductRiskToolInput(product_id=999))

    assert result.status == "not_found"
    assert result.data is None
    assert result.error_code == "product_not_found"
    assert result.retryable is False


def test_product_risk_tool_normalizes_database_error(monkeypatch) -> None:
    def raise_database_error(_engine, _product_id):
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(
        tool_module,
        "fetch_product_risk",
        raise_database_error,
    )
    tool = ProductRiskTool(Mock(spec=Engine))

    result = tool.run(ProductRiskToolInput(product_id=2))

    assert result.status == "error"
    assert result.data is None
    assert result.error_code == "database_unavailable"
    assert result.retryable is True


def test_product_risk_tool_rejects_invalid_input() -> None:
    with pytest.raises(ValidationError):
        ProductRiskToolInput(product_id=0)


def test_product_risk_tool_rejects_unexpected_arguments() -> None:
    tool = ProductRiskTool(Mock(spec=Engine))

    with pytest.raises(ValidationError):
        tool.invoke(
            {
                "product_id": 2,
                "sql": "SELECT * FROM products",
            }
        )
