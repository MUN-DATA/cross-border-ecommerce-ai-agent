from datetime import date

import pytest

from app.retrieval.bm25_index import (
    InMemoryBM25PolicyIndex,
    tokenize_policy_text,
)
from app.retrieval.policy_documents import PolicyChunk


def build_chunk(
    chunk_id: str,
    section: str,
    content: str,
    *,
    effective_from: date = date(2026, 1, 1),
    effective_to: date | None = None,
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
        effective_from=effective_from,
        effective_to=effective_to,
    )


def test_tokenizer_preserves_identifiers_and_builds_chinese_bigrams() -> None:
    assert tokenize_policy_text("SVC-24 退款到账") == [
        "svc-24",
        "退款",
        "款到",
        "到账",
    ]


def test_bm25_prioritizes_exact_policy_identifier() -> None:
    index = InMemoryBM25PolicyIndex(
        [
            build_chunk(
                "seller#response",
                "商家响应时限 SVC-24",
                "商家收到SVC-24通知后应在二十四小时内响应。",
            ),
            build_chunk(
                "quality#review",
                "质量申请审核时限",
                "平台通常在三个工作日内完成质量审核。",
            ),
        ]
    )

    matches = index.search(
        "SVC-24要求商家多久响应？",
        top_k=2,
        as_of_date=date(2026, 8, 14),
    )

    assert matches[0].chunk.chunk_id == "seller#response"
    assert matches[0].score > 0


def test_bm25_excludes_policy_outside_effective_period() -> None:
    index = InMemoryBM25PolicyIndex(
        [
            build_chunk(
                "policy-v1#refund",
                "退款期限",
                "历史规则允许十五日内申请退款。",
                effective_from=date(2025, 1, 1),
                effective_to=date(2025, 12, 31),
            ),
            build_chunk(
                "policy-v2#refund",
                "退款期限",
                "当前规则允许七日内申请退款。",
            ),
        ]
    )

    matches = index.search(
        "当前退款期限",
        top_k=2,
        as_of_date=date(2026, 8, 14),
    )

    assert [match.chunk.chunk_id for match in matches] == [
        "policy-v2#refund"
    ]


def test_bm25_rejects_chunk_without_searchable_text() -> None:
    with pytest.raises(ValueError, match="searchable BM25 text"):
        InMemoryBM25PolicyIndex(
            [build_chunk("policy#empty", "---", "！！！")]
        )
