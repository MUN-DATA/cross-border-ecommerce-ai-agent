from math import sqrt
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.retrieval.policy_documents import PolicyChunk


class EmbeddingProvider(Protocol):
    """Convert text into a vector using one replaceable implementation."""

# 将文本转换为向量
    def embed(self, text: str) -> list[float]:
        """Return one embedding vector for the supplied text."""


class PolicySearchMatch(BaseModel):
    """One retrieved policy chunk and its similarity score."""

    model_config = ConfigDict(extra="forbid")

    chunk: PolicyChunk
    score: float = Field(ge=-1.0, le=1.0)


class InMemoryPolicyIndex:
    """Small vector index used to teach and verify retrieval mechanics."""

    def __init__(
        self,
        chunks: list[PolicyChunk],
        embedding_provider: EmbeddingProvider,
    ) -> None:
        if not chunks:
            raise ValueError("At least one policy chunk is required.")

        self._embedding_provider = embedding_provider
        self._entries = [
            (
                chunk,
                self._validated_vector(
                    embedding_provider.embed(
                        f"{chunk.section}\n{chunk.content}"
                    )
                ),
            )
            for chunk in chunks
        ]

        dimensions = {len(vector) for _, vector in self._entries}
        if len(dimensions) != 1:
            raise ValueError("All embedding vectors must have the same size.")

        self._vector_size = dimensions.pop()

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
    ) -> list[PolicySearchMatch]:
        """Return the most similar chunks above the requested score."""

        if not query.strip():
            raise ValueError("Search query must not be empty.")
        if top_k <= 0:
            raise ValueError("top_k must be greater than zero.")
        if not -1.0 <= min_score <= 1.0:
            raise ValueError("min_score must be between -1 and 1.")

        query_vector = self._validated_vector(
            self._embedding_provider.embed(query)
        )
        if len(query_vector) != self._vector_size:
            raise ValueError(
                "Query and policy embedding vectors must have the same size."
            )

        matches = [
            PolicySearchMatch(
                chunk=chunk,
                score=self._cosine_similarity(query_vector, vector),
            )
            for chunk, vector in self._entries
        ]
        matches.sort(
            key=lambda match: (-match.score, match.chunk.chunk_id)
        )

        return [
            match
            for match in matches
            if match.score >= min_score
        ][:top_k]

    @staticmethod
    def _validated_vector(vector: list[float]) -> tuple[float, ...]:
        if not vector:
            raise ValueError("Embedding vector must not be empty.")
        if all(value == 0 for value in vector):
            raise ValueError("Embedding vector must not be all zeros.")

        return tuple(float(value) for value in vector)

    @staticmethod
    def _cosine_similarity(
        left: tuple[float, ...],
        right: tuple[float, ...],
    ) -> float:
        dot_product = sum(
            left_value * right_value
            for left_value, right_value in zip(left, right, strict=True)
        )
        left_length = sqrt(sum(value * value for value in left))
        right_length = sqrt(sum(value * value for value in right))
        similarity = dot_product / (left_length * right_length)
        return max(-1.0, min(1.0, similarity))
