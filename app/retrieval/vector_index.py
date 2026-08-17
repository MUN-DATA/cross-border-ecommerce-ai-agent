from datetime import date
from math import sqrt
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.retrieval.policy_documents import PolicyChunk

# Protocol 可以理解为一个接口约定，任何对象只要有 embed(text) 方法，并且返回 list[float]，就可以作为 EmbeddingProvider 使用。
class EmbeddingProvider(Protocol):
    """Convert text into a vector using one replaceable implementation."""

# 将文本转换为向量
    def embed(self, text: str) -> list[float]:
        """Return one embedding vector for the supplied text."""


class PolicySearchMatch(BaseModel):
    """One retrieved policy chunk and its bounded strategy score."""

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
                        f"{chunk.section}\n{chunk.content}" #将chunk的section和content拼接起来
                    )
                ),
            )
            for chunk in chunks #遍历所有chunk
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
        as_of_date: date | None = None,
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
            if as_of_date is None or chunk.is_effective_on(as_of_date)
        ]
        matches.sort(
            key=lambda match: (-match.score, match.chunk.chunk_id)
        )

        return [
            match
            for match in matches
            if match.score >= min_score
        ][:top_k]   #先过滤出符合条件的，再取前top_k个

    @staticmethod
    def _validated_vector(vector: list[float]) -> tuple[float, ...]:
        if not vector:
            raise ValueError("Embedding vector must not be empty.")
        if all(value == 0 for value in vector):
            raise ValueError("Embedding vector must not be all zeros.")

        return tuple(float(value) for value in vector)
    # tuple元祖不容易修改，更适合保存已经生成好的索引向量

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
    # 余弦相似度：点积除以两个向量模长的乘积。
