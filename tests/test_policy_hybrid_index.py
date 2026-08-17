from datetime import date

from app.retrieval.hybrid_index import HybridPolicyIndex
from app.retrieval.policy_documents import PolicyChunk


class FixedEmbeddingProvider:
    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    def embed(self, text: str) -> list[float]:
        return self._vectors[text]


def build_chunk(
    chunk_id: str,
    section: str,
    content: str,
) -> PolicyChunk:
    return PolicyChunk(
        chunk_id=chunk_id,
        document_id=chunk_id.split("#", maxsplit=1)[0],
        title="政策",
        section=section,
        content=content,
        source="test",
        platform="test-marketplace",
        policy_version="1.0",
        effective_from=date(2026, 1, 1),
    )


def test_rrf_promotes_exact_bm25_match_over_vector_only_match() -> None:
    wrong_chunk = build_chunk(
        "quality#review",
        "退款审核时限",
        "退款申请通常在三个工作日内完成审核。",
    )
    correct_chunk = build_chunk(
        "seller#response",
        "商家响应时限 SVC-24",
        "商家收到SVC-24通知后应在二十四小时内响应。",
    )
    query = "SVC-24要求商家多久响应？"
    provider = FixedEmbeddingProvider(
        {
            "退款审核时限\n退款申请通常在三个工作日内完成审核。": [
                1.0,
                0.0,
            ],
            "商家响应时限 SVC-24\n商家收到SVC-24通知后应在二十四小时内响应。": [
                0.9,
                0.1,
            ],
            query: [1.0, 0.0],
        }
    )
    index = HybridPolicyIndex(
        [wrong_chunk, correct_chunk],
        provider,
        candidate_k=2,
    )

    matches = index.search(
        query,
        top_k=2,
        min_score=-1.0,
        as_of_date=date(2026, 8, 14),
    )

    assert [match.chunk.chunk_id for match in matches] == [
        "seller#response",
        "quality#review",
    ]
    assert matches[0].score > matches[1].score


def test_normalized_rrf_threshold_requires_two_channel_agreement() -> None:
    wrong_chunk = build_chunk(
        "quality#review",
        "退款审核时限",
        "退款申请通常在三个工作日内完成审核。",
    )
    correct_chunk = build_chunk(
        "seller#response",
        "商家响应时限 SVC-24",
        "商家收到SVC-24通知后应在二十四小时内响应。",
    )
    query = "SVC-24要求商家多久响应？"
    index = HybridPolicyIndex(
        [wrong_chunk, correct_chunk],
        FixedEmbeddingProvider(
            {
                "退款审核时限\n退款申请通常在三个工作日内完成审核。": [
                    1.0,
                    0.0,
                ],
                "商家响应时限 SVC-24\n商家收到SVC-24通知后应在二十四小时内响应。": [
                    0.9,
                    0.1,
                ],
                query: [1.0, 0.0],
            }
        ),
        candidate_k=2,
    )

    matches = index.search(
        query,
        top_k=2,
        min_score=0.64,
        as_of_date=date(2026, 8, 14),
    )

    assert [match.chunk.chunk_id for match in matches] == [
        "seller#response"
    ]
