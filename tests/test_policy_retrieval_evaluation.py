from datetime import date

import pytest

from app.evaluation.policy_retrieval import (
    PolicyRetrievalCase,
    evaluate_policy_retrieval,
)
from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.vector_index import PolicySearchMatch


class FixedEvaluationBackend:
    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
    ) -> list[PolicySearchMatch]:
        chunk_id, score = {
            "answerable-hit": ("policy#expected", 0.9),
            "answerable-miss": ("policy#other", 0.7),
            "unanswerable": ("policy#other", 0.4),
        }[query]
        return [
            PolicySearchMatch(
                chunk=PolicyChunk(
                    chunk_id=chunk_id,
                    document_id="policy",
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
        ][:top_k]


def test_evaluate_policy_retrieval_reports_recall_and_score_gap() -> None:
    cases = [
        PolicyRetrievalCase(
            case_id="hit",
            query="answerable-hit",
            answerable=True,
            expected_chunk_ids=["policy#expected"],
        ),
        PolicyRetrievalCase(
            case_id="miss",
            query="answerable-miss",
            answerable=True,
            expected_chunk_ids=["policy#expected"],
        ),
        PolicyRetrievalCase(
            case_id="no-answer",
            query="unanswerable",
            answerable=False,
        ),
    ]

    report = evaluate_policy_retrieval(
        FixedEvaluationBackend(),
        cases,
        top_k=1,
    )

    assert report.total_cases == 3
    assert report.answerable_hits == 1
    assert report.recall_at_k == 0.5
    assert report.minimum_answerable_top_1_score == 0.7
    assert report.maximum_unanswerable_top_1_score == 0.4
    assert report.top_1_score_gap == pytest.approx(0.3)
