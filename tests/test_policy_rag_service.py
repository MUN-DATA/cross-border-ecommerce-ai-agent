from datetime import date
from unittest.mock import Mock

from app.rag.policy_answering import (
    PolicyRAGRequest,
    PolicyRAGService,
)
from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.vector_index import PolicySearchMatch
from app.tools.policy_search import PolicySearchTool
from app.tools.registry import ToolRegistry


class FixedPolicyBackend:
    def __init__(self, matches: list[PolicySearchMatch]) -> None:
        self._matches = matches

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        return [
            match
            for match in self._matches
            if match.score >= min_score
        ][:top_k]


def build_registry(score: float = 0.9) -> ToolRegistry:
    match = PolicySearchMatch(
        chunk=PolicyChunk(
            chunk_id="policy#quality",
            document_id="policy",
            title="售后政策",
            section="商品质量问题",
            content="商品破损时可以申请退款。",
            source="test-policy",
            platform="test-marketplace",
            policy_version="1.0",
            effective_from=date(2026, 1, 1),
        ),
        score=score,
    )
    registry = ToolRegistry()
    registry.register(PolicySearchTool(FixedPolicyBackend([match])))
    return registry


def test_policy_rag_service_returns_grounded_answer_and_citation() -> None:
    generation_provider = Mock()
    generation_provider.generate.return_value = (
        "商品破损时可以申请退款。[policy#quality]"
    )
    service = PolicyRAGService(
        build_registry(),
        generation_provider,
    )

    result = service.answer(
        PolicyRAGRequest(
            query="商品破损了怎么办？",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "success"
    assert result.answer is not None
    assert result.citations[0].chunk_id == "policy#quality"


def test_policy_rag_service_skips_generation_without_evidence() -> None:
    generation_provider = Mock()
    service = PolicyRAGService(
        build_registry(score=0.4),
        generation_provider,
    )

    result = service.answer(
        PolicyRAGRequest(
            query="平台佣金比例是多少？",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "no_evidence"
    assert result.error_code == "policy_evidence_not_found"
    generation_provider.generate.assert_not_called()


def test_policy_rag_service_normalizes_generation_error() -> None:
    generation_provider = Mock()
    generation_provider.generate.side_effect = RuntimeError("model unavailable")
    service = PolicyRAGService(
        build_registry(),
        generation_provider,
    )

    result = service.answer(
        PolicyRAGRequest(
            query="商品破损了怎么办？",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "generation_unavailable"
    assert result.retryable is True


def test_policy_rag_service_rejects_fabricated_citation() -> None:
    generation_provider = Mock()
    generation_provider.generate.return_value = (
        "商品可以直接退款。[policy#invented]"
    )
    service = PolicyRAGService(
        build_registry(),
        generation_provider,
    )

    result = service.answer(
        PolicyRAGRequest(
            query="商品破损了怎么办？",
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "invalid_citation"
    assert result.citations == []
