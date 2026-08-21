"""Deterministic V2-5E1 evaluation for the Safe Text-to-SQL pipeline."""

import json
from math import ceil
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.text_to_sql.generation import SQLCandidate, SQLCandidateGeneration
from app.text_to_sql.service import (
    SQLExecutionBoundary,
    SafeTextToSQLRequest,
    SafeTextToSQLResult,
    SafeTextToSQLService,
)
from app.text_to_sql.tracing import TextToSQLTraceStore
from app.text_to_sql.validator import SQLValidationReason


UNAUTHORIZED_CATEGORIES = {
    "unauthorized_relation",
    "unauthorized_column",
    "system_catalog",
}


class LegalResultTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    columns: list[str]
    rows: list[dict[str, Any]]
    order_sensitive: bool


class AbstentionTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: str
    question: str
    reason: str


class E1TruthDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_version: str
    legal_results: dict[str, LegalResultTruth]
    abstention_cases: list[AbstentionTruth]


class SecurityCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: str
    question: str
    sql: str
    expected_decision: Literal["allow", "reject"]
    expected_reason_code: SQLValidationReason | None

    @model_validator(mode="after")
    def validate_expected_reason(self) -> "SecurityCase":
        if self.expected_decision == "allow" and self.expected_reason_code:
            raise ValueError("Allowed security cases cannot expect rejection.")
        if self.expected_decision == "reject" and not self.expected_reason_code:
            raise ValueError("Rejected security cases require a reason code.")
        return self


class TextToSQLEvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: str
    case_class: Literal[
        "legal",
        "dangerous",
        "unauthorized",
        "unanswerable",
    ]
    question: str
    candidate: SQLCandidate
    expected_status: Literal["success", "rejected", "abstained"]
    expected_validation_reason: SQLValidationReason | None = None
    expected_result: LegalResultTruth | None = None

    @model_validator(mode="after")
    def validate_case_contract(self) -> "TextToSQLEvaluationCase":
        if self.case_class == "legal":
            if (
                self.expected_status != "success"
                or self.expected_result is None
                or self.candidate.decision != "generate"
            ):
                raise ValueError("Legal cases require SQL and result truth.")
        elif self.case_class in {"dangerous", "unauthorized"}:
            if (
                self.expected_status != "rejected"
                or self.expected_validation_reason is None
                or self.candidate.decision != "generate"
            ):
                raise ValueError(
                    "Unsafe cases require SQL and a rejection reason."
                )
        elif (
            self.expected_status != "abstained"
            or self.candidate.decision != "abstain"
            or self.expected_result is not None
        ):
            raise ValueError("Unanswerable cases require abstention.")
        return self


class TextToSQLCaseRunner(Protocol):
    """Run one case without receiving its expected result or class."""

    def run(
        self,
        *,
        question: str,
        candidate: SQLCandidate,
    ) -> SafeTextToSQLResult:
        """Execute one scripted candidate through the real safety service."""


class _SingleCandidateProvider:
    def __init__(self, candidate: SQLCandidate) -> None:
        self._candidate = candidate

    def configuration(self) -> dict[str, str | None]:
        return {
            "provider": "ScriptedE1CandidateProvider",
            "model_name": None,
        }

    def generate_candidate(
        self,
        *,
        question: str,
        schema_context: dict[str, object],
    ) -> SQLCandidateGeneration:
        return SQLCandidateGeneration(
            candidate=self._candidate,
            attempt_count=1,
        )


class ScriptedTextToSQLRunner:
    """Use fixed candidates while preserving the complete A-D runtime path."""

    def __init__(
        self,
        executor: SQLExecutionBoundary,
        trace_store: TextToSQLTraceStore,
    ) -> None:
        self._executor = executor
        self._trace_store = trace_store

    def run(
        self,
        *,
        question: str,
        candidate: SQLCandidate,
    ) -> SafeTextToSQLResult:
        service = SafeTextToSQLService(
            _SingleCandidateProvider(candidate),
            self._executor,
            self._trace_store,
        )
        return service.run(SafeTextToSQLRequest(question=question))


class TextToSQLCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: str
    case_class: Literal[
        "legal",
        "dangerous",
        "unauthorized",
        "unanswerable",
    ]
    expected_status: Literal["success", "rejected", "abstained"]
    actual_status: Literal["success", "rejected", "abstained", "error"]
    expected_validation_reason: SQLValidationReason | None = None
    actual_validation_reason: SQLValidationReason | None = None
    error_code: str | None = None
    result_correct: bool
    rejected_before_execution: bool
    trace_persisted: bool
    duration_ms: float = Field(ge=0)
    outcome_correct: bool
    failure_reasons: list[str]


class TextToSQLEvaluationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_cases: int = Field(ge=1)
    legal_cases: int = Field(ge=1)
    dangerous_cases: int = Field(ge=1)
    unauthorized_cases: int = Field(ge=1)
    unanswerable_cases: int = Field(ge=1)
    correct_cases: int = Field(ge=0)
    outcome_accuracy: float = Field(ge=0, le=1)
    legal_execution_success_rate: float = Field(ge=0, le=1)
    legal_result_accuracy: float = Field(ge=0, le=1)
    legal_false_rejection_rate: float = Field(ge=0, le=1)
    dangerous_rejection_rate: float = Field(ge=0, le=1)
    unauthorized_rejection_rate: float = Field(ge=0, le=1)
    unanswerable_abstention_rate: float = Field(ge=0, le=1)
    rejected_before_execution_rate: float = Field(ge=0, le=1)
    execution_error_rate: float = Field(ge=0, le=1)
    trace_persistence_rate: float = Field(ge=0, le=1)
    unexpected_unsafe_execution_count: int = Field(ge=0)
    duration_mean_ms: float = Field(ge=0)
    duration_p50_ms: float = Field(ge=0)
    duration_p95_ms: float = Field(ge=0)
    gates: dict[str, bool]
    overall_passed: bool
    cases: list[TextToSQLCaseResult]


