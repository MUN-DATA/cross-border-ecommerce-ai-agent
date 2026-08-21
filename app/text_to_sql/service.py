"""Bounded orchestration from natural-language question to safe SQL result."""

from datetime import datetime, timezone
from hashlib import sha256
from time import perf_counter
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.text_to_sql.executor import SafeSQLExecutionResult
from app.text_to_sql.generation import SQLCandidateProvider
from app.text_to_sql.schema_context import build_sql_generation_schema_context
from app.text_to_sql.tracing import (
    TextToSQLTrace,
    TextToSQLTraceStore,
    redact_allowed_sql_for_trace,
)
from app.text_to_sql.validator import validate_sql_candidate


QuestionText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=2_000),
]


class SQLExecutionBoundary(Protocol):
    """Execute a raw candidate while enforcing V2-5B/C again."""

    def execute(self, sql_candidate: str) -> SafeSQLExecutionResult:
        """Return a bounded execution result."""


class SafeTextToSQLRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: QuestionText


class SafeTextToSQLResult(BaseModel):
    """Public orchestration result plus a sanitized audit trace."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "rejected", "abstained", "error"]
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = Field(default=0, ge=0)
    error_code: str | None = None
    trace: TextToSQLTrace
    persistence_status: Literal["persisted", "failed"]


class SafeTextToSQLService:
    """Generate, validate, execute, and store one sanitized trace."""

    def __init__(
        self,
        candidate_provider: SQLCandidateProvider,
        executor: SQLExecutionBoundary,
        trace_store: TextToSQLTraceStore,
    ) -> None:
        self._candidate_provider = candidate_provider
        self._executor = executor
        self._trace_store = trace_store

    def run(self, request: SafeTextToSQLRequest) -> SafeTextToSQLResult:
        started_at = datetime.now(timezone.utc)
        started = perf_counter()
        generation_started = perf_counter()
        provider_name, model_name = self._provider_identity()
        schema_context = build_sql_generation_schema_context()

        try:
            generation = self._candidate_provider.generate_candidate(
                question=request.question,
                schema_context=schema_context,
            )
        except Exception as exc:
            return self._finish(
                started_at=started_at,
                started=started,
                question=request.question,
                provider_name=provider_name,
                model_name=model_name,
                generation_status="failed",
                generation_duration_ms=_elapsed_ms(generation_started),
                generation_attempts=max(
                    1,
                    int(getattr(exc, "attempt_count", 1)),
                ),
                validation_decision="not_run",
                execution_status="not_run",
                status="error",
                error_code="generation_failed",
            )

        generation_duration_ms = _elapsed_ms(generation_started)
        candidate = generation.candidate
        if candidate.decision == "abstain":
            return self._finish(
                started_at=started_at,
                started=started,
                question=request.question,
                provider_name=provider_name,
                model_name=model_name,
                generation_status="completed",
                generation_duration_ms=generation_duration_ms,
                generation_attempts=generation.attempt_count,
                candidate_decision="abstain",
                validation_decision="not_run",
                execution_status="not_run",
                status="abstained",
                error_code="cannot_answer_from_allowed_schema",
            )

        assert candidate.sql is not None
        candidate_hash = sha256(candidate.sql.encode("utf-8")).hexdigest()
        validation = validate_sql_candidate(candidate.sql)
        if validation.decision != "allow" or validation.normalized_sql is None:
            return self._finish(
                started_at=started_at,
                started=started,
                question=request.question,
                provider_name=provider_name,
                model_name=model_name,
                generation_status="completed",
                generation_duration_ms=generation_duration_ms,
                generation_attempts=generation.attempt_count,
                candidate_decision="generate",
                candidate_sql_redacted="<rejected-sql-redacted>",
                candidate_sql_sha256=candidate_hash,
                candidate_sql_length=len(candidate.sql),
                validation_decision="reject",
                validation_reason=validation.reason_code,
                execution_status="rejected",
                status="rejected",
                error_code="sql_rejected",
            )

        redacted_sql = redact_allowed_sql_for_trace(validation.normalized_sql)
        try:
            execution = self._executor.execute(candidate.sql)
        except Exception:
            return self._finish(
                started_at=started_at,
                started=started,
                question=request.question,
                provider_name=provider_name,
                model_name=model_name,
                generation_status="completed",
                generation_duration_ms=generation_duration_ms,
                generation_attempts=generation.attempt_count,
                candidate_decision="generate",
                candidate_sql_redacted=redacted_sql,
                candidate_sql_sha256=candidate_hash,
                candidate_sql_length=len(candidate.sql),
                validation_decision="allow",
                execution_status="error",
                execution_error_code="execution_failed",
                status="error",
                error_code="execution_failed",
            )
        status: Literal["success", "rejected", "abstained", "error"]
        if execution.status == "success":
            status = "success"
        elif execution.status == "rejected":
            status = "rejected"
        else:
            status = "error"
        return self._finish(
            started_at=started_at,
            started=started,
            question=request.question,
            provider_name=provider_name,
            model_name=model_name,
            generation_status="completed",
            generation_duration_ms=generation_duration_ms,
            generation_attempts=generation.attempt_count,
            candidate_decision="generate",
            candidate_sql_redacted=redacted_sql,
            candidate_sql_sha256=candidate_hash,
            candidate_sql_length=len(candidate.sql),
            validation_decision="allow",
            execution_status=execution.status,
            execution_error_code=execution.error_code,
            row_count=execution.row_count,
            status=status,
            columns=execution.columns,
            rows=execution.rows,
            error_code=execution.error_code,
        )

    def _finish(
        self,
        *,
        started_at: datetime,
        started: float,
        question: str,
        provider_name: str,
        model_name: str | None,
        generation_status: Literal["completed", "failed"],
        generation_duration_ms: float,
        generation_attempts: int,
        validation_decision: Literal["allow", "reject", "not_run"],
        execution_status: Literal[
            "success", "rejected", "error", "not_run"
        ],
        status: Literal["success", "rejected", "abstained", "error"],
        candidate_decision: Literal["generate", "abstain"] | None = None,
        candidate_sql_redacted: str | None = None,
        candidate_sql_sha256: str | None = None,
        candidate_sql_length: int | None = None,
        validation_reason: str | None = None,
        execution_error_code: str | None = None,
        row_count: int = 0,
        columns: list[str] | None = None,
        rows: list[dict[str, Any]] | None = None,
        error_code: str | None = None,
    ) -> SafeTextToSQLResult:
        finished_at = datetime.now(timezone.utc)
        trace = TextToSQLTrace(
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=_elapsed_ms(started),
            question_sha256=sha256(question.encode("utf-8")).hexdigest(),
            provider_name=provider_name,
            model_name=model_name,
            generation_status=generation_status,
            generation_duration_ms=generation_duration_ms,
            generation_attempts=generation_attempts,
            candidate_decision=candidate_decision,
            candidate_sql_redacted=candidate_sql_redacted,
            candidate_sql_sha256=candidate_sql_sha256,
            candidate_sql_length=candidate_sql_length,
            validation_decision=validation_decision,
            validation_reason=validation_reason,
            execution_status=execution_status,
            execution_error_code=execution_error_code,
            row_count=row_count,
        )
        persistence_status: Literal["persisted", "failed"] = "persisted"
        try:
            self._trace_store.save(trace)
        except Exception:
            persistence_status = "failed"
        return SafeTextToSQLResult(
            status=status,
            columns=columns or [],
            rows=rows or [],
            row_count=row_count,
            error_code=error_code,
            trace=trace,
            persistence_status=persistence_status,
        )

    def _provider_identity(self) -> tuple[str, str | None]:
        configuration_method = getattr(
            self._candidate_provider,
            "configuration",
            None,
        )
        try:
            configuration = (
                configuration_method()
                if callable(configuration_method)
                else {}
            )
        except Exception:
            configuration = {}
        provider = configuration.get(
            "provider",
            type(self._candidate_provider).__name__,
        )
        model_name = configuration.get("model_name")
        return (
            str(provider),
            str(model_name) if isinstance(model_name, str) else None,
        )

def _elapsed_ms(started: float) -> float:
    return max(0.0, (perf_counter() - started) * 1000)
