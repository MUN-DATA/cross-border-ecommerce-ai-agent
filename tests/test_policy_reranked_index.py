from datetime import date

import pytest

from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.reranked_index import (
    DEFAULT_RERANK_TOP_N,
    RerankedPolicyIndex,
)
from app.retrieval.reranker import FastEmbedCrossEncoderReranker
from app.retrieval.vector_index import PolicySearchMatch


class FixedCandidateIndex:
    def __init__(self, matches: list[PolicySearchMatch]) -> None:
        self.matches = matches
        self.requested_top_k: int | None = None

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        self.requested_top_k = top_k
        return self.matches[:top_k]


class FixedReranker:
    def __init__(self, scores: list[float]) -> None:
        self.scores = scores
        self.documents: list[str] = []

    def score(self, query: str, documents: list[str]) -> list[float]:
        self.documents = documents
        return self.scores


def build_match(
    chunk_id: str,
    section: str,
    content: str,
    score: float,
) -> PolicySearchMatch:
    chunk = PolicyChunk(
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
    return PolicySearchMatch(chunk=chunk, score=score)


def test_reranker_promotes_exception_before_final_top_k() -> None:
    general_rule = build_match(
        "return#eligibility",
        "一般条件",
        "商品完好时支持七日无理由退货。",
        0.95,
    )
    used_exception = build_match(
        "return#used",
        "使用痕迹例外",
        "使用后留下不可恢复痕迹时不支持无理由退货。",
        0.90,
    )
    candidate_index = FixedCandidateIndex([general_rule, used_exception])
    reranker = FixedReranker([-2.0, 3.0])
    index = RerankedPolicyIndex(
        candidate_index,
        reranker,
        rerank_top_n=10,
    )

    matches = index.search(
        "商品用过并留下痕迹还能无理由退货吗？",
        top_k=1,
        min_score=-1.0,
        as_of_date=date(2026, 8, 17),
    )

    assert candidate_index.requested_top_k == 10
    assert [match.chunk.chunk_id for match in matches] == ["return#used"]
    assert matches[0].score > 0.9
    assert reranker.documents == [
        "一般条件\n商品完好时支持七日无理由退货。",
        "使用痕迹例外\n使用后留下不可恢复痕迹时不支持无理由退货。",
    ]


def test_reranker_uses_first_stage_rank_to_break_score_ties() -> None:
    first = build_match("policy#first", "第一条", "第一条内容", 0.9)
    second = build_match("policy#second", "第二条", "第二条内容", 0.8)
    index = RerankedPolicyIndex(
        FixedCandidateIndex([first, second]),
        FixedReranker([1.0, 1.0]),
        rerank_top_n=2,
    )

    matches = index.search("问题", top_k=2, min_score=-1.0)

    assert [match.chunk.chunk_id for match in matches] == [
        "policy#first",
        "policy#second",
    ]


def test_reranker_default_uses_measured_six_candidate_budget() -> None:
    matches = [
        build_match(f"policy#{index}", f"第{index}条", "测试内容", 0.9)
        for index in range(10)
    ]
    candidate_index = FixedCandidateIndex(matches)
    reranker = FixedReranker([1.0] * DEFAULT_RERANK_TOP_N)
    index = RerankedPolicyIndex(candidate_index, reranker)

    index.search("问题", top_k=3, min_score=-1.0)

    assert DEFAULT_RERANK_TOP_N == 6
    assert candidate_index.requested_top_k == 6
    assert len(reranker.documents) == 6


def test_reranker_score_count_must_match_candidates() -> None:
    match = build_match("policy#only", "唯一条款", "唯一内容", 0.9)
    index = RerankedPolicyIndex(
        FixedCandidateIndex([match]),
        FixedReranker([]),
    )

    with pytest.raises(ValueError, match="exactly one score"):
        index.search("问题")


def test_fastembed_score_validation_rejects_non_finite_values() -> None:
    with pytest.raises(ValueError, match="finite"):
        FastEmbedCrossEncoderReranker._validated_scores(
            [float("nan")],
            expected_count=1,
        )
