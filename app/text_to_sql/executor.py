"""Database-enforced execution boundary for validated SQL candidates."""

import json
from threading import BoundedSemaphore
from time import perf_counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, OperationalError, SQLAlchemyError

from app.text_to_sql.allowed_schema import MAX_LIMIT
from app.text_to_sql.validator import (
    SQLValidationReason,
    validate_sql_candidate,
)


DEFAULT_STATEMENT_TIMEOUT_MS = 1_000
DEFAULT_MAX_RESULT_BYTES = 64 * 1024
DEFAULT_MAX_CONCURRENCY = 4
DEFAULT_ACQUIRE_TIMEOUT_SECONDS = 0.1

ExecutionErrorCode = Literal[
    "sql_rejected",
    "concurrency_limit",
    "database_timeout",
    "database_permission_denied",
    "database_unavailable",
    "result_limit_exceeded",
    "result_too_large",
    "internal_error",
]


class SafeSQLExecutionResult(BaseModel):
    """Bounded result that never exposes raw driver error details."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "rejected", "error"]
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = Field(default=0, ge=0)
    duration_ms: float = Field(ge=0)
    error_code: ExecutionErrorCode | None = None
    validation_reason: SQLValidationReason | None = None
    retryable: bool = False


class SafeSQLExecutor:
    """Validate, then execute with transaction and resource boundaries."""

    def __init__(
        self,
        database_engine: Engine,
        *,
        statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
        max_rows: int = MAX_LIMIT,
        max_result_bytes: int = DEFAULT_MAX_RESULT_BYTES,
        max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
        acquire_timeout_seconds: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
        execution_gate: BoundedSemaphore | None = None,
    ) -> None:
        if statement_timeout_ms <= 0:
            raise ValueError("statement_timeout_ms must be greater than zero")
        if not 0 < max_rows <= MAX_LIMIT:
            raise ValueError(f"max_rows must be between 1 and {MAX_LIMIT}")
        if max_result_bytes <= 0:
            raise ValueError("max_result_bytes must be greater than zero")
        if max_concurrency <= 0:
            raise ValueError("max_concurrency must be greater than zero")
        if acquire_timeout_seconds < 0:
            raise ValueError("acquire_timeout_seconds must not be negative")

        self._database_engine = database_engine
        self._statement_timeout_ms = statement_timeout_ms
        self._max_rows = max_rows
        self._max_result_bytes = max_result_bytes
        self._max_concurrency = max_concurrency
        self._acquire_timeout_seconds = acquire_timeout_seconds
        self._execution_gate = execution_gate or BoundedSemaphore(max_concurrency)

    def configuration(self) -> dict[str, int | float]:
        """Return non-secret limits suitable for future evaluation reports."""

        return {
            "statement_timeout_ms": self._statement_timeout_ms,
            "max_rows": self._max_rows,
            "max_result_bytes": self._max_result_bytes,
            "max_concurrency": self._max_concurrency,
            "acquire_timeout_seconds": self._acquire_timeout_seconds,
        }

    def execute(self, sql_candidate: str) -> SafeSQLExecutionResult:
        """Validate and execute one candidate; rejected SQL never reaches DB."""

        started = perf_counter()
        validation = validate_sql_candidate(sql_candidate)
        if validation.decision != "allow" or validation.normalized_sql is None:
            return SafeSQLExecutionResult(
                status="rejected",
                duration_ms=_elapsed_ms(started),
                error_code="sql_rejected",
                validation_reason=validation.reason_code,
            )

        acquired = self._execution_gate.acquire(
            timeout=self._acquire_timeout_seconds
        )
        if not acquired:
            return SafeSQLExecutionResult(
                status="error",
                duration_ms=_elapsed_ms(started),
                error_code="concurrency_limit",
                retryable=True,
            )

        try:
            return self._execute_normalized(validation.normalized_sql, started)
        finally:
            self._execution_gate.release()

    def _execute_normalized(
        self,
        normalized_sql: str,
        started: float,
    ) -> SafeSQLExecutionResult:
        try:
            with self._database_engine.connect() as connection:
                with connection.begin():
                    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                    connection.exec_driver_sql(
                        "SET LOCAL statement_timeout = "
                        f"'{self._statement_timeout_ms}ms'"
                    )
                    cursor = connection.execute(text(normalized_sql))
                    columns = [str(column) for column in cursor.keys()]
                    rows = [
                        {str(key): value for key, value in row.items()}
                        for row in cursor.mappings().fetchmany(self._max_rows + 1)
                    ]

            if len(rows) > self._max_rows:
                return self._error_result(
                    started,
                    "result_limit_exceeded",
                )
            if _serialized_size(rows) > self._max_result_bytes:
                return self._error_result(started, "result_too_large")
            return SafeSQLExecutionResult(
                status="success",
                columns=columns,
                rows=rows,
                row_count=len(rows),
                duration_ms=_elapsed_ms(started),
            )
        except DBAPIError as exc:
            return self._error_result(
                started,
                _database_error_code(exc),
                retryable=isinstance(exc, OperationalError),
            )
        except SQLAlchemyError:
            return self._error_result(started, "internal_error")

    @staticmethod
    def _error_result(
        started: float,
        error_code: ExecutionErrorCode,
        *,
        retryable: bool = False,
    ) -> SafeSQLExecutionResult:
        return SafeSQLExecutionResult(
            status="error",
            duration_ms=_elapsed_ms(started),
            error_code=error_code,
            retryable=retryable,
        )


def _database_error_code(error: DBAPIError) -> ExecutionErrorCode:
    sqlstate = getattr(error.orig, "sqlstate", None)
    if sqlstate == "57014":
        return "database_timeout"
    if sqlstate in {"25006", "42501"}:
        return "database_permission_denied"
    if isinstance(error, OperationalError):
        return "database_unavailable"
    return "internal_error"


def _serialized_size(rows: list[dict[str, Any]]) -> int:
    return len(
        json.dumps(
            rows,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    )


def _elapsed_ms(started: float) -> float:
    return max(0.0, (perf_counter() - started) * 1000)
