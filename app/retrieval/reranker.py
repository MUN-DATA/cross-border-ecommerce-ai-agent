from collections.abc import Iterable
from math import isfinite
from typing import Protocol


DEFAULT_RERANKER_MODEL = "BAAI/bge-reranker-base"


class PolicyReranker(Protocol):
    """Score query-document pairs for second-stage candidate ordering."""

    def score(self, query: str, documents: list[str]) -> list[float]:
        """Return one raw relevance score for every document."""


class FastEmbedCrossEncoderReranker:
    """Run one local ONNX cross-encoder through FastEmbed."""

    def __init__(
        self,
        model_name: str = DEFAULT_RERANKER_MODEL,
        cache_dir: str | None = None,
    ) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._model = TextCrossEncoder(
            model_name=model_name,
            cache_dir=cache_dir,
        )

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not query.strip():
            raise ValueError("Reranker query must not be empty.")
        if not documents:
            return []

        raw_scores = self._validated_scores(
            self._model.rerank(query, documents),
            expected_count=len(documents),
        )
        return raw_scores

    @staticmethod
    def _validated_scores(
        scores: Iterable[float],
        expected_count: int,
    ) -> list[float]:
        normalized = [float(score) for score in scores]
        if len(normalized) != expected_count:
            raise ValueError(
                "Reranker must return exactly one score per document."
            )
        if any(not isfinite(score) for score in normalized):
            raise ValueError("Reranker scores must be finite numbers.")
        return normalized
