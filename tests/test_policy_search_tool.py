from datetime import date
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.vector_index import PolicySearchMatch
from app.tools.policy_search import PolicySearchTool


def build_match() -> PolicySearchMatch:
    return PolicySearchMatch(
        chunk=PolicyChunk(
            chunk_id="policy-v1#quality",
            document_id="policy-v1",
            title="售后政策",
            section="商品质量问题",
            content="商品破损时可以申请退款。",
            source="test-policy",
            platform="test-marketplace",
            policy_version="1.0",
            effective_from=date(2026, 1, 1),
        ),
        score=0.92,
    )


def test_policy_search_tool_returns_citable_evidence() -> None:
    search_backend = Mock()
    search_backend.search.return_value = [build_match()]
    tool = PolicySearchTool(search_backend, min_score=0.5)

    result = tool.invoke(
        {
            "query": "收到的商品坏了怎么办？",
            "top_k": 2,
            "as_of_date": "2026-08-14",
        }
    )

    assert result.status == "success"
    assert len(result.matches) == 1
    assert result.matches[0].chunk_id == "policy-v1#quality"
    assert result.matches[0].section == "商品质量问题"
    assert result.matches[0].source == "test-policy"
    assert result.matches[0].score == pytest.approx(0.92)
    assert result.matches[0].policy_version == "1.0"
    search_backend.search.assert_called_once_with(
        query="收到的商品坏了怎么办？",
        top_k=2,
        min_score=0.5,
        as_of_date=date(2026, 8, 14),
    )


def test_policy_search_tool_returns_no_results() -> None:
    search_backend = Mock()
    search_backend.search.return_value = []
    tool = PolicySearchTool(search_backend)

    result = tool.invoke(
        {"query": "这个问题没有政策依据", "as_of_date": "2026-08-14"}
    )

    assert result.status == "no_results"
    assert result.matches == []
    assert result.error_code == "policy_evidence_not_found"
    assert result.retryable is False


def test_policy_search_tool_normalizes_retrieval_error() -> None:
    search_backend = Mock()
    search_backend.search.side_effect = RuntimeError("model unavailable")
    tool = PolicySearchTool(search_backend)

    result = tool.invoke(
        {"query": "商品破损如何处理？", "as_of_date": "2026-08-14"}
    )

    assert result.status == "error"
    assert result.matches == []
    assert result.error_code == "retrieval_unavailable"
    assert result.retryable is True


def test_policy_search_tool_rejects_invalid_arguments() -> None:
    search_backend = Mock()
    tool = PolicySearchTool(search_backend)

    with pytest.raises(ValidationError):
        tool.invoke(
            {
                "query": "商品破损如何处理？",
                "top_k": 0,
                "sql": "SELECT * FROM policies",
                "as_of_date": "2026-08-14",
            }
        )

    search_backend.search.assert_not_called()


def test_policy_search_tool_rejects_blank_query() -> None:
    search_backend = Mock()
    tool = PolicySearchTool(search_backend)

    with pytest.raises(ValidationError):
        tool.invoke({"query": "   ", "as_of_date": "2026-08-14"})

    search_backend.search.assert_not_called()
