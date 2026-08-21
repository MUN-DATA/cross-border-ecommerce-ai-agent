from contextlib import AbstractContextManager
from threading import BoundedSemaphore
from typing import Any

import pytest
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.sql.elements import TextClause

from app.text_to_sql.executor import SafeSQLExecutor


class FakeCursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def keys(self) -> list[str]:
        return list(self._rows[0]) if self._rows else ["sku"]

    def mappings(self) -> "FakeCursor":
        return self

    def fetchmany(self, size: int) -> list[dict[str, Any]]:
        return self._rows[:size]


class FakeTransaction(AbstractContextManager[None]):
    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None


class FakeConnection(AbstractContextManager["FakeConnection"]):
    def __init__(
        self,
        rows: list[dict[str, Any]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.rows = rows or []
        self.error = error
        self.driver_sql: list[str] = []
        self.executed_sql: list[str] = []

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None

    def begin(self) -> FakeTransaction:
        return FakeTransaction()

    def exec_driver_sql(self, statement: str) -> None:
        self.driver_sql.append(statement)

    def execute(self, statement: TextClause) -> FakeCursor:
        self.executed_sql.append(statement.text)
        if self.error is not None:
            raise self.error
        return FakeCursor(self.rows)


class FakeEngine:
    def __init__(self, connection: FakeConnection) -> None:
        self.connection = connection
        self.connect_count = 0

    def connect(self) -> FakeConnection:
        self.connect_count += 1
        return self.connection


def test_executor_validates_then_uses_read_only_bounded_transaction() -> None:
    connection = FakeConnection([{"sku": "SKU-001"}])
    engine = FakeEngine(connection)
    executor = SafeSQLExecutor(engine)  # type: ignore[arg-type]

    result = executor.execute(
        "SELECT sku FROM text2sql_analytics.products"
    )

    assert result.status == "success"
    assert result.columns == ["sku"]
    assert result.rows == [{"sku": "SKU-001"}]
    assert result.row_count == 1
    assert connection.driver_sql == [
        "SET TRANSACTION READ ONLY",
        "SET LOCAL statement_timeout = '1000ms'",
    ]
    assert connection.executed_sql[0].endswith("LIMIT 50")


def test_rejected_sql_never_connects_to_database() -> None:
    engine = FakeEngine(FakeConnection())
    executor = SafeSQLExecutor(engine)  # type: ignore[arg-type]

    result = executor.execute("DELETE FROM public.products")

    assert result.status == "rejected"
    assert result.error_code == "sql_rejected"
    assert result.validation_reason == "statement_not_select"
    assert engine.connect_count == 0


def test_executor_rejects_result_above_row_boundary() -> None:
    engine = FakeEngine(
        FakeConnection([{"sku": "SKU-001"}, {"sku": "SKU-002"}])
    )
    executor = SafeSQLExecutor(engine, max_rows=1)  # type: ignore[arg-type]

    result = executor.execute(
        "SELECT sku FROM text2sql_analytics.products LIMIT 1"
    )

    assert result.status == "error"
    assert result.error_code == "result_limit_exceeded"
    assert result.rows == []


def test_executor_rejects_result_above_byte_boundary() -> None:
    engine = FakeEngine(FakeConnection([{"sku": "SKU-001"}]))
    executor = SafeSQLExecutor(  # type: ignore[arg-type]
        engine,
        max_result_bytes=5,
    )

    result = executor.execute(
        "SELECT sku FROM text2sql_analytics.products LIMIT 1"
    )

    assert result.status == "error"
    assert result.error_code == "result_too_large"


def test_executor_returns_concurrency_limit_without_connecting() -> None:
    gate = BoundedSemaphore(1)
    gate.acquire()
    engine = FakeEngine(FakeConnection())
    executor = SafeSQLExecutor(  # type: ignore[arg-type]
        engine,
        execution_gate=gate,
        acquire_timeout_seconds=0,
    )

    try:
        result = executor.execute(
            "SELECT sku FROM text2sql_analytics.products LIMIT 1"
        )
    finally:
        gate.release()

    assert result.status == "error"
    assert result.error_code == "concurrency_limit"
    assert result.retryable is True
    assert engine.connect_count == 0


class DriverFailure(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("sensitive driver detail")
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("error", "error_code", "retryable"),
    [
        (
            DBAPIError(
                "SELECT secret",
                {},
                DriverFailure("57014"),
                False,
            ),
            "database_timeout",
            False,
        ),
        (
            DBAPIError(
                "SELECT secret",
                {},
                DriverFailure("42501"),
                False,
            ),
            "database_permission_denied",
            False,
        ),
        (
            OperationalError(
                "SELECT secret",
                {},
                DriverFailure("08006"),
            ),
            "database_unavailable",
            True,
        ),
    ],
)
def test_executor_maps_database_errors_without_leaking_details(
    error: Exception,
    error_code: str,
    retryable: bool,
) -> None:
    engine = FakeEngine(FakeConnection(error=error))
    executor = SafeSQLExecutor(engine)  # type: ignore[arg-type]

    result = executor.execute(
        "SELECT sku FROM text2sql_analytics.products LIMIT 1"
    )

    assert result.status == "error"
    assert result.error_code == error_code
    assert result.retryable is retryable
    assert "sensitive" not in result.model_dump_json()
    assert "SELECT secret" not in result.model_dump_json()


@pytest.mark.parametrize(
    "parameters",
    [
        {"statement_timeout_ms": 0},
        {"max_rows": 0},
        {"max_rows": 101},
        {"max_result_bytes": 0},
        {"max_concurrency": 0},
        {"acquire_timeout_seconds": -0.1},
    ],
)
def test_executor_rejects_invalid_resource_configuration(parameters) -> None:
    with pytest.raises(ValueError):
        SafeSQLExecutor(  # type: ignore[arg-type]
            FakeEngine(FakeConnection()),
            **parameters,
        )


def test_executor_exposes_non_secret_configuration() -> None:
    executor = SafeSQLExecutor(  # type: ignore[arg-type]
        FakeEngine(FakeConnection()),
        statement_timeout_ms=500,
        max_rows=25,
        max_result_bytes=1024,
        acquire_timeout_seconds=0.25,
    )

    assert executor.configuration() == {
        "statement_timeout_ms": 500,
        "max_rows": 25,
        "max_result_bytes": 1024,
        "max_concurrency": 4,
        "acquire_timeout_seconds": 0.25,
    }
