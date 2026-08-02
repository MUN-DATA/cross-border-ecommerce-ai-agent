"""Real local-model integration tests for Chinese policy retrieval."""

import os
from pathlib import Path

import pytest


if os.getenv("RUN_EMBEDDING_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_EMBEDDING_INTEGRATION=1 to run real embedding tests.",
        allow_module_level=True,
    )


from app.retrieval.embeddings import FastEmbedProvider  # noqa: E402
from app.retrieval.policy_documents import (  # noqa: E402
    chunk_policy_document,
    load_policy_document,
)
from app.retrieval.vector_index import InMemoryPolicyIndex  # noqa: E402
from app.tools.policy_search import PolicySearchTool  # noqa: E402
from app.tools.registry import ToolRegistry  # noqa: E402


POLICY_PATH = (
    Path(__file__).parents[2]
    / "data"
    / "policies"
    / "marketplace_after_sales_policy.json"
)


@pytest.fixture(scope="module")
def real_policy_registry() -> ToolRegistry:
    document = load_policy_document(POLICY_PATH)
    chunks = chunk_policy_document(document)
    index = InMemoryPolicyIndex(chunks, FastEmbedProvider())
    registry = ToolRegistry()
    registry.register(PolicySearchTool(index))
    return registry


@pytest.mark.parametrize(
    ("query", "expected_section"),
    [
        ("收到的产品坏了不能正常使用怎么办？", "商品质量问题"),
        ("包裹过了承诺日期还没有送到怎么办？", "物流延迟"),
        ("我自己弄坏的商品还能无理由退货吗？", "不支持无理由退货的情况"),
    ],
)
def test_real_chinese_embedding_returns_expected_policy_section(
    real_policy_registry: ToolRegistry,
    query: str,
    expected_section: str,
) -> None:
    result = real_policy_registry.invoke(
        "search_policy",
        {
            "query": query,
            "top_k": 1,
        },
    )

    assert result.status == "success"
    assert len(result.matches) == 1
    assert result.matches[0].section == expected_section
