"""Durable persistence for sanitized Safe Text-to-SQL traces."""

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.text_to_sql.tracing import (
    TextToSQLTrace,
    TextToSQLTracePersistenceError,
)


INSERT_TEXT_TO_SQL_TRACE = text(
    """
    INSERT INTO text_to_sql_traces (
        trace_id,
        started_at,
        finished_at,
        duration_ms,
        question_sha256,
        provider_name,
        model_name,
        generation_status,
        generation_duration_ms,
        generation_attempts,
        candidate_decision,
        candidate_sql_redacted,
        candidate_sql_sha256,
        candidate_sql_length,
        validation_decision,
        validation_reason,
        execution_status,
        execution_error_code,
        row_count
    ) VALUES (
        :trace_id,
        :started_at,
        :finished_at,
        :duration_ms,
        :question_sha256,
        :provider_name,
        :model_name,
        :generation_status,
        :generation_duration_ms,
        :generation_attempts,
        :candidate_decision,
        :candidate_sql_redacted,
        :candidate_sql_sha256,
        :candidate_sql_length,
        :validation_decision,
        :validation_reason,
        :execution_status,
        :execution_error_code,
        :row_count
    )
    """
)


class TextToSQLTraceRepository:
    """Persist one terminal trace using the application write identity."""

    def __init__(self, database_engine: Engine) -> None:
        self._database_engine = database_engine

    def save(self, trace: TextToSQLTrace) -> None:
        try:
            with self._database_engine.begin() as connection:
                connection.execute(
                    INSERT_TEXT_TO_SQL_TRACE,
                    trace.model_dump(mode="python"),
                )
        except SQLAlchemyError as exc:
            raise TextToSQLTracePersistenceError(
                "Unable to persist the Text-to-SQL trace."
            ) from exc
