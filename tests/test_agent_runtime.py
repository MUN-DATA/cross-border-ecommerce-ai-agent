from typing import Literal

from pydantic import BaseModel

from app.agent.contracts import (
    AgentDecision,
    AgentFinalAnswer,
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentToolCall,
)
from app.agent.runtime import AgentRuntime
from app.tools.base import BaseTool, ToolDefinition
from app.tools.registry import ToolRegistry


class EchoToolInput(BaseModel):
    text: str


class EchoToolResult(BaseModel):
    status: Literal["success"] = "success"
    text: str


class EchoTool(BaseTool[EchoToolInput, EchoToolResult]):
    name = "echo"
    description = "Return the provided text."
    input_schema = EchoToolInput
    output_schema = EchoToolResult

    def run(self, tool_input: EchoToolInput) -> EchoToolResult:
        return EchoToolResult(text=tool_input.text)


class ScriptedDecisionProvider:
    def __init__(self, decisions: list[AgentDecision]) -> None:
        self._decisions = iter(decisions)
        self.observation_counts: list[int] = []

    def decide(
        self,
        state: AgentRunState,
        tools: list[ToolDefinition],
    ) -> AgentDecision:
        self.observation_counts.append(len(state.observations))
        return next(self._decisions)


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(EchoTool())
    return registry


def test_agent_runtime_executes_tool_then_returns_final_answer() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(
                tool_name="echo",
                arguments={"text": "tool evidence"},
            ),
            AgentFinalAnswer(answer="final answer from evidence"),
        ]
    )
    runtime = AgentRuntime(build_registry(), provider)

    state = runtime.run(AgentRequest(query="Use a tool, then answer."))

    assert state.status == AgentRunStatus.COMPLETED
    assert state.step_count == 2
    assert state.final_answer == "final answer from evidence"
    assert len(state.observations) == 1
    assert state.observations[0].step_number == 1
    assert state.observations[0].result["text"] == "tool evidence"
    assert provider.observation_counts == [0, 1]


def test_agent_runtime_fails_after_maximum_steps() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(tool_name="echo", arguments={"text": "first"}),
            AgentToolCall(tool_name="echo", arguments={"text": "second"}),
        ]
    )
    runtime = AgentRuntime(
        build_registry(),
        provider,
        max_steps=2,
    )

    state = runtime.run(AgentRequest(query="Never finish this run."))

    assert state.status == AgentRunStatus.FAILED
    assert state.step_count == 2
    assert len(state.observations) == 2
    assert state.error_code == "max_steps_exceeded"


def test_agent_runtime_normalizes_unknown_tool_failure() -> None:
    provider = ScriptedDecisionProvider(
        [AgentToolCall(tool_name="missing_tool", arguments={})]
    )
    runtime = AgentRuntime(build_registry(), provider)

    state = runtime.run(AgentRequest(query="Call an unknown tool."))

    assert state.status == AgentRunStatus.FAILED
    assert state.step_count == 1
    assert state.observations == []
    assert state.error_code == "tool_execution_failed"
