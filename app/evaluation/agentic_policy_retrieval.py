from math import ceil
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from app.evaluation.policy_retrieval import PolicyRetrievalCase
from app.rag.agentic_policy_retrieval import (
    AgenticPolicyRetrievalRequest,
    AgenticPolicyRetrievalResult,
    AgenticPolicyRetrievalTraceRound,
)


class AgenticPolicyRetriever(Protocol):
    """Minimal bounded retrieval capability required by offline evaluation."""

    def retrieve(
        self,
        request: AgenticPolicyRetrievalRequest,
    ) -> AgenticPolicyRetrievalResult:
        """Run one case without receiving its expected or excluded truth."""


class AgenticPolicyRetrievalCaseResult(BaseModel):
    """Deterministic outcome, evidence, rewrite, and latency scores."""

    case_id: str
    query_types: list[str]
    answerable: bool
    status: Literal["sufficient", "insufficient", "error"]
    result_reason: str
    error_code: str | None
    retryable: bool
    expected_chunk_ids: list[str]
    excluded_chunk_ids: list[str]
    selected_chunk_ids: list[str]
    retrieved_chunk_ids_by_round: list[list[str]]
    trace: list[AgenticPolicyRetrievalTraceRound]
    retrieval_count: int = Field(ge=0)
    rewrite_count: int = Field(ge=0)
    duration_ms: float = Field(ge=0)
    expected_evidence_recall: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
    )
    excluded_chunks_selected: list[str]
    answerable_accepted: bool
    answerable_false_rejection: bool
    no_answer_rejected: bool
    no_answer_false_positive: bool
    errored: bool
    rewrite_triggered: bool
    rewrite_gain: bool
    rewrite_harm: bool
    outcome_correct: bool
    failure_reasons: list[str]


class AgenticPolicyRetrievalEvaluationReport(BaseModel):
    """Aggregate quality, boundedness, and local latency measurements."""

    total_cases: int = Field(ge=1)
    answerable_cases: int = Field(ge=0)
    unanswerable_cases: int = Field(ge=0)
    correct_cases: int = Field(ge=0)
    outcome_accuracy: float = Field(ge=0.0, le=1.0)
    answerable_acceptance_rate: float = Field(ge=0.0, le=1.0)
    answerable_correct_rate: float = Field(ge=0.0, le=1.0)
    answerable_false_rejection_rate: float = Field(ge=0.0, le=1.0)
    no_answer_rejection_rate: float = Field(ge=0.0, le=1.0)
    no_answer_false_positive_rate: float = Field(ge=0.0, le=1.0)
    error_rate: float = Field(ge=0.0, le=1.0)
    mean_expected_evidence_recall: float = Field(ge=0.0, le=1.0)
    excluded_chunk_selection_rate: float = Field(ge=0.0, le=1.0)
    rewritten_cases: int = Field(ge=0)
    rewrite_trigger_rate: float = Field(ge=0.0, le=1.0)
    rewrite_gain_rate: float = Field(ge=0.0, le=1.0)
    rewrite_harm_rate: float = Field(ge=0.0, le=1.0)
    mean_retrieval_count: float = Field(ge=0.0)
    mean_rewrite_count: float = Field(ge=0.0)
    duration_mean_ms: float = Field(ge=0.0)
    duration_p50_ms: float = Field(ge=0.0)
    duration_p95_ms: float = Field(ge=0.0)
    cases: list[AgenticPolicyRetrievalCaseResult]


def evaluate_agentic_policy_retrieval(
    retriever: AgenticPolicyRetriever,
    cases: list[PolicyRetrievalCase],
) -> AgenticPolicyRetrievalEvaluationReport:
    """Run fixed cases, then score outputs without leaking truth at runtime."""

    if not cases:
        raise ValueError(
            "Agentic policy retrieval evaluation requires cases."
        )

    results: list[AgenticPolicyRetrievalCaseResult] = []
    for case in cases:
        result = retriever.retrieve(
            AgenticPolicyRetrievalRequest(
                query=case.query,
                as_of_date=case.as_of_date,
            )
        )
        results.append(_score_case(case, result))

    answerable_results = [result for result in results if result.answerable]
    unanswerable_results = [
        result for result in results if not result.answerable
    ]
    rewritten_results = [
        result for result in results if result.rewrite_triggered
    ]
    durations = [result.duration_ms for result in results]
    expected_recalls = [
        result.expected_evidence_recall
        for result in answerable_results
        if result.expected_evidence_recall is not None
    ]
    correct_cases = sum(result.outcome_correct for result in results)

    return AgenticPolicyRetrievalEvaluationReport(
        total_cases=len(results),
        answerable_cases=len(answerable_results),
        unanswerable_cases=len(unanswerable_results),
        correct_cases=correct_cases,
        outcome_accuracy=correct_cases / len(results),
        answerable_acceptance_rate=_rate(
            answerable_results,
            "answerable_accepted",
        ),
        answerable_correct_rate=_rate(
            answerable_results,
            "outcome_correct",
        ),
        answerable_false_rejection_rate=_rate(
            answerable_results,
            "answerable_false_rejection",
        ),
        no_answer_rejection_rate=_rate(
            unanswerable_results,
            "no_answer_rejected",
        ),
        no_answer_false_positive_rate=_rate(
            unanswerable_results,
            "no_answer_false_positive",
        ),
        error_rate=_rate(results, "errored"),
        mean_expected_evidence_recall=_mean(expected_recalls),
        excluded_chunk_selection_rate=_rate(
            results,
            "excluded_chunks_selected",
        ),
        rewritten_cases=len(rewritten_results),
        rewrite_trigger_rate=len(rewritten_results) / len(results),
        rewrite_gain_rate=_rate(rewritten_results, "rewrite_gain"),
        rewrite_harm_rate=_rate(rewritten_results, "rewrite_harm"),
        mean_retrieval_count=_mean(
            [float(result.retrieval_count) for result in results]
        ),
        mean_rewrite_count=_mean(
            [float(result.rewrite_count) for result in results]
        ),
        duration_mean_ms=_mean(durations),
        duration_p50_ms=_percentile(durations, 0.50),
        duration_p95_ms=_percentile(durations, 0.95),
        cases=results,
    )


