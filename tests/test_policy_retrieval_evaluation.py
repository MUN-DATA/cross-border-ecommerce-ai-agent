from datetime import date
from math import log2
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.evaluation.policy_retrieval import (
    PolicyRetrievalCase,
    evaluate_policy_retrieval,
    load_policy_retrieval_cases,
)
from app.retrieval.policy_documents import (
    PolicyChunk,
    chunk_policy_documents,
    load_policy_documents,
)
from app.retrieval.vector_index import PolicySearchMatch


PROJECT_ROOT = Path(__file__).parents[1]
CASES_PATH = (
    PROJECT_ROOT / "data" / "evaluation" / "policy_retrieval_cases_v2_4.json"
)
CORPUS_PATH = PROJECT_ROOT / "data" / "policies" / "v2_4"


def build_match(chunk_id: str, score: float) -> PolicySearchMatch:
    return PolicySearchMatch(
        chunk=PolicyChunk(
            chunk_id=chunk_id,
            document_id=chunk_id.split("#", maxsplit=1)[0],
            title="政策",
            section="章节",
            content="测试政策内容。",
            source="test",
            platform="test-marketplace",
            policy_version="1.0",
            effective_from=date(2026, 1, 1),
        ),
        score=score,
    )


class FixedEvaluationBackend:
    def __init__(self) -> None:
        self._matches = {
            "answerable-multi": [
                build_match("policy#excluded", 0.95),
                build_match("policy#expected-1", 0.90),
                build_match("policy#expected-2", 0.80),
            ],
            "answerable-single": [
                build_match("policy#expected-1", 0.70),
                build_match("policy#other", 0.65),
            ],
            "unanswerable-high": [build_match("policy#other", 0.70)],
            "unanswerable-low": [build_match("policy#other", 0.40)],
        }

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        return [
            match for match in self._matches[query] if match.score >= min_score
        ][:top_k]


def build_case(
    case_id: str,
    query: str,
    expected_chunk_ids: list[str],
    excluded_chunk_ids: list[str] | None = None,
) -> PolicyRetrievalCase:
    return PolicyRetrievalCase(
        case_id=case_id,
        query=query,
        query_types=["test"],
        as_of_date=date(2026, 8, 14),
        answerable=bool(expected_chunk_ids),
        expected_chunk_ids=expected_chunk_ids,
        excluded_chunk_ids=excluded_chunk_ids or [],
        expected_tool_status=(
            "success" if expected_chunk_ids else "no_results"
        ),
    )


def test_evaluate_policy_retrieval_reports_ranking_and_abstention() -> None:
    cases = [
        build_case(
            "multi",
            "answerable-multi",
            ["policy#expected-1", "policy#expected-2"],
            ["policy#excluded"],
        ),
        build_case("single", "answerable-single", ["policy#expected-1"]),
        build_case("no-answer-high", "unanswerable-high", []),
        build_case("no-answer-low", "unanswerable-low", []),
    ]

    report = evaluate_policy_retrieval(
        FixedEvaluationBackend(),
        cases,
        top_k_values=(1, 3),
        threshold_min_score=0.64,
    )

    expected_multi_ndcg_at_3 = (
        1 / log2(3) + 1 / log2(4)
    ) / (1 / log2(2) + 1 / log2(3))
    assert report.total_cases == 4
    assert report.answerable_cases == 2
    assert report.unanswerable_cases == 2
    assert report.recall_at_k == {"1": 0.5, "3": 1.0}
    assert report.mrr_at_k == pytest.approx(0.75)
    assert report.ndcg_at_k["1"] == pytest.approx(0.5)
    assert report.ndcg_at_k["3"] == pytest.approx(
        (expected_multi_ndcg_at_3 + 1.0) / 2
    )
    assert report.answerable_acceptance_rate == 1.0
    assert report.no_answer_rejection_rate == 0.5
    assert report.no_answer_false_positive_rate == 0.5
    assert report.threshold_outcome_accuracy == 0.75
    assert report.excluded_chunk_violation_rate == 0.25
    assert report.top_1_score_gap == pytest.approx(0.0)
    assert report.cold_start_latency_ms >= 0
    assert report.warm_latency_p95_ms is not None


def test_v2_4_dataset_references_valid_dated_policy_chunks() -> None:
    cases = load_policy_retrieval_cases(CASES_PATH)
    chunks = chunk_policy_documents(load_policy_documents(CORPUS_PATH))
    chunks_by_id = {chunk.chunk_id: chunk for chunk in chunks}

    assert len(chunks) == 24
    assert len(cases) == 24
    assert sum(case.answerable for case in cases) == 20
    assert sum(not case.answerable for case in cases) == 4
    assert {query_type for case in cases for query_type in case.query_types} >= {
        "keyword-collision",
        "synonym",
        "temporal",
        "version-conflict",
        "exception",
        "multi-evidence",
        "exact-identifier",
        "near-domain",
        "unanswerable",
    }
    for case in cases:
        referenced_ids = set(case.expected_chunk_ids + case.excluded_chunk_ids)
        assert referenced_ids <= set(chunks_by_id)
        for expected_chunk_id in case.expected_chunk_ids:
            assert chunks_by_id[expected_chunk_id].is_effective_on(
                case.as_of_date
            )


def test_policy_retrieval_case_rejects_conflicting_truth() -> None:
    with pytest.raises(ValidationError, match="must not overlap"):
        PolicyRetrievalCase(
            case_id="conflict",
            query="测试冲突真值",
            query_types=["test"],
            as_of_date=date(2026, 8, 14),
            answerable=True,
            expected_chunk_ids=["policy#same"],
            excluded_chunk_ids=["policy#same"],
            expected_tool_status="success",
        )
