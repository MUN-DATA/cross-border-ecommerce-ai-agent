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
    AGENT_INSTRUCTIONS,
    DEFAULT_AGENT_MAX_OUTPUT_TOKENS,
    OpenAIAgentDecisionProvider,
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
