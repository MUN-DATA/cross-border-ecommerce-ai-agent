import os
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError


os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test_user@localhost:5432/test_agent_bi",
)

import app.main as main_module  # noqa: E402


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
