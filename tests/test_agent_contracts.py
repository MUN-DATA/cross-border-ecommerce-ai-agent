import pytest
from pydantic import ValidationError

from app.agent.contracts import (
    AgentFinalAnswer,
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentToolCall,
)


def test_agent_request_strips_query_whitespace() -> None:
    request = AgentRequest(query="  分析 SKU-001 的退款风险  ")

    assert request.query == "分析 SKU-001 的退款风险"
    assert request.policy_retrieval_mode == "standard"
    assert request.enable_safe_text_to_sql is False


def test_agent_request_accepts_explicit_agentic_policy_mode() -> None:
    request = AgentRequest(
        query="分析 SKU-001 的退款风险",
        policy_retrieval_mode="agentic",
    )

    assert request.policy_retrieval_mode == "agentic"


def test_agent_request_rejects_unknown_policy_mode() -> None:
    with pytest.raises(ValidationError):
        AgentRequest(
            query="分析 SKU-001 的退款风险",
            policy_retrieval_mode="unbounded",
        )


def test_agent_request_accepts_explicit_safe_text_to_sql_enablement() -> None:
    request = AgentRequest(
        query="执行长尾分析",
        enable_safe_text_to_sql=True,
    )

    assert request.enable_safe_text_to_sql is True


def test_agent_request_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        AgentRequest.model_validate(
            {
                "query": "分析 SKU-001 的退款风险",
                "untrusted_option": True,
            }
        )


def test_agent_request_rejects_future_analysis_date() -> None:
    with pytest.raises(ValidationError, match="must not be in the future"):
        AgentRequest(
            query="分析未来日期的风险",
            as_of_date="9999-12-31",
        )


def test_agent_tool_call_keeps_structured_arguments() -> None:
    decision = AgentToolCall(
        tool_name="get_product_risk",
        arguments={"product_id": 1},
    )

    assert decision.decision_type == "tool_call"
    assert decision.arguments == {"product_id": 1}


def test_agent_final_answer_rejects_empty_text() -> None:
    with pytest.raises(ValidationError):
        AgentFinalAnswer(answer="   ")


def test_agent_run_state_starts_received_with_isolated_defaults() -> None:
    request = AgentRequest(query="分析 SKU-001 的退款风险")
    first_state = AgentRunState(request=request)
    second_state = AgentRunState(request=request)

    assert first_state.status == AgentRunStatus.RECEIVED
    assert first_state.step_count == 0
    assert first_state.observations == []
    assert first_state.run_id != second_state.run_id
    assert first_state.observations is not second_state.observations
