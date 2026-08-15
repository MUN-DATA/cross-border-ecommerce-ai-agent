from datetime import date
from unittest.mock import Mock

from app.retrieval.policy_backend import (
    DEFAULT_POLICY_PATH,
    LazyPolicySearchBackend,
)


class KeywordEmbeddingProvider:
    """Return deterministic vectors for lazy-initialization testing."""

    def embed(self, text: str) -> list[float]:
        if "物流" in text or "包裹" in text:
            return [0.0, 1.0]
        return [1.0, 0.0]


def test_lazy_policy_backend_builds_index_only_once() -> None:
    provider_factory = Mock(return_value=KeywordEmbeddingProvider())
    backend = LazyPolicySearchBackend(
        policy_path=DEFAULT_POLICY_PATH,
        embedding_provider_factory=provider_factory,
    )

    assert provider_factory.call_count == 0

    first_matches = backend.search(
        "包裹延迟了怎么办？",
        top_k=1,
        as_of_date=date(2026, 8, 14),
    )
    second_matches = backend.search(
        "包裹还没有送到",
        top_k=1,
        as_of_date=date(2026, 8, 14),
    )

    assert first_matches[0].chunk.section == "物流延迟"
    assert second_matches[0].chunk.section == "物流延迟"
    assert provider_factory.call_count == 1
