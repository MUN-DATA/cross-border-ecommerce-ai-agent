import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.agent.contracts import (
    AgentFinalAnswer,
    AgentObservation,
    AgentRequest,
    AgentRunState,
    AgentToolCall,
)
from app.agent.openai_provider import (
    AGENTIC_POLICY_INSTRUCTIONS,
    AGENT_INSTRUCTIONS,
    DEFAULT_AGENT_MAX_OUTPUT_TOKENS,
    OpenAIAgentDecisionProvider,
    SAFE_TEXT_TO_SQL_INSTRUCTIONS,
)
from app.tools.base import ToolDefinition


def build_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="get_product_risk",
        description="Return product risk metrics.",
        input_schema={
            "type": "object",
            "properties": {"product_id": {"type": "integer"}},
            "required": ["product_id"],
        },
        output_schema={"type": "object"},
    )


def test_openai_agent_provider_returns_tool_call() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        incomplete_details=None,
        output=[
            SimpleNamespace(
                type="function_call",
                name="get_product_risk",
                arguments='{"product_id": 1}',
            )
        ],
        output_text="",
    )
    provider = OpenAIAgentDecisionProvider(
        model_name="test-model",
        client=client,
    )
    state = AgentRunState(
        request=AgentRequest(
            query="分析商品 1",
            as_of_date="2026-08-14",
        )
    )

    decision = provider.decide(state, [build_tool_definition()])

    assert decision == AgentToolCall(
        tool_name="get_product_risk",
        arguments={"product_id": 1},
    )
    request = client.responses.create.call_args.kwargs
    assert request["model"] == "test-model"
    assert request["instructions"] == AGENT_INSTRUCTIONS
    assert request["parallel_tool_calls"] is False
    assert request["text"] == {"verbosity": "low"}
    assert request["max_output_tokens"] == DEFAULT_AGENT_MAX_OUTPUT_TOKENS
    assert request["tools"][0]["name"] == "get_product_risk"
    assert request["tools"][0]["strict"] is False
    model_input = json.loads(request["input"])
    assert model_input["as_of_date"] == "2026-08-14"


def test_openai_agent_provider_sends_observations_and_returns_answer() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        incomplete_details=None,
        output=[SimpleNamespace(type="message")],
        output_text="  该商品退款风险较高。  ",
    )
    provider = OpenAIAgentDecisionProvider(
        model_name="test-model",
        client=client,
    )
    state = AgentRunState(
        request=AgentRequest(query="分析商品 1"),
        observations=[
            AgentObservation(
                step_number=1,
                tool_name="get_product_risk",
                arguments={"product_id": 1},
                result={"status": "success", "refund_rate_percent": "12.5"},
            )
        ],
    )

    decision = provider.decide(state, [build_tool_definition()])

    assert decision == AgentFinalAnswer(answer="该商品退款风险较高。")
    request = client.responses.create.call_args.kwargs
    model_input = json.loads(request["input"])
    assert model_input["user_query"] == "分析商品 1"
    assert model_input["observations"][0]["tool_name"] == "get_product_risk"
    assert model_input["observations"][0]["result"]["status"] == "success"


def test_openai_agent_provider_adds_instructions_only_for_agentic_mode() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        incomplete_details=None,
        output=[SimpleNamespace(type="message")],
        output_text="未检索到当前有效政策。",
    )
    provider = OpenAIAgentDecisionProvider(
        model_name="test-model",
        client=client,
    )
    state = AgentRunState(
        request=AgentRequest(
            query="查询政策",
            policy_retrieval_mode="agentic",
        )
    )

    provider.decide(state, [build_tool_definition()])

    request = client.responses.create.call_args.kwargs
    assert request["instructions"] == (
        f"{AGENT_INSTRUCTIONS}\n\n{AGENTIC_POLICY_INSTRUCTIONS}"
    )
    model_input = json.loads(request["input"])
    assert model_input["policy_retrieval_mode"] == "agentic"


def test_openai_agent_provider_adds_safe_sql_context_only_when_enabled() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        incomplete_details=None,
        output=[SimpleNamespace(type="message")],
        output_text="无法从允许Schema回答。",
    )
    provider = OpenAIAgentDecisionProvider(
        model_name="test-model",
        client=client,
    )
    state = AgentRunState(
        request=AgentRequest(
            query="执行长尾分析",
            enable_safe_text_to_sql=True,
        )
    )

    provider.decide(state, [build_tool_definition()])

    request = client.responses.create.call_args.kwargs
    assert request["instructions"] == (
        f"{AGENT_INSTRUCTIONS}\n\n{SAFE_TEXT_TO_SQL_INSTRUCTIONS}"
    )
    model_input = json.loads(request["input"])
    assert model_input["safe_text_to_sql_enabled"] is True


def test_openai_agent_provider_rejects_invalid_tool_arguments() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        incomplete_details=None,
        output=[
            SimpleNamespace(
                type="function_call",
                name="get_product_risk",
                arguments="not-json",
            )
        ],
        output_text="",
    )
    provider = OpenAIAgentDecisionProvider(
        model_name="test-model",
        client=client,
    )
    state = AgentRunState(request=AgentRequest(query="分析商品 1"))

    with pytest.raises(RuntimeError, match="invalid tool arguments"):
        provider.decide(state, [build_tool_definition()])


def test_openai_agent_provider_rejects_incomplete_response() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="incomplete",
        incomplete_details=SimpleNamespace(reason="max_output_tokens"),
        output=[SimpleNamespace(type="message")],
        output_text="被截断的答案",
    )
    provider = OpenAIAgentDecisionProvider(
        model_name="test-model",
        client=client,
    )
    state = AgentRunState(request=AgentRequest(query="分析商品 1"))

    with pytest.raises(RuntimeError, match="max_output_tokens"):
        provider.decide(state, [build_tool_definition()])
