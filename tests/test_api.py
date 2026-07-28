import os
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError


os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test_user@localhost:5432/test_agent_bi",
)

import app.main as main_module  # noqa: E402
from app.tools.product_risk import (  # noqa: E402
    ProductRiskMetrics,
    ProductRiskToolResult,
)


client = TestClient(main_module.app)


def test_health_check_returns_healthy_status() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_database_health_check_returns_connected(monkeypatch) -> None:
    monkeypatch.setattr(
        main_module,
        "check_database_connection",
        lambda: True,
    )

    response = client.get("/health/database")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "database": "connected",
    }


def test_database_health_check_returns_503_on_database_error(monkeypatch) -> None:
    def raise_database_error() -> bool:
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(
        main_module,
        "check_database_connection",
        raise_database_error,
    )

    response = client.get("/health/database")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is unavailable."}


def test_list_tools_returns_registered_tool_definition() -> None:
    response = client.get("/tools")

    assert response.status_code == 200
    definitions = response.json()
    assert len(definitions) == 1
    assert definitions[0]["name"] == "get_product_risk"
    assert definitions[0]["input_schema"]["properties"]["product_id"][
        "exclusiveMinimum"
    ] == 0


def test_list_products_returns_structured_products(monkeypatch) -> None:
    product_rows = [
        {
            "product_id": 1,
            "sku": "SKU-001",
            "product_name": "无线蓝牙耳机",
            "category": "数码配件",
            "unit_price": Decimal("299.00"),
            "status": "active",
        }
    ]
    monkeypatch.setattr(
        main_module,
        "fetch_active_products",
        lambda _engine: product_rows,
    )

    response = client.get("/products")

    assert response.status_code == 200
    assert response.json() == [
        {
            "product_id": 1,
            "sku": "SKU-001",
            "product_name": "无线蓝牙耳机",
            "category": "数码配件",
            "unit_price": "299.00",
            "status": "active",
        }
    ]


def test_list_products_returns_503_on_database_error(monkeypatch) -> None:
    def raise_database_error(_engine):
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(
        main_module,
        "fetch_active_products",
        raise_database_error,
    )

    response = client.get("/products")

    assert response.status_code == 503
    assert response.json() == {"detail": "Unable to retrieve products."}


def test_get_product_risk_returns_structured_metrics(monkeypatch) -> None:
    product_risk = ProductRiskToolResult(
        status="success",
        data=ProductRiskMetrics(
            product_id=2,
            sku="SKU-002",
            product_name="便携榨汁杯",
            units_sold=2,
            sales_amount=Decimal("318.00"),
            review_count=2,
            average_rating=Decimal("1.50"),
            low_rating_count=2,
            refunded_item_count=2,
            refund_amount=Decimal("318.00"),
            refund_rate_percent=Decimal("100.00"),
        ),
    )
    monkeypatch.setattr(
        main_module.product_risk_tool,
        "run",
        lambda _tool_input: product_risk,
    )

    response = client.get("/products/2/risk")

    assert response.status_code == 200
    assert response.json() == {
        "product_id": 2,
        "sku": "SKU-002",
        "product_name": "便携榨汁杯",
        "units_sold": 2,
        "sales_amount": "318.00",
        "review_count": 2,
        "average_rating": "1.50",
        "low_rating_count": 2,
        "refunded_item_count": 2,
        "refund_amount": "318.00",
        "refund_rate_percent": "100.00",
    }


def test_get_product_risk_returns_404_when_product_is_missing(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        main_module.product_risk_tool,
        "run",
        lambda _tool_input: ProductRiskToolResult(
            status="not_found",
            error_code="product_not_found",
            message="Product not found.",
        ),
    )

    response = client.get("/products/999/risk")

    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found."}


def test_get_product_risk_returns_503_on_database_error(monkeypatch) -> None:
    monkeypatch.setattr(
        main_module.product_risk_tool,
        "run",
        lambda _tool_input: ProductRiskToolResult(
            status="error",
            error_code="database_unavailable",
            message="Unable to retrieve product risk metrics.",
            retryable=True,
        ),
    )

    response = client.get("/products/2/risk")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Unable to retrieve product risk metrics.",
    }


def test_get_product_risk_rejects_non_integer_product_id() -> None:
    response = client.get("/products/not-a-number/risk")

    assert response.status_code == 422


def test_get_product_risk_rejects_non_positive_product_id() -> None:
    response = client.get("/products/0/risk")

    assert response.status_code == 422