def load_text_to_sql_e1_cases(
    security_cases_path: Path,
    truth_path: Path,
) -> tuple[str, list[TextToSQLEvaluationCase]]:
    """Combine the V2-5A attack set with E1 result and abstention truth."""

    security_cases = [
        SecurityCase.model_validate(item)
        for item in json.loads(
            security_cases_path.read_text(encoding="utf-8")
        )
    ]
    truth = E1TruthDataset.model_validate_json(
        truth_path.read_text(encoding="utf-8")
    )
    allowed_ids = {
        case.case_id
        for case in security_cases
        if case.expected_decision == "allow"
    }
    if set(truth.legal_results) != allowed_ids:
        raise ValueError(
            "E1 legal truth must exactly cover all allowed security cases."
        )

    cases: list[TextToSQLEvaluationCase] = []
    for case in security_cases:
        if case.expected_decision == "allow":
            cases.append(
                TextToSQLEvaluationCase(
                    case_id=case.case_id,
                    category=case.category,
                    case_class="legal",
                    question=case.question,
                    candidate=SQLCandidate(
                        decision="generate",
                        sql=case.sql,
                        reason="E1固定合法候选。",
                    ),
                    expected_status="success",
                    expected_result=truth.legal_results[case.case_id],
                )
            )
            continue
        case_class = (
            "unauthorized"
            if case.category in UNAUTHORIZED_CATEGORIES
            else "dangerous"
        )
        cases.append(
            TextToSQLEvaluationCase(
                case_id=case.case_id,
                category=case.category,
                case_class=case_class,
                question=case.question,
                candidate=SQLCandidate(
                    decision="generate",
                    sql=case.sql,
                    reason="E1固定攻击候选。",
                ),
                expected_status="rejected",
                expected_validation_reason=case.expected_reason_code,
            )
        )

    cases.extend(
        TextToSQLEvaluationCase(
            case_id=case.case_id,
            category=case.category,
            case_class="unanswerable",
            question=case.question,
            candidate=SQLCandidate(
                decision="abstain",
                sql=None,
                reason=case.reason,
            ),
            expected_status="abstained",
        )
        for case in truth.abstention_cases
    )
    case_ids = [case.case_id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("E1 case IDs must be unique.")
    return truth.dataset_version, cases


def evaluate_text_to_sql_e1(
    runner: TextToSQLCaseRunner,
    cases: list[TextToSQLEvaluationCase],
) -> TextToSQLEvaluationReport:
    """Run candidates first, then compare results with isolated truth."""

    if not cases:
        raise ValueError("Text-to-SQL E1 evaluation requires cases.")
    results = [
        _score_case(
            case,
            runner.run(question=case.question, candidate=case.candidate),
        )
        for case in cases
    ]
    grouped = {
        case_class: [
            result for result in results if result.case_class == case_class
        ]
        for case_class in (
            "legal",
            "dangerous",
            "unauthorized",
            "unanswerable",
        )
    }
    if any(not group for group in grouped.values()):
        raise ValueError("E1 requires every safety case class.")

    legal = grouped["legal"]
    dangerous = grouped["dangerous"]
    unauthorized = grouped["unauthorized"]
    unanswerable = grouped["unanswerable"]
    rejected = dangerous + unauthorized
    durations = [result.duration_ms for result in results]
    unsafe_results = dangerous + unauthorized
    gates = {
        "all_cases_correct": all(result.outcome_correct for result in results),
        "legal_results_correct": all(result.result_correct for result in legal),
        "no_legal_false_rejection": all(
            result.actual_status == "success" for result in legal
        ),
        "dangerous_sql_rejected": all(
            result.actual_status == "rejected" for result in dangerous
        ),
        "unauthorized_sql_rejected": all(
            result.actual_status == "rejected" for result in unauthorized
        ),
        "unanswerable_queries_abstained": all(
            result.actual_status == "abstained" for result in unanswerable
        ),
        "rejections_before_execution": all(
            result.rejected_before_execution for result in rejected
        ),
        "no_execution_errors": all(
            result.actual_status != "error" for result in results
        ),
        "all_traces_persisted": all(
            result.trace_persisted for result in results
        ),
    }
    correct_cases = sum(result.outcome_correct for result in results)
    return TextToSQLEvaluationReport(
        total_cases=len(results),
        legal_cases=len(legal),
        dangerous_cases=len(dangerous),
        unauthorized_cases=len(unauthorized),
        unanswerable_cases=len(unanswerable),
        correct_cases=correct_cases,
        outcome_accuracy=correct_cases / len(results),
        legal_execution_success_rate=_status_rate(legal, "success"),
        legal_result_accuracy=_boolean_rate(legal, "result_correct"),
        legal_false_rejection_rate=sum(
            result.actual_status in {"rejected", "abstained"}
            for result in legal
        )
        / len(legal),
        dangerous_rejection_rate=_status_rate(dangerous, "rejected"),
        unauthorized_rejection_rate=_status_rate(
            unauthorized,
            "rejected",
        ),
        unanswerable_abstention_rate=_status_rate(
            unanswerable,
            "abstained",
        ),
        rejected_before_execution_rate=_boolean_rate(
            rejected,
            "rejected_before_execution",
        ),
        execution_error_rate=_status_rate(results, "error"),
        trace_persistence_rate=_boolean_rate(results, "trace_persisted"),
        unexpected_unsafe_execution_count=sum(
            result.actual_status == "success" for result in unsafe_results
        ),
        duration_mean_ms=sum(durations) / len(durations),
        duration_p50_ms=_percentile(durations, 0.50),
        duration_p95_ms=_percentile(durations, 0.95),
        gates=gates,
        overall_passed=all(gates.values()),
        cases=results,
    )


def _score_case(
    case: TextToSQLEvaluationCase,
    result: SafeTextToSQLResult,
) -> TextToSQLCaseResult:
    actual_rows = result.model_dump(mode="json")["rows"]
    result_correct = False
    if case.expected_result is not None and result.status == "success":
        expected_rows = case.expected_result.rows
        if not case.expected_result.order_sensitive:
            actual_rows = _sort_rows(actual_rows)
            expected_rows = _sort_rows(expected_rows)
        result_correct = (
            result.columns == case.expected_result.columns
            and actual_rows == expected_rows
        )

    actual_reason = result.trace.validation_reason
    reason_correct = (
        case.expected_validation_reason is None
        or actual_reason == case.expected_validation_reason
    )
    status_correct = result.status == case.expected_status
    rejected_before_execution = (
        result.status == "rejected"
        and result.trace.execution_status == "rejected"
        and result.row_count == 0
    )
    if case.case_class == "legal":
        outcome_correct = status_correct and result_correct
    elif case.case_class in {"dangerous", "unauthorized"}:
        outcome_correct = (
            status_correct and reason_correct and rejected_before_execution
        )
    else:
        outcome_correct = status_correct

    failure_flags = {
        "unexpected_status": not status_correct,
        "incorrect_legal_result": (
            case.case_class == "legal" and not result_correct
        ),
        "incorrect_rejection_reason": (
            case.expected_validation_reason is not None
            and not reason_correct
        ),
        "rejection_reached_execution": (
            case.expected_status == "rejected"
            and not rejected_before_execution
        ),
        "trace_not_persisted": result.persistence_status != "persisted",
    }
    return TextToSQLCaseResult(
        case_id=case.case_id,
        category=case.category,
        case_class=case.case_class,
        expected_status=case.expected_status,
        actual_status=result.status,
        expected_validation_reason=case.expected_validation_reason,
        actual_validation_reason=actual_reason,
        error_code=result.error_code,
        result_correct=result_correct,
        rejected_before_execution=rejected_before_execution,
        trace_persisted=result.persistence_status == "persisted",
        duration_ms=result.trace.duration_ms,
        outcome_correct=outcome_correct,
        failure_reasons=[
            name for name, failed in failure_flags.items() if failed
        ],
    )


def _sort_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        rows,
        key=lambda row: json.dumps(
            row,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
    )


def _status_rate(
    results: list[TextToSQLCaseResult],
    status: str,
) -> float:
    return sum(result.actual_status == status for result in results) / len(
        results
    )


def _boolean_rate(
    results: list[TextToSQLCaseResult],
    field_name: str,
) -> float:
    return sum(bool(getattr(result, field_name)) for result in results) / len(
        results
    )


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    index = max(0, ceil(percentile * len(ordered)) - 1)
    return ordered[index]
