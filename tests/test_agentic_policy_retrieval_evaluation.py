from datetime import date
from pathlib import Path

import pytest

from app.evaluation.agentic_policy_retrieval import (
    evaluate_agentic_policy_retrieval,
)
from app.evaluation.policy_retrieval import (
    PolicyRetrievalCase,
    load_policy_retrieval_cases,
)
from app.rag.agentic_policy_retrieval import (
    AgenticPolicyRetrievalRequest,
    AgenticPolicyRetrievalResult,
    AgenticPolicyRetrievalTraceRound,
    PolicyEvidenceAssessment,
)
from app.tools.policy_search import PolicyEvidence


PROJECT_ROOT = Path(__file__).parents[1]
CASES_PATH = (
    PROJECT_ROOT / "data" / "evaluation" / "policy_retrieval_cases_v2_4.json"
)


class FixedResultRetriever:
    def __init__(
        self,
        results_by_query: dict[str, AgenticPolicyRetrievalResult],
    ) -> None:
        self._results_by_query = results_by_query
        self.requests: list[AgenticPolicyRetrievalRequest] = []

    def retrieve(
        self,
        request: AgenticPolicyRetrievalRequest,
    ) -> AgenticPolicyRetrievalResult:
        self.requests.append(request)
        return self._results_by_query[request.query]


class AlwaysAbstainRetriever:
    def __init__(self) -> None:
        self.requests: list[AgenticPolicyRetrievalRequest] = []

    def retrieve(
        self,
        request: AgenticPolicyRetrievalRequest,
    ) -> AgenticPolicyRetrievalResult:
        self.requests.append(request)
        return build_result(
            status="insufficient",
            rounds=[([], "abstain")],
            duration_ms=1.0,
        )


def build_case(
    case_id: str,
    *,
    expected_chunk_ids: list[str] | None = None,
    excluded_chunk_ids: list[str] | None = None,
) -> PolicyRetrievalCase:
    expected = expected_chunk_ids or []
    return PolicyRetrievalCase(
        case_id=case_id,
        query=case_id,
        query_types=["test"],
        as_of_date=date(2026, 8, 14),
        answerable=bool(expected),
        expected_chunk_ids=expected,
        excluded_chunk_ids=excluded_chunk_ids or [],
        expected_tool_status="success" if expected else "no_results",
    )


def build_evidence(chunk_id: str) -> PolicyEvidence:
    return PolicyEvidence(
        chunk_id=chunk_id,
        document_id=chunk_id.split("#", maxsplit=1)[0],
        title="合成政策",
        section="测试章节",
        content="用于离线评估的合成政策内容。",
        source="test-policy",
        platform="test-marketplace",
        policy_version="1.0",
        effective_from=date(2026, 1, 1),
        effective_to=None,
        score=0.9,
    )


def build_result(
    *,
    status: str,
    selected_chunk_ids: list[str] | None = None,
    rounds: list[tuple[list[str], str | None]],
    rewrite_count: int = 0,
    duration_ms: float,
) -> AgenticPolicyRetrievalResult:
    trace: list[AgenticPolicyRetrievalTraceRound] = []
    for round_number, (chunk_ids, decision) in enumerate(rounds, start=1):
        assessment = None
        if decision == "answer":
            assessment = PolicyEvidenceAssessment(
                decision="answer",
                reason="证据足够。",
                supporting_chunk_ids=selected_chunk_ids or chunk_ids,
            )
        elif decision == "rewrite":
            assessment = PolicyEvidenceAssessment(
                decision="rewrite",
                reason="需要一次更聚焦的检索。",
                rewritten_query=f"rewritten query {round_number}",
            )
        elif decision == "abstain":
            assessment = PolicyEvidenceAssessment(
                decision="abstain",
                reason="证据不足。",
            )
        trace.append(
            AgenticPolicyRetrievalTraceRound(
                round_number=round_number,
                query=f"query {round_number}",
                search_status="success" if chunk_ids else "no_results",
                retrieved_chunk_ids=chunk_ids,
                search_duration_ms=0.5,
                assessment=assessment,
                assessment_duration_ms=(0.5 if assessment else None),
            )
        )

    error_code = "retrieval_unavailable" if status == "error" else None
    return AgenticPolicyRetrievalResult(
        status=status,
        evidence=[
            build_evidence(chunk_id)
            for chunk_id in (selected_chunk_ids or [])
        ],
        reason="固定评估结果。",
        retrieval_count=len(trace),
        rewrite_count=rewrite_count,
        duration_ms=duration_ms,
        trace=trace,
        error_code=error_code,
        retryable=bool(error_code),
    )


