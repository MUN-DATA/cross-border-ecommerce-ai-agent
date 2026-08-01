from unittest.mock import Mock

import numpy as np
import pytest

import app.retrieval.embeddings as embedding_module
from app.retrieval.embeddings import FastEmbedProvider


def test_fastembed_provider_returns_plain_float_vector(monkeypatch) -> None:
    fake_model = Mock()
    fake_model.embed.return_value = iter(
        [np.array([0.25, -0.5], dtype=np.float32)]
    )
    monkeypatch.setattr(
        embedding_module,
        "TextEmbedding",
        lambda **_kwargs: fake_model,
    )
    provider = FastEmbedProvider()

    vector = provider.embed("商品破损如何退款？")

    assert vector == [0.25, -0.5]
    fake_model.embed.assert_called_once_with(["商品破损如何退款？"])


def test_fastembed_provider_rejects_empty_text(monkeypatch) -> None:
    fake_model = Mock()
    monkeypatch.setattr(
        embedding_module,
        "TextEmbedding",
        lambda **_kwargs: fake_model,
    )
    provider = FastEmbedProvider()

    with pytest.raises(ValueError, match="Embedding text must not be empty"):
        provider.embed("   ")

    fake_model.embed.assert_not_called()
