"""Real OpenAI, PostgreSQL, and policy-retrieval Agent integration test."""

import os

import pytest
from sqlalchemy import text


if os.getenv("RUN_AGENT_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_AGENT_INTEGRATION=1 to run the real Agent test.",
        allow_module_level=True,
    )


from app.agent.contracts import AgentRequest, AgentRunStatus  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import agent_runtime  # noqa: E402


def test_real_agent_uses_sql_and_rag_with_policy_citation() -> None:
    if not os.getenv("OPENAI_API_KEY"):
        pytest.fail("OPENAI_API_KEY is required for the real Agent test.")

    state = None
    try:
        state = agent_runtime.run(
            AgentRequest(
                query=(
                    "请先分析商品2的经营风险，再检索“商品质量问题如何申请退款”"
                    "的政策依据，最后给出简短运营建议。"
                )
            )
        )

        assert state.status == AgentRunStatus.COMPLETED
        assert state.persistence_status == "persisted"
        assert [
            observation.tool_name
            for observation in state.observations
        ] == ["get_product_risk", "search_policy"]
        assert state.final_answer is not None
        assert (
            "[marketplace-after-sales-v1#quality-defect]"
            in state.final_answer
        )
    finally:
        if state is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM agent_runs WHERE run_id = :run_id"),
                    {"run_id": state.run_id},
                )
