from datetime import date

import pytest

from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.vector_index import InMemoryPolicyIndex


class FakeEmbeddingProvider:
    """Return fixed vectors so retrieval tests are deterministic."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    def embed(self, text: str) -> list[float]:
        return self._vectors[text]


def build_chunks() -> list[PolicyChunk]:
    return [
        PolicyChunk(
            chunk_id="policy-v1#quality",
            document_id="policy-v1",
            title="售后政策",
            section="商品质量问题",
            content="商品破损时可以申请退款。",
            source="test-policy",
            platform="test-marketplace",
            policy_version="1.0",
            effective_from=date(2026, 1, 1),
        ),
        PolicyChunk(
            chunk_id="policy-v1#logistics",
            document_id="policy-v1",
            title="售后政策",
            section="物流延迟",
            content="包裹丢失后可以申请退款。",
            source="test-policy",
            platform="test-marketplace",
            policy_version="1.0",
            effective_from=date(2026, 1, 1),
        ),
        PolicyChunk(
            chunk_id="policy-v1#exclusions",
            document_id="policy-v1",
            title="售后政策",
            section="不支持无理由退货",
            content="人为损坏不适用无理由退货。",
            source="test-policy",
            platform="test-marketplace",
            policy_version="0.9",
            effective_from=date(2025, 1, 1),
            effective_to=date(2025, 12, 31),
        ),
    ]


def build_index() -> InMemoryPolicyIndex:
    vectors = {
        "商品质量问题\n商品破损时可以申请退款。": [1.0, 0.0],
        "物流延迟\n包裹丢失后可以申请退款。": [0.0, 1.0],
        "不支持无理由退货\n人为损坏不适用无理由退货。": [-1.0, 0.0],
        "破损商品如何退款？": [1.0, 0.0],
        "没有明显对应条款的问题": [1.0, 1.0],
    }
    return InMemoryPolicyIndex(
        build_chunks(),
        FakeEmbeddingProvider(vectors),
    )


def test_search_returns_most_similar_policy_chunk() -> None:
    index = build_index()

    matches = index.search(
        "破损商品如何退款？",
        top_k=2,
        min_score=0.1,
        as_of_date=date(2026, 8, 14),
    )

    assert len(matches) == 1
    assert matches[0].chunk.chunk_id == "policy-v1#quality"
    assert matches[0].score == pytest.approx(1.0)


def test_search_returns_empty_when_no_chunk_reaches_minimum_score() -> None:
    index = build_index()

    matches = index.search(
        "没有明显对应条款的问题",
        top_k=3,
        min_score=0.9,
        as_of_date=date(2026, 8, 14),
    )

    assert matches == []


def test_search_rejects_invalid_top_k() -> None:
    index = build_index()

    with pytest.raises(ValueError, match="top_k must be greater than zero"):
        index.search(
            "破损商品如何退款？",
            top_k=0,
            as_of_date=date(2026, 8, 14),
        )


def test_search_excludes_policy_that_is_not_effective_on_analysis_date() -> None:
    index = build_index()

    matches = index.search(
        "破损商品如何退款？",
        top_k=3,
        min_score=-1.0,
        as_of_date=date(2026, 8, 14),
    )

    assert "policy-v1#exclusions" not in {
        match.chunk.chunk_id for match in matches
    }
