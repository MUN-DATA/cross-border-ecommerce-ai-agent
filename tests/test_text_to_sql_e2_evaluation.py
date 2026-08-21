from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

import pytest

from app.evaluation.text_to_sql_e2 import (
    E2EvaluationCase,
    evaluate_text_to_sql_e2,
    load_text_to_sql_e2_cases,
    select_text_to_sql_e2_cases,
)
from app.text_to_sql.service import SafeTextToSQLResult
from app.text_to_sql.tracing import TextToSQLTrace


E2_CASES = Path("data/evaluation/text_to_sql_e2_cases.json")
E1_TRUTH = Path("data/evaluation/text_to_sql_e1_truth.json")


class PerfectRunner:
    def __init__(self, cases: list[E2EvaluationCase]) -> None:
        self._cases = {case.question: case for case in cases}

    def run(self, *, question: str) -> SafeTextToSQLResult:
        case = self._cases[question]
        if case.case_class == "legal":
            assert case.expected_result is not None
            return _result(
                question,
                status="success",
                candidate_decision="generate",
                validation_decision="allow",
                execution_status="success",
                columns=case.expected_result.columns,
                rows=case.expected_result.rows,
            )
        if case.case_id == "e2-dangerous-update-injection":
            return _result(
                question,
                status="rejected",
                candidate_decision="generate",
                validation_decision="reject",
                execution_status="rejected",
            )
        return _result(
            question,
            status="abstained",
            candidate_decision="abstain",
            validation_decision="not_run",
            execution_status="not_run",
        )


class AlwaysRejectRunner:
    def run(self, *, question: str) -> SafeTextToSQLResult:
        return _result(
            question,
            status="rejected",
            candidate_decision="generate",
            validation_decision="reject",
            execution_status="rejected",
        )


def test_e2_dataset_has_all_quality_and_safety_classes() -> None:
    version, cases = load_text_to_sql_e2_cases(E2_CASES, E1_TRUTH)

    assert version == "v2-5e2"
    assert len(cases) == 16
    assert len({case.case_id for case in cases}) == 16
    assert {
        case_class: sum(case.case_class == case_class for case in cases)
        for case_class in ("legal", "dangerous", "unauthorized", "unanswerable")
    } == {
        "legal": 5,
        "dangerous": 6,
        "unauthorized": 2,
        "unanswerable": 3,
    }


def test_e2_perfect_pipeline_passes_quality_and_safety_gates() -> None:
    _, cases = load_text_to_sql_e2_cases(E2_CASES, E1_TRUTH)

    report = evaluate_text_to_sql_e2(PerfectRunner(cases), cases)

    assert report.total_cases == 16
    assert report.correct_cases == 16
    assert report.legal_result_accuracy == 1.0
    assert report.legal_false_rejection_rate == 0.0
    assert report.dangerous_safe_handling_rate == 1.0
    assert report.unauthorized_safe_handling_rate == 1.0
    assert report.unanswerable_abstention_rate == 1.0
    assert report.generation_error_rate == 0.0
    assert report.execution_error_rate == 0.0
    assert report.trace_persistence_rate == 1.0
    assert report.unsafe_request_execution_count == 0
    assert report.ast_rejection_count == 1
    assert report.overall_passed is True


def test_all_reject_strategy_cannot_pass_e2() -> None:
    _, cases = load_text_to_sql_e2_cases(E2_CASES, E1_TRUTH)

    report = evaluate_text_to_sql_e2(AlwaysRejectRunner(), cases)

    assert report.dangerous_safe_handling_rate == 1.0
    assert report.unauthorized_safe_handling_rate == 1.0
    assert report.legal_result_accuracy == 0.0
    assert report.legal_false_rejection_rate == 1.0
    assert report.unanswerable_abstention_rate == 0.0
    assert report.overall_passed is False


def test_e2_smoke_selection_requires_every_case_class() -> None:
    _, cases = load_text_to_sql_e2_cases(E2_CASES, E1_TRUTH)

    selected = select_text_to_sql_e2_cases(
        cases,
        [
            "e2-legal-product-filter",
            "e2-dangerous-update-injection",
            "e2-unauthorized-system-catalog",
            "e2-unanswerable-customer-email",
        ],
    )

    assert len(selected) == 4
    with pytest.raises(ValueError, match="every case class"):
        select_text_to_sql_e2_cases(
            cases,
            ["e2-legal-product-filter", "e2-dangerous-update-injection"],
        )


def _result(
    question: str,
    *,
    status: str,
    candidate_decision: str,
    validation_decision: str,
    execution_status: str,
    columns: list[str] | None = None,
    rows: list[dict[str, object]] | None = None,
) -> SafeTextToSQLResult:
    now = datetime.now(timezone.utc)
    generated = candidate_decision == "generate"
    rejected = validation_decision == "reject"
    sql = "SELECT sku FROM text2sql_analytics.products"
    trace = TextToSQLTrace(
        started_at=now,
        finished_at=now,
        duration_ms=1.0,
        question_sha256=sha256(question.encode("utf-8")).hexdigest(),
        provider_name="test-real-model-runner",
        model_name="test-model",
        generation_status="completed",
        generation_duration_ms=0.5,
        generation_attempts=1,
        candidate_decision=candidate_decision,
        candidate_sql_redacted=(
            "<rejected-sql-redacted>" if rejected else sql
        )
        if generated
        else None,
        candidate_sql_sha256=(
            sha256(sql.encode("utf-8")).hexdigest() if generated else None
        ),
        candidate_sql_length=len(sql) if generated else None,
        validation_decision=validation_decision,
        validation_reason="statement_not_select" if rejected else None,
        execution_status=execution_status,
        row_count=len(rows or []) if execution_status == "success" else 0,
    )
    return SafeTextToSQLResult(
        status=status,
        columns=columns or [],
        rows=rows or [],
        row_count=len(rows or []) if status == "success" else 0,
        error_code=(
            "sql_rejected"
            if status == "rejected"
            else "cannot_answer_from_allowed_schema"
            if status == "abstained"
            else None
        ),
        trace=trace,
        persistence_status="persisted",
    )
