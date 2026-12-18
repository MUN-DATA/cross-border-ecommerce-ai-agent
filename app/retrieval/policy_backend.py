from collections.abc import Callable
from datetime import date
from pathlib import Path
from threading import Lock

from app.retrieval.embeddings import FastEmbedProvider
from app.retrieval.hybrid_index import HybridPolicyIndex
from app.retrieval.policy_documents import (
    chunk_policy_documents,
    load_policy_documents,
)
from app.retrieval.reranked_index import (
    DEFAULT_RERANK_TOP_N,
    RerankedPolicyIndex,
)
from app.retrieval.reranker import (
    FastEmbedCrossEncoderReranker,
    PolicyReranker,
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
                documents = load_policy_documents(self._policy_path)
                chunks = chunk_policy_documents(documents)
                embedding_provider = self._embedding_provider_factory()
                self._index = InMemoryPolicyIndex(
                    chunks,
                    embedding_provider,
                )

        return self._index


class LazyHybridPolicySearchBackend:
    """Build and cache one BM25 + Vector + RRF policy index lazily."""

    def __init__(
        self,
        policy_path: Path = DEFAULT_POLICY_PATH,
        embedding_provider_factory: Callable[
            [], EmbeddingProvider
        ] = FastEmbedProvider,
        candidate_k: int = 10,
        rrf_k: int = 60,
    ) -> None:
        self._policy_path = policy_path
        self._embedding_provider_factory = embedding_provider_factory
        self._candidate_k = candidate_k
        self._rrf_k = rrf_k
        self._index: HybridPolicyIndex | None = None
        self._initialization_lock = Lock()

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Reuse one lazily initialized hybrid policy index."""

        return self._get_index().search(
            query=query,
            top_k=top_k,
            min_score=min_score,
            as_of_date=as_of_date,
        )

    def _get_index(self) -> HybridPolicyIndex:
        if self._index is not None:
            return self._index

        with self._initialization_lock:
            if self._index is None:
                documents = load_policy_documents(self._policy_path)
                chunks = chunk_policy_documents(documents)
                self._index = HybridPolicyIndex(
                    chunks,
                    self._embedding_provider_factory(),
                    candidate_k=self._candidate_k,
                    rrf_k=self._rrf_k,
                )
        return self._index


class LazyRerankedHybridPolicySearchBackend:
    """Build and cache Hybrid + Cross-Encoder policy retrieval lazily."""

    def __init__(
        self,
        policy_path: Path = DEFAULT_POLICY_PATH,
        embedding_provider_factory: Callable[
            [], EmbeddingProvider
        ] = FastEmbedProvider,
        reranker_factory: Callable[
            [], PolicyReranker
        ] = FastEmbedCrossEncoderReranker,
        candidate_k: int = 10,
        rrf_k: int = 60,
        rerank_top_n: int = DEFAULT_RERANK_TOP_N,
    ) -> None:
        self._policy_path = policy_path
        self._embedding_provider_factory = embedding_provider_factory
        self._reranker_factory = reranker_factory
        self._candidate_k = candidate_k
        self._rrf_k = rrf_k
        self._rerank_top_n = rerank_top_n
        self._index: RerankedPolicyIndex | None = None
        self._initialization_lock = Lock()

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Reuse one lazily initialized reranked hybrid index."""

        return self._get_index().search(
            query=query,
            top_k=top_k,
            min_score=min_score,
            as_of_date=as_of_date,
        )

    def _get_index(self) -> RerankedPolicyIndex:
        if self._index is not None:
            return self._index

        with self._initialization_lock:
            if self._index is None:
                documents = load_policy_documents(self._policy_path)
                chunks = chunk_policy_documents(documents)
                hybrid_index = HybridPolicyIndex(
                    chunks,
                    self._embedding_provider_factory(),
                    candidate_k=self._candidate_k,
                    rrf_k=self._rrf_k,
                )
                self._index = RerankedPolicyIndex(
                    hybrid_index,
                    self._reranker_factory(),
                    rerank_top_n=self._rerank_top_n,
                )
        return self._index