def _score_case(
    case: PolicyRetrievalCase,
    result: AgenticPolicyRetrievalResult,
) -> AgenticPolicyRetrievalCaseResult:
    expected_ids = set(case.expected_chunk_ids)
    excluded_ids = set(case.excluded_chunk_ids)
    selected_ids = [item.chunk_id for item in result.evidence]
    selected_id_set = set(selected_ids)
    retrieved_by_round = [
        round_.retrieved_chunk_ids for round_ in result.trace
    ]
    first_round_ids = set(retrieved_by_round[0]) if retrieved_by_round else set()
    expected_recall = (
        len(selected_id_set & expected_ids) / len(expected_ids)
        if expected_ids
        else None
    )
    expected_evidence_complete = bool(expected_ids) and (
        expected_ids <= selected_id_set
    )
    excluded_selected = sorted(excluded_ids & selected_id_set)
    answerable_accepted = case.answerable and result.status == "sufficient"
    answerable_false_rejection = (
        case.answerable and result.status == "insufficient"
    )
    no_answer_rejected = (
        not case.answerable and result.status == "insufficient"
    )
    no_answer_false_positive = (
        not case.answerable and result.status == "sufficient"
    )
    errored = result.status == "error"
    rewrite_triggered = result.rewrite_count > 0
    first_round_evidence_complete = bool(expected_ids) and (
        expected_ids <= first_round_ids
    )
    outcome_correct = (
        (
            case.answerable
            and answerable_accepted
            and expected_evidence_complete
            and not excluded_selected
        )
        or no_answer_rejected
    )
    rewrite_gain = (
        case.answerable
        and rewrite_triggered
        and not first_round_evidence_complete
        and outcome_correct
    )
    rewrite_harm = (
        case.answerable
        and rewrite_triggered
        and first_round_evidence_complete
        and not outcome_correct
    )
    failure_flags = {
        "error": errored,
        "answerable_false_rejection": answerable_false_rejection,
        "no_answer_false_positive": no_answer_false_positive,
        "missing_expected_evidence": (
            case.answerable and not expected_evidence_complete
        ),
        "excluded_evidence_selected": bool(excluded_selected),
    }

    return AgenticPolicyRetrievalCaseResult(
        case_id=case.case_id,
        query_types=case.query_types,
        answerable=case.answerable,
        status=result.status,
        result_reason=result.reason,
        error_code=result.error_code,
        retryable=result.retryable,
        expected_chunk_ids=case.expected_chunk_ids,
        excluded_chunk_ids=case.excluded_chunk_ids,
        selected_chunk_ids=selected_ids,
        retrieved_chunk_ids_by_round=retrieved_by_round,
        trace=result.trace,
        retrieval_count=result.retrieval_count,
        rewrite_count=result.rewrite_count,
        duration_ms=result.duration_ms,
        expected_evidence_recall=expected_recall,
        excluded_chunks_selected=excluded_selected,
        answerable_accepted=answerable_accepted,
        answerable_false_rejection=answerable_false_rejection,
        no_answer_rejected=no_answer_rejected,
        no_answer_false_positive=no_answer_false_positive,
        errored=errored,
        rewrite_triggered=rewrite_triggered,
        rewrite_gain=rewrite_gain,
        rewrite_harm=rewrite_harm,
        outcome_correct=outcome_correct,
        failure_reasons=[
            name for name, failed in failure_flags.items() if failed
        ],
    )


def _rate(
    results: list[AgenticPolicyRetrievalCaseResult],
    attribute: str,
) -> float:
    if not results:
        return 0.0
    return sum(bool(getattr(result, attribute)) for result in results) / len(
        results
    )


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, ceil(percentile * len(ordered)) - 1)]
