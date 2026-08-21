from contextlib import AbstractContextManager
from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.elements import TextClause

from app.repositories.text_to_sql_traces import TextToSQLTraceRepository
from app.text_to_sql.tracing import (
    TextToSQLTrace,
    TextToSQLTracePersistenceError,
)


class RecordingConnection:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def execute(
        self,
        statement: TextClause,
        parameters: dict[str, Any],
    ) -> None:
        if self.fail:
            raise SQLAlchemyError("raw database detail")
        self.calls.append((statement.text, parameters))


class RecordingTransaction(AbstractContextManager[RecordingConnection]):
    def __init__(self, connection: RecordingConnection) -> None:
        self.connection = connection

    def __enter__(self) -> RecordingConnection:
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None


class RecordingEngine:
    def __init__(self, fail: bool = False) -> None:
        self.connection = RecordingConnection(fail)

    def begin(self) -> RecordingTransaction:
        return RecordingTransaction(self.connection)


def build_trace() -> TextToSQLTrace:
    now = datetime.now(timezone.utc)
    return TextToSQLTrace(
        started_at=now,
        finished_at=now,
        duration_ms=5.0,
        question_sha256="a" * 64,
        provider_name="mock-provider",
        model_name="mock-model",
        generation_status="completed",
        generation_duration_ms=2.0,
        generation_attempts=1,
        candidate_decision="generate",
        candidate_sql_redacted=(
            "SELECT sku FROM text2sql_analytics.products LIMIT '[REDACTED]'"
        ),
        candidate_sql_sha256="b" * 64,
        candidate_sql_length=62,
        validation_decision="allow",
        execution_status="success",
        row_count=1,
    )


def test_trace_repository_persists_only_sanitized_contract_fields() -> None:
    engine = RecordingEngine()
    repository = TextToSQLTraceRepository(engine)  # type: ignore[arg-type]
    trace = build_trace()

    repository.save(trace)

    sql, parameters = engine.connection.calls[0]
    assert "INSERT INTO text_to_sql_traces" in sql
    assert parameters["trace_id"] == trace.trace_id
    assert parameters["question_sha256"] == "a" * 64
    assert "question" not in parameters
    assert "candidate_sql" not in parameters
    assert parameters["candidate_sql_redacted"] == trace.candidate_sql_redacted


def test_trace_repository_normalizes_database_failure() -> None:
    repository = TextToSQLTraceRepository(  # type: ignore[arg-type]
        RecordingEngine(fail=True)
    )

    with pytest.raises(
        TextToSQLTracePersistenceError,
        match="Unable to persist",
    ) as exc_info:
        repository.save(build_trace())

    assert "raw database detail" not in str(exc_info.value)


def test_trace_contract_rejects_unredacted_sql_literal() -> None:
    payload = build_trace().model_dump(mode="python")
    payload["candidate_sql_redacted"] = (
        "SELECT sku FROM text2sql_analytics.products "
        "WHERE sku = 'SKU-001' LIMIT '[REDACTED]'"
    )

    with pytest.raises(ValidationError, match="unredacted literal"):
        TextToSQLTrace.model_validate(payload)
