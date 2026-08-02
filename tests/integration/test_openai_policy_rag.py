"""Real OpenAI generation integration test for the fixed policy RAG flow."""

import os

import pytest


if os.getenv("RUN_OPENAI_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_OPENAI_INTEGRATION=1 to run real OpenAI tests.",
        allow_module_level=True,
    )


from app.main import policy_rag_service  # noqa: E402
from app.rag.policy_answering import PolicyRAGRequest  # noqa: E402


def test_real_openai_policy_rag_returns_grounded_citation() -> None:
    if not os.getenv("OPENAI_API_KEY"):
        pytest.fail("OPENAI_API_KEY is required for real OpenAI tests.")

    result = policy_rag_service.answer(
        PolicyRAGRequest(
            query="收到的商品破损了，应该如何申请售后？",
            top_k=1,
        )
    )

    assert result.status == "success"
    assert result.answer is not None
    assert result.citations
    assert result.citations[0].chunk_id == (
        "marketplace-after-sales-v1#quality-defect"
    )
