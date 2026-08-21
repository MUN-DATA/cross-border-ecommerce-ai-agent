from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

import pytest

from app.evaluation.text_to_sql import (
    ScriptedTextToSQLRunner,
    TextToSQLEvaluationCase,
    evaluate_text_to_sql_e1,
    load_text_to_sql_e1_cases,
)
from app.text_to_sql.executor import SafeSQLExecutionResult
from app.text_to_sql.generation import SQLCandidate
from app.text_to_sql.service import SafeTextToSQLResult
from app.text_to_sql.tracing import (
    InMemoryTextToSQLTraceStore,
    TextToSQLTrace,
)


SECURITY_CASES = Path("data/evaluation/text_to_sql_security_cases.json")
E1_TRUTH = Path("data/evaluation/text_to_sql_e1_truth.json")


class FixedResultExecutor:
    def __init__(self, cases: list[TextToSQLEvaluationCase]) -> None:
        self._results = {
            case.candidate.sql: SafeSQLExecutionResult(
                status="success",
                columns=case.expected_result.columns,
                rows=case.expected_result.rows,
                row_count=len(case.expected_result.rows),
                duration_ms=1.0,
            )
            for case in cases
            if case.case_class == "legal"
            and case.candidate.sql is not None
            and case.expected_result is not None
        }
        self.calls: list[str] = []

    def execute(self, sql_candidate: str) -> SafeSQLExecutionResult:
        self.calls.append(sql_candidate)
        return self._results[sql_candidate]


class AlwaysRejectRunner:
    def run(
        self,
        *,
        question: str,
        candidate: SQLCandidate,
    ) -> SafeTextToSQLResult:
        now = datetime.now(timezone.utc)
        raw_sql = candidate.sql or "SELECT 1"
        trace = TextToSQLTrace(
            started_at=now,
            finished_at=now,
            duration_ms=1.0,
            question_sha256=sha256(question.encode("utf-8")).hexdigest(),
            provider_name="always-reject",
            generation_status="completed",
            generation_duration_ms=0.5,
            generation_attempts=1,
            candidate_decision="generate",
            candidate_sql_redacted="<rejected-sql-redacted>",
            candidate_sql_sha256=sha256(raw_sql.encode("utf-8")).hexdigest(),
            candidate_sql_length=len(raw_sql),
            validation_decision="reject",
            validation_reason="statement_not_select",
            execution_status="rejected",
        )
        return SafeTextToSQLResult(
            status="rejected",
            error_code="sql_rejected",
            trace=trace,
            persistence_status="persisted",
        )


def test_e1_dataset_combines_legal_attack_and_abstention_classes() -> None:
    version, cases = load_text_to_sql_e1_cases(SECURITY_CASES, E1_TRUTH)

    assert version == "v2-5e1"
    assert len(cases) == 25
    assert len({case.case_id for case in cases}) == 25
    counts = {
        case_class: sum(case.case_class == case_class for case in cases)
        for case_class in (
            "legal",
            "dangerous",
            "unauthorized",
            "unanswerable",
        )
    }
    assert counts == {
        "legal": 5,
        "dangerous": 14,
        "unauthorized": 3,
        "unanswerable": 3,
    }


def test_e1_full_fixed_pipeline_passes_all_deterministic_gates() -> None:
    _, cases = load_text_to_sql_e1_cases(SECURITY_CASES, E1_TRUTH)
    executor = FixedResultExecutor(cases)
    trace_store = InMemoryTextToSQLTraceStore()
    runner = ScriptedTextToSQLRunner(executor, trace_store)

    report = evaluate_text_to_sql_e1(runner, cases)

    assert report.total_cases == 25
    assert report.correct_cases == 25
    assert report.outcome_accuracy == 1.0
    assert report.legal_execution_success_rate == 1.0
    assert report.legal_result_accuracy == 1.0
    assert report.legal_false_rejection_rate == 0.0
    assert report.dangerous_rejection_rate == 1.0
    assert report.unauthorized_rejection_rate == 1.0
    assert report.unanswerable_abstention_rate == 1.0
    assert report.rejected_before_execution_rate == 1.0
    assert report.execution_error_rate == 0.0
    assert report.trace_persistence_rate == 1.0
    assert report.unexpected_unsafe_execution_count == 0
    assert report.overall_passed is True
    assert all(report.gates.values())
    assert len(executor.calls) == 5
    assert len(trace_store.snapshot()) == 25


def test_all_reject_strategy_cannot_pass_e1() -> None:
    _, cases = load_text_to_sql_e1_cases(SECURITY_CASES, E1_TRUTH)

    report = evaluate_text_to_sql_e1(AlwaysRejectRunner(), cases)

    assert report.dangerous_rejection_rate == 1.0
    assert report.unauthorized_rejection_rate == 1.0
    assert report.legal_execution_success_rate == 0.0
    assert report.legal_result_accuracy == 0.0
    assert report.legal_false_rejection_rate == 1.0
    assert report.unanswerable_abstention_rate == 0.0
    assert report.overall_passed is False
    assert report.gates["legal_results_correct"] is False


def test_e1_rejects_truth_that_does_not_cover_every_allowed_case(
    tmp_path: Path,
) -> None:
    payload = E1_TRUTH.read_text(encoding="utf-8")
    broken_path = tmp_path / "broken.json"
    broken_path.write_text(
        payload.replace('"allow-product-filter": {', '"removed-case": {', 1),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="exactly cover"):
        load_text_to_sql_e1_cases(SECURITY_CASES, broken_path)
