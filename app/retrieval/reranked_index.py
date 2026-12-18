from datetime import date
from math import exp
from typing import Protocol

from app.retrieval.reranker import PolicyReranker
from app.retrieval.vector_index import PolicySearchMatch


DEFAULT_RERANK_TOP_N = 6


class CandidateSearchIndex(Protocol):
    """Return first-stage candidates before cross-encoder reranking."""

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Return candidates ordered by a first-stage strategy."""


class RerankedPolicyIndex:
    """Rerank first-stage policy candidates before final Top-K truncation."""

    def __init__(
        self,
        candidate_index: CandidateSearchIndex,
        reranker: PolicyReranker,
        rerank_top_n: int = DEFAULT_RERANK_TOP_N,
    ) -> None:
        if rerank_top_n <= 0:
            raise ValueError("rerank_top_n must be greater than zero.")
        self._candidate_index = candidate_index
        self._reranker = reranker
        self._rerank_top_n = rerank_top_n

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Return final Top-K ordered by normalized cross-encoder score."""

        if not query.strip():
            raise ValueError("Search query must not be empty.")
        if top_k <= 0:
            raise ValueError("top_k must be greater than zero.")
        if not -1.0 <= min_score <= 1.0:
            raise ValueError("min_score must be between -1 and 1.")

        candidate_count = max(top_k, self._rerank_top_n)
        candidates = self._candidate_index.search(
            query=query,
            top_k=candidate_count,
            min_score=-1.0,
            as_of_date=as_of_date,
        )
        if not candidates:
            return []

        documents = [
            f"{match.chunk.section}\n{match.chunk.content}"
            for match in candidates
        ]
        raw_scores = self._reranker.score(query, documents)
        if len(raw_scores) != len(candidates):
            raise ValueError(
                "Reranker must return exactly one score per candidate."
            )

        original_ranks = {
            match.chunk.chunk_id: rank
            for rank, match in enumerate(candidates, start=1)
        }
        reranked_matches = [
            PolicySearchMatch(
                chunk=match.chunk,
                score=_sigmoid(raw_score),
            )
            for match, raw_score in zip(
                candidates,
                raw_scores,
                strict=True,
            )
        ]
        reranked_matches.sort(
            key=lambda match: (
                -match.score,
                original_ranks[match.chunk.chunk_id],
                match.chunk.chunk_id,
            )
        )
        return [
            match
            for match in reranked_matches
            if match.score >= min_score
        ][:top_k]


def _sigmoid(value: float) -> float:
    """Map a raw logit monotonically to [0, 1] without overflow."""

    if value >= 0:
        return 1.0 / (1.0 + exp(-value))
    exponential = exp(value)
    return exponential / (1.0 + exponential)
