from collections.abc import Callable
from datetime import date
from pathlib import Path
from threading import Lock

from app.retrieval.embeddings import FastEmbedProvider
from app.retrieval.policy_documents import (
    chunk_policy_document,
    load_policy_document,
)
from app.retrieval.vector_index import (
    EmbeddingProvider,
    InMemoryPolicyIndex,
    PolicySearchMatch,
)


DEFAULT_POLICY_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "policies"
    / "marketplace_after_sales_policy.json"
)


class LazyPolicySearchBackend:
    """Build and cache the policy index only when search is first requested."""

    def __init__(
        self,
        policy_path: Path = DEFAULT_POLICY_PATH,
        embedding_provider_factory: Callable[
            [], EmbeddingProvider
        ] = FastEmbedProvider,
    ) -> None:
        # 保存初始化配置
        self._policy_path = policy_path
        self._embedding_provider_factory = embedding_provider_factory
        # 缓存建立好的索引
        self._index: InMemoryPolicyIndex | None = None
        # 创建了一个线程锁，a请求第一次请求获得锁，初始化模型和索引。b请求等待a完成并释放锁，b请求发现索引已存在，他可以直接复用
        self._initialization_lock = Lock()

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Reuse one lazily initialized in-memory policy index."""

        return self._get_index().search(
            query=query,
            top_k=top_k,
            min_score=min_score,
            as_of_date=as_of_date,
        )

    def _get_index(self) -> InMemoryPolicyIndex:
        if self._index is not None:
            return self._index

        with self._initialization_lock:
            if self._index is None:
                document = load_policy_document(self._policy_path)
                chunks = chunk_policy_document(document)
                embedding_provider = self._embedding_provider_factory()
                self._index = InMemoryPolicyIndex(
                    chunks,
                    embedding_provider,
                )

        return self._index
