"""Sanitized lifecycle trace contracts for Safe Text-to-SQL."""

from datetime import datetime
from threading import Lock
from typing import Literal, Protocol
from uuid import UUID, uuid4

import sqlglot
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlglot import exp

from app.text_to_sql.validator import SQLValidationReason


class TextToSQLTrace(BaseModel):
    """One terminal trace without raw questions, errors, or SQL literals."""

    model_config = ConfigDict(extra="forbid")

    trace_id: UUID = Field(default_factory=uuid4)
    started_at: datetime
    finished_at: datetime
    duration_ms: float = Field(ge=0)
    question_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provider_name: str = Field(min_length=1, max_length=150)
    model_name: str | None = Field(default=None, max_length=150)
    generation_status: Literal["completed", "failed"]
    generation_duration_ms: float = Field(ge=0)
    generation_attempts: int = Field(ge=0)
    candidate_decision: Literal["generate", "abstain"] | None = None
    candidate_sql_redacted: str | None = Field(default=None, max_length=10_000)
    candidate_sql_sha256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    candidate_sql_length: int | None = Field(default=None, ge=0)
    validation_decision: Literal["allow", "reject", "not_run"]
    validation_reason: SQLValidationReason | None = None
    execution_status: Literal[
        "success",
        "rejected",
        "error",
        "not_run",
    ]
    execution_error_code: str | None = None
    row_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_sanitized_lifecycle(self) -> "TextToSQLTrace":
        if self.candidate_decision == "generate":
            if (
                self.candidate_sql_redacted is None
                or self.candidate_sql_sha256 is None
                or self.candidate_sql_length is None
            ):
                raise ValueError(
                    "Generated candidates require sanitized SQL metadata."
                )
        elif any(
            value is not None
            for value in (
                self.candidate_sql_redacted,
                self.candidate_sql_sha256,
                self.candidate_sql_length,
            )
        ):
            raise ValueError(
                "Non-generated traces must not contain SQL metadata."
            )

        if self.validation_decision == "reject":
            if self.candidate_sql_redacted != "<rejected-sql-redacted>":
                raise ValueError("Rejected SQL must use the fixed placeholder.")
            if self.validation_reason is None:
                raise ValueError("Rejected SQL requires a validation reason.")
        elif self.validation_reason is not None:
            raise ValueError(
                "Validation reasons are only valid for rejected SQL."
            )

        if self.validation_decision == "allow":
            if not _contains_only_redacted_literals(
                self.candidate_sql_redacted or ""
            ):
                raise ValueError("Allowed SQL trace contains an unredacted literal.")
        if self.execution_status == "success":
            if self.validation_decision != "allow":
                raise ValueError("Successful execution requires allowed SQL.")
        elif self.row_count != 0:
            raise ValueError("Non-success traces must not report result rows.")
        return self


class TextToSQLTracePersistenceError(RuntimeError):
    """Normalized durable-store error."""


class TextToSQLTraceStore(Protocol):
    """Persistence boundary kept separate from the read-only SQL Engine."""

    def save(self, trace: TextToSQLTrace) -> None:
        """Persist one terminal sanitized trace."""


class InMemoryTextToSQLTraceStore:
    """Thread-safe deterministic store for unit tests and local composition."""

    def __init__(self) -> None:
        self._traces: list[TextToSQLTrace] = []
        self._lock = Lock()

    def save(self, trace: TextToSQLTrace) -> None:
        with self._lock:
            self._traces.append(trace.model_copy(deep=True))

    def snapshot(self) -> list[TextToSQLTrace]:
        with self._lock:
            return [trace.model_copy(deep=True) for trace in self._traces]


def redact_allowed_sql_for_trace(normalized_sql: str) -> str:
    """Remove every SQL literal before a validated query enters a trace."""

    statement = sqlglot.parse_one(normalized_sql, read="postgres")
    redacted = statement.transform(
        lambda node: (
            exp.Literal.string("[REDACTED]")
            if isinstance(node, exp.Literal)
            else node
        )
    )
    return redacted.sql(dialect="postgres")


def _contains_only_redacted_literals(sql: str) -> bool:
    try:
        statement = sqlglot.parse_one(sql, read="postgres")
    except Exception:
        return False
    return all(
        literal.is_string and literal.this == "[REDACTED]"
        for literal in statement.find_all(exp.Literal)
    )
