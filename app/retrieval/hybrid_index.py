from datetime import date

from app.retrieval.bm25_index import InMemoryBM25PolicyIndex
from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.vector_index import (
    EmbeddingProvider,
    InMemoryPolicyIndex,
    PolicySearchMatch,
)


class HybridPolicyIndex:
    """Fuse vector and BM25 candidate ranks with normalized RRF."""

    def __init__(
        self,
        chunks: list[PolicyChunk],
        embedding_provider: EmbeddingProvider,
        candidate_k: int = 10,
        rrf_k: int = 60,
    ) -> None:
        if candidate_k <= 0:
            raise ValueError("candidate_k must be greater than zero.")
        if rrf_k <= 0:
            raise ValueError("rrf_k must be greater than zero.")
        self._candidate_k = candidate_k
        self._rrf_k = rrf_k
        self._vector_index = InMemoryPolicyIndex(chunks, embedding_provider)
        self._bm25_index = InMemoryBM25PolicyIndex(chunks)

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Return Top-K candidates ordered by normalized RRF score."""

        if top_k <= 0:
            raise ValueError("top_k must be greater than zero.")
        if not -1.0 <= min_score <= 1.0:
            raise ValueError("min_score must be between -1 and 1.")

        candidate_k = max(top_k, self._candidate_k)
        vector_matches = self._vector_index.search(
            query=query,
            top_k=candidate_k,
            min_score=-1.0,
            as_of_date=as_of_date,
        )
        bm25_matches = self._bm25_index.search(
            query=query,
            top_k=candidate_k,
            as_of_date=as_of_date,
        )

        chunks_by_id = {
            match.chunk.chunk_id: match.chunk
            for match in [*vector_matches, *bm25_matches]
        }
        scores: dict[str, float] = {}
        for matches in (vector_matches, bm25_matches):
            for rank, match in enumerate(matches, start=1):
                scores[match.chunk.chunk_id] = scores.get(
                    match.chunk.chunk_id,
                    0.0,
                ) + 1.0 / (self._rrf_k + rank)

        maximum_two_channel_score = 2.0 / (self._rrf_k + 1)
        fused_matches = [
            PolicySearchMatch(
                chunk=chunks_by_id[chunk_id],
                score=min(1.0, score / maximum_two_channel_score),
            )
            for chunk_id, score in scores.items()
        ]
        fused_matches.sort(
            key=lambda match: (-match.score, match.chunk.chunk_id)
        )
        return [
            match for match in fused_matches if match.score >= min_score
        ][:top_k]