def test_evaluation_reports_quality_rewrite_and_latency_metrics() -> None:
    cases = [
        build_case("direct", expected_chunk_ids=["policy#a"]),
        build_case("gain", expected_chunk_ids=["policy#b"]),
        build_case("false-reject", expected_chunk_ids=["policy#c"]),
        build_case("harm", expected_chunk_ids=["policy#d"]),
        build_case("no-answer-rejected"),
        build_case(
            "no-answer-accepted",
            excluded_chunk_ids=["policy#dangerous"],
        ),
        build_case("no-answer-error"),
    ]
    retriever = FixedResultRetriever(
        {
            "direct": build_result(
                status="sufficient",
                selected_chunk_ids=["policy#a"],
                rounds=[(["policy#a"], "answer")],
                duration_ms=1.0,
            ),
            "gain": build_result(
                status="sufficient",
                selected_chunk_ids=["policy#b"],
                rounds=[
                    (["policy#other"], "rewrite"),
                    (["policy#b"], "answer"),
                ],
                rewrite_count=1,
                duration_ms=2.0,
            ),
            "false-reject": build_result(
                status="insufficient",
                rounds=[(["policy#other"], "abstain")],
                duration_ms=3.0,
            ),
            "harm": build_result(
                status="insufficient",
                rounds=[
                    (["policy#d"], "rewrite"),
                    (["policy#other"], "abstain"),
                ],
                rewrite_count=1,
                duration_ms=4.0,
            ),
            "no-answer-rejected": build_result(
                status="insufficient",
                rounds=[(["policy#other"], "abstain")],
                duration_ms=5.0,
            ),
            "no-answer-accepted": build_result(
                status="sufficient",
                selected_chunk_ids=["policy#dangerous"],
                rounds=[(["policy#dangerous"], "answer")],
                duration_ms=6.0,
            ),
            "no-answer-error": build_result(
                status="error",
                rounds=[([], None)],
                duration_ms=7.0,
            ),
        }
    )

    report = evaluate_agentic_policy_retrieval(retriever, cases)

    assert report.total_cases == 7
    assert report.answerable_cases == 4
    assert report.unanswerable_cases == 3
    assert report.correct_cases == 3
    assert report.outcome_accuracy == pytest.approx(3 / 7)
    assert report.answerable_acceptance_rate == 0.5
    assert report.answerable_correct_rate == 0.5
    assert report.answerable_false_rejection_rate == 0.5
    assert report.no_answer_rejection_rate == pytest.approx(1 / 3)
    assert report.no_answer_false_positive_rate == pytest.approx(1 / 3)
    assert report.error_rate == pytest.approx(1 / 7)
    assert report.mean_expected_evidence_recall == 0.5
    assert report.excluded_chunk_selection_rate == pytest.approx(1 / 7)
    assert report.rewritten_cases == 2
    assert report.rewrite_trigger_rate == pytest.approx(2 / 7)
    assert report.rewrite_gain_rate == 0.5
    assert report.rewrite_harm_rate == 0.5
    assert report.mean_retrieval_count == pytest.approx(9 / 7)
    assert report.mean_rewrite_count == pytest.approx(2 / 7)
    assert report.duration_mean_ms == 4.0
    assert report.duration_p50_ms == 4.0
    assert report.duration_p95_ms == 7.0

    gain = next(result for result in report.cases if result.case_id == "gain")
    assert gain.rewrite_gain is True
    assert gain.retrieved_chunk_ids_by_round == [
        ["policy#other"],
        ["policy#b"],
    ]
    harm = next(result for result in report.cases if result.case_id == "harm")
    assert harm.rewrite_harm is True
    false_positive = next(
        result
        for result in report.cases
        if result.case_id == "no-answer-accepted"
    )
    assert false_positive.excluded_chunks_selected == ["policy#dangerous"]
    assert false_positive.result_reason == "固定评估结果。"
    assert false_positive.error_code is None
    assert false_positive.trace[0].assessment is not None
    assert false_positive.trace[0].assessment.decision == "answer"
    assert false_positive.failure_reasons == [
        "no_answer_false_positive",
        "excluded_evidence_selected",
    ]

    assert [request.query for request in retriever.requests] == [
        case.query for case in cases
    ]
    assert all(
        set(request.model_dump()) == {"query", "top_k", "as_of_date"}
        for request in retriever.requests
    )


def test_all_abstain_cannot_game_the_fixed_v2_4_dataset() -> None:
    cases = load_policy_retrieval_cases(CASES_PATH)
    retriever = AlwaysAbstainRetriever()

    report = evaluate_agentic_policy_retrieval(retriever, cases)

    assert report.total_cases == 24
    assert report.answerable_cases == 20
    assert report.unanswerable_cases == 4
    assert report.no_answer_rejection_rate == 1.0
    assert report.no_answer_false_positive_rate == 0.0
    assert report.answerable_acceptance_rate == 0.0
    assert report.answerable_false_rejection_rate == 1.0
    assert report.outcome_accuracy == pytest.approx(4 / 24)
    assert len(retriever.requests) == 24


def test_evaluation_rejects_an_empty_dataset() -> None:
    with pytest.raises(ValueError, match="requires cases"):
        evaluate_agentic_policy_retrieval(AlwaysAbstainRetriever(), [])
