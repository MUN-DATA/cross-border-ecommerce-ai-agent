from pathlib import Path

from fastembed import TextEmbedding


DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"


class FastEmbedProvider:
    """Generate local text embeddings through one configured FastEmbed model."""

    def __init__(
        self,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        cache_dir: Path | None = None,
    ) -> None:
        self._model = TextEmbedding(
            model_name=model_name,
            cache_dir=str(cache_dir) if cache_dir is not None else None,
        )

    def embed(self, text: str) -> list[float]:
        """Return one vector that satisfies the project's embedding protocol."""

        # 删除空白文本
        if not text.strip():
            raise ValueError("Embedding text must not be empty.")

        embeddings = list(self._model.embed([text]))
        if len(embeddings) != 1:
            raise RuntimeError("Embedding model must return exactly one vector.")

        return embeddings[0].astype(float).tolist()
        # FastEmbed NumPy数组→ astype(float)/把数组中的数字转换成普通浮点数类型  → tolist()把NumPy数组转换成普通py列表  → Python list[float]
