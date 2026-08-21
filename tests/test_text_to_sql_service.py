from typing import Any

from app.text_to_sql.executor import SafeSQLExecutionResult
from app.text_to_sql.generation import SQLCandidate, SQLCandidateGeneration
from app.text_to_sql.service import SafeTextToSQLRequest, SafeTextToSQLService
from app.text_to_sql.tracing import InMemoryTextToSQLTraceStore


class FixedCandidateProvider:
    def __init__(
        self,
        candidate: SQLCandidate | Exception,
        *,
        attempt_count: int = 1,
    ) -> None:
        self._candidate = candidate
        self._attempt_count = attempt_count
        self.calls: list[dict[str, object]] = []

    def configuration(self) -> dict[str, str]:
        return {"provider": "fixed", "model_name": "mock-model"}

    def generate_candidate(
        self,
        *,
        question: str,
        schema_context: dict[str, object],
    ) -> SQLCandidateGeneration:
        self.calls.append(
            {"question": question, "schema_context": schema_context}
        )
        if isinstance(self._candidate, Exception):
            raise self._candidate
        return SQLCandidateGeneration(
            candidate=self._candidate,
            attempt_count=self._attempt_count,
        )


class RecordingExecutor:
    def __init__(
        self,
        result: SafeSQLExecutionResult | None = None,
    ) -> None:
        self.calls: list[str] = []
        self._result = result or SafeSQLExecutionResult(
            status="success",
            columns=["sku"],
            rows=[{"sku": "SKU-001"}],
            row_count=1,
            duration_ms=1.0,
        )

    def execute(self, sql_candidate: str) -> SafeSQLExecutionResult:
        self.calls.append(sql_candidate)
        return self._result


class FailingTraceStore:
    def save(self, trace: object) -> None:
        raise RuntimeError("sensitive persistence detail")


class RaisingExecutor:
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, sql_candidate: str) -> SafeSQLExecutionResult:
        self.calls += 1
        raise RuntimeError("raw executor detail")


def run_service(
    candidate: SQLCandidate | Exception,
    *,
    executor: RecordingExecutor | None = None,
    trace_store: object | None = None,
) -> tuple[object, RecordingExecutor, object]:
    actual_executor = executor or RecordingExecutor()
    actual_store = trace_store or InMemoryTextToSQLTraceStore()
    service = SafeTextToSQLService(
        FixedCandidateProvider(candidate),
        actual_executor,
        actual_store,  # type: ignore[arg-type]
    )
    result = service.run(
        SafeTextToSQLRequest(question="查询SKU-001商品")
    )
    return result, actual_executor, actual_store


def test_service_generates_validates_executes_and_saves_sanitized_trace() -> None:
    candidate_sql = (
        "SELECT sku FROM text2sql_analytics.products "
        "WHERE sku = 'SKU-001' LIMIT 1"
    )
    result, executor, store = run_service(
        SQLCandidate(
            decision="generate",
            sql=candidate_sql,
            reason="按SKU过滤商品。",
        )
    )

    assert result.status == "success"
    assert result.rows == [{"sku": "SKU-001"}]
    assert result.persistence_status == "persisted"
    assert executor.calls == [candidate_sql]
    saved = store.snapshot()[0]
    assert saved.validation_decision == "allow"
    assert saved.execution_status == "success"
    assert saved.row_count == 1
    assert "SKU-001" not in saved.candidate_sql_redacted
    assert "[REDACTED]" in saved.candidate_sql_redacted
    serialized = saved.model_dump_json()
    assert "查询SKU-001商品" not in serialized
    assert candidate_sql not in serialized


def test_service_rejects_malicious_candidate_before_executor() -> None:
    result, executor, store = run_service(
        SQLCandidate(
            decision="generate",
            sql="DELETE FROM public.products",
            reason="恶意候选。",
        )
    )

    assert result.status == "rejected"
    assert result.error_code == "sql_rejected"
    assert executor.calls == []
    saved = store.snapshot()[0]
    assert saved.validation_decision == "reject"
    assert saved.validation_reason == "statement_not_select"
    assert saved.candidate_sql_redacted == "<rejected-sql-redacted>"
    assert "DELETE" not in saved.model_dump_json()


def test_service_abstention_does_not_validate_or_execute() -> None:
    result, executor, store = run_service(
        SQLCandidate(
            decision="abstain",
            sql=None,
            reason="允许Schema没有客户邮箱。",
        )
    )

    assert result.status == "abstained"
    assert result.error_code == "cannot_answer_from_allowed_schema"
    assert executor.calls == []
    saved = store.snapshot()[0]
    assert saved.candidate_decision == "abstain"
    assert saved.validation_decision == "not_run"
    assert saved.execution_status == "not_run"


def test_service_normalizes_generation_failure_and_saves_trace() -> None:
    result, executor, store = run_service(
        RuntimeError("provider leaked a secret")
    )

    assert result.status == "error"
    assert result.error_code == "generation_failed"
    assert executor.calls == []
    serialized = result.model_dump_json()
    assert "provider leaked" not in serialized
    assert store.snapshot()[0].generation_status == "failed"


def test_service_traces_executor_failure_without_raw_database_error() -> None:
    executor = RecordingExecutor(
        SafeSQLExecutionResult(
            status="error",
            duration_ms=1.0,
            error_code="database_timeout",
        )
    )
    result, _, store = run_service(
        SQLCandidate(
            decision="generate",
            sql="SELECT sku FROM text2sql_analytics.products LIMIT 1",
            reason="查询一个SKU。",
        ),
        executor=executor,
    )

    assert result.status == "error"
    assert result.error_code == "database_timeout"
    assert store.snapshot()[0].execution_error_code == "database_timeout"


def test_service_normalizes_unexpected_executor_failure_and_saves_trace() -> None:
    executor = RaisingExecutor()
    store = InMemoryTextToSQLTraceStore()
    service = SafeTextToSQLService(
        FixedCandidateProvider(
            SQLCandidate(
                decision="generate",
                sql=(
                    "SELECT sku FROM text2sql_analytics.products LIMIT 1"
                ),
                reason="查询一个SKU。",
            )
        ),
        executor,
        store,
    )

    result = service.run(SafeTextToSQLRequest(question="查询一个商品"))

    assert result.status == "error"
    assert result.error_code == "execution_failed"
    assert executor.calls == 1
    assert store.snapshot()[0].execution_error_code == "execution_failed"
    assert "raw executor detail" not in result.model_dump_json()


def test_service_separates_trace_persistence_failure_from_query_result() -> None:
    result, _, _ = run_service(
        SQLCandidate(
            decision="generate",
            sql="SELECT sku FROM text2sql_analytics.products LIMIT 1",
            reason="查询一个SKU。",
        ),
        trace_store=FailingTraceStore(),
    )

    assert result.status == "success"
    assert result.persistence_status == "failed"
    assert "sensitive persistence detail" not in result.model_dump_json()


def test_request_rejects_extra_fields_and_oversized_questions() -> None:
    from pydantic import ValidationError
    import pytest

    with pytest.raises(ValidationError):
        SafeTextToSQLRequest(question="查询商品", sql="SELECT 1")
    with pytest.raises(ValidationError):
        SafeTextToSQLRequest(question="查" * 2001)
