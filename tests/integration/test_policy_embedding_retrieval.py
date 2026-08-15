"""Real local-model integration tests for Chinese policy retrieval."""

import os

import pytest


if os.getenv("RUN_EMBEDDING_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_EMBEDDING_INTEGRATION=1 to run real embedding tests.",
        allow_module_level=True,
    )


from app.main import tool_registry  # noqa: E402


@pytest.mark.parametrize(
    ("query", "expected_section"),
    [
        ("收到的产品坏了不能正常使用怎么办？", "商品质量问题"),
        ("包裹过了承诺日期还没有送到怎么办？", "物流延迟"),
        ("我自己弄坏的商品还能无理由退货吗？", "不支持无理由退货的情况"),
    ],
)
def test_real_chinese_embedding_returns_expected_policy_section(
    query: str,
    expected_section: str,
) -> None:
    result = tool_registry.invoke(
        "search_policy",
        {
            "query": query,
            "top_k": 1,
            "as_of_date": "2026-08-14",
        },
    )

    assert result.status == "success"
    assert len(result.matches) == 1
    assert result.matches[0].section == expected_section


def test_real_chinese_embedding_returns_no_results_without_evidence() -> None:
    result = tool_registry.invoke(
        "search_policy",
        {
            "query": "卖家应该如何修改商品标题？",
            "top_k": 1,
            "as_of_date": "2026-08-14",
        },
    )

    assert result.status == "no_results"
    assert result.matches == []
    assert result.error_code == "policy_evidence_not_found"
