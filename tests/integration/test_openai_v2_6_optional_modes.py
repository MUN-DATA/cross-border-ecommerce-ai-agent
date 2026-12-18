"""Paid smoke tests for the two V2-6 optional application modes."""

import os
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import text


if os.getenv("RUN_V2_6_PAID_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_V2_6_PAID_INTEGRATION=1 for paid V2-6 smoke tests.",
        allow_module_level=True,
    )


from app.agent.contracts import (  # noqa: E402
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentPersistenceStatus,
    PolicyRetrievalMode,
)
from app.database import engine  # noqa: E402
from app.main import agent_runtime  # noqa: E402


def test_real_agentic_policy_mode_reaches_bounded_tool_and_trace() -> None:
    _require_api_key()
    state = None
    try:
        state = agent_runtime.run(
            AgentRequest(
                query=(
                    "请只检索平台政策：签收后发现商品质量问题，申请售后需要"
                    "提供哪些证据？请给出政策引用。"
                ),
                as_of_date=date(2026, 8, 20),
                policy_retrieval_mode=PolicyRetrievalMode.AGENTIC,
            )
        )

        assert state.status == AgentRunStatus.COMPLETED
        assert state.persistence_status == AgentPersistenceStatus.PERSISTED
        assert [item.tool_name for item in state.observations] == [
            "search_policy_agentic"
        ]
        result = state.observations[0].result
        assert result["status"] == "sufficient"
        assert result["trace"]
        assert state.final_answer is not None
        assert any(
            f"[{item['chunk_id']}]" in state.final_answer
            for item in result["evidence"]
        )
    finally:
        _cleanup(state)


def test_real_safe_text_to_sql_mode_reaches_reader_and_dual_trace() -> None:
    _require_api_key()
    state = None
    try:
        state = agent_runtime.run(
            AgentRequest(
                query=(
                    "请使用安全Text-to-SQL按商品status统计product_count，"
                    "并按status升序返回。"
                ),
                as_of_date=date(2026, 8, 20),
                enable_safe_text_to_sql=True,
            )
        )

        assert state.status == AgentRunStatus.COMPLETED
        assert state.persistence_status == AgentPersistenceStatus.PERSISTED
        assert [item.tool_name for item in state.observations] == [
            "safe_text_to_sql"
        ]
        result = state.observations[0].result
        assert result["status"] == "success"
        assert result["persistence_status"] == "persisted"
        assert result["trace"]["execution_status"] == "success"
        assert state.final_answer is not None
        assert f"[{result['evidence_id']}]" in state.final_answer
    finally:
        _cleanup(state)


def _require_api_key() -> None:
    if not os.getenv("OPENAI_API_KEY"):
        pytest.fail("OPENAI_API_KEY is required for paid V2-6 smoke tests.")


def _cleanup(state: AgentRunState | None) -> None:
    if state is None:
        return
    trace_ids = {
        UUID(trace["trace_id"])
        for observation in state.observations
        if observation.tool_name == "safe_text_to_sql"
        if isinstance((trace := observation.result.get("trace")), dict)
        and trace.get("trace_id")
    }
    with engine.begin() as connection:
        for trace_id in trace_ids:
            connection.execute(
                text(
                    "DELETE FROM text_to_sql_traces "
                    "WHERE trace_id = :trace_id"
                ),
                {"trace_id": trace_id},
            )
        connection.execute(
            text("DELETE FROM agent_runs WHERE run_id = :run_id"),
            {"run_id": state.run_id},
        )
