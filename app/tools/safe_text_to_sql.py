"""Application Tool adapter for the bounded Safe Text-to-SQL service."""

from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.text_to_sql.service import (
    SafeTextToSQLRequest,
    SafeTextToSQLResult,
)
from app.text_to_sql.tracing import TextToSQLTrace
from app.tools.base import BaseTool


class SafeTextToSQLRunner(Protocol):
    """Service boundary required by the application Tool."""

    def run(self, request: SafeTextToSQLRequest) -> SafeTextToSQLResult:
        """Generate, validate, execute, and trace one safe query."""


class SafeTextToSQLToolResult(BaseModel):
    """Agent-facing result with one citable data-result identifier."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "rejected", "abstained", "error"]
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = Field(default=0, ge=0)
    evidence_id: str | None = Field(
        default=None,
        pattern=r"^data:text2sql:[0-9a-f-]{36}$",
    )
    error_code: str | None = None
    trace: TextToSQLTrace | None = None
    persistence_status: Literal["persisted", "failed", "not_run"]
    retryable: bool = False


class SafeTextToSQLTool(
    BaseTool[SafeTextToSQLRequest, SafeTextToSQLToolResult]
):
    """Expose the existing secure service without bypassing its controls."""

    name = "safe_text_to_sql"
    description = (
        "Answer an enabled long-tail ecommerce analytics question through "
        "structured SQL generation, PostgreSQL AST validation, a dedicated "
        "read-only role, resource limits, and sanitized tracing. Prefer "
        "predefined analytics tools when they already cover the task."
    )
    input_schema = SafeTextToSQLRequest
    output_schema = SafeTextToSQLToolResult

    def __init__(self, service: SafeTextToSQLRunner | None) -> None:
        self._service = service

    def run(
        self,
        tool_input: SafeTextToSQLRequest,
    ) -> SafeTextToSQLToolResult:
        if self._service is None:
            return SafeTextToSQLToolResult(
                status="error",
                error_code="safe_text_to_sql_not_configured",
                persistence_status="not_run",
            )

        result = self._service.run(tool_input)
        evidence_id = (
            f"data:text2sql:{result.trace.trace_id}"
            if result.status == "success"
            else None
        )
        return SafeTextToSQLToolResult(
            **result.model_dump(),
            evidence_id=evidence_id,
        )
