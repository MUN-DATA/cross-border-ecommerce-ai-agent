from time import sleep
from typing import Literal
from unittest.mock import Mock

from pydantic import BaseModel
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

import app.tools.product_operations as operations_tool_module
from app.agent.contracts import (
    AgentDecision,
    AgentFinalAnswer,
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentToolCall,
)
from app.agent.runtime import AgentRuntime
from app.agent.persistence import AgentRunPersistenceError
from app.tools.base import BaseTool, ToolDefinition
from app.tools.executor import ToolExecutor
from app.tools.product_operations import ProductOperationsTool
from app.tools.registry import ToolRegistry


class EchoToolInput(BaseModel):
    text: str


class EchoToolResult(BaseModel):
    status: Literal["success"] = "success"
    text: str


class PolicyToolInput(BaseModel):
    query: str


class PolicyToolResult(BaseModel):
    status: Literal["success"] = "success"
    matches: list[dict[str, str]]


class SlowToolInput(BaseModel):
    delay_seconds: float


class SlowToolResult(BaseModel):
    status: Literal["success"] = "success"


class RecoveringToolResult(BaseModel):
    status: Literal["success", "error"]
    error_code: str | None = None
    retryable: bool = False


class EchoTool(BaseTool[EchoToolInput, EchoToolResult]):
    name = "echo"
    description = "Return the provided text."
    input_schema = EchoToolInput
    output_schema = EchoToolResult

    def run(self, tool_input: EchoToolInput) -> EchoToolResult:
        return EchoToolResult(text=tool_input.text)


class PolicyEvidenceTool(BaseTool[PolicyToolInput, PolicyToolResult]):
    name = "search_policy"
    description = "Return one policy passage."
    input_schema = PolicyToolInput
    output_schema = PolicyToolResult

    def run(self, tool_input: PolicyToolInput) -> PolicyToolResult:
        return PolicyToolResult(
            matches=[{"chunk_id": "policy-v1#quality"}],
        )


class SlowTool(BaseTool[SlowToolInput, SlowToolResult]):
    name = "slow_tool"
    description = "Sleep long enough to test the timeout path."
    input_schema = SlowToolInput
    output_schema = SlowToolResult

    def run(self, tool_input: SlowToolInput) -> SlowToolResult:
        sleep(tool_input.delay_seconds)
        return SlowToolResult()


class RecoveringTool(BaseTool[EchoToolInput, RecoveringToolResult]):
    name = "recovering_tool"
    description = "Recover after one explicit transient result."
    input_schema = EchoToolInput
    output_schema = RecoveringToolResult

    def __init__(self) -> None:
        self.call_count = 0

    def run(self, tool_input: EchoToolInput) -> RecoveringToolResult:
        self.call_count += 1
        if self.call_count == 1:
            return RecoveringToolResult(
                status="error",
                error_code="temporary_unavailable",
                retryable=True,
            )
        return RecoveringToolResult(status="success")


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


class RecordingRunStore:
    def __init__(self) -> None:
        self.saved_states: list[AgentRunState] = []

    def save(self, state: AgentRunState) -> None:
        self.saved_states.append(state)


class FailingRunStore:
    def save(self, state: AgentRunState) -> None:
        raise AgentRunPersistenceError("database unavailable")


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

    assert state.finished_at is not None
    assert state.finished_at >= state.started_at
    assert state.duration_ms is not None
    assert state.duration_ms >= 0
    assert len(state.trace_steps) == 2
    tool_trace, final_trace = state.trace_steps
    assert tool_trace.step_number == 1
    assert tool_trace.decision_type == "tool_call"
    assert tool_trace.tool_name == "echo"
    assert tool_trace.arguments == {"text": "tool evidence"}
    assert tool_trace.result == {
        "status": "success",
        "text": "tool evidence",
    }
    assert tool_trace.decision_duration_ms >= 0
    assert tool_trace.tool_duration_ms is not None
    assert tool_trace.tool_duration_ms >= 0
    assert len(tool_trace.attempts) == 1
    assert tool_trace.attempts[0].attempt_number == 1
    assert tool_trace.attempts[0].status == "completed"
    assert tool_trace.status == "completed"
    assert final_trace.step_number == 2
    assert final_trace.decision_type == "final_answer"
    assert final_trace.result == {"answer": "final answer from evidence"}
    assert final_trace.tool_duration_ms is None
    assert final_trace.status == "completed"


def test_agent_runtime_exposes_non_secret_evaluation_configuration() -> None:
    runtime = AgentRuntime(
        build_registry(),
        ScriptedDecisionProvider([]),
        max_steps=3,
        tool_executor=ToolExecutor(
            build_registry(),
            timeout_seconds=2.5,
            max_retries=2,
            retry_delay_seconds=0.25,
        ),
    )

    assert runtime.evaluation_configuration() == {
        "decision_provider": "ScriptedDecisionProvider",
        "model_name": None,
        "max_steps": 3,
        "tool_executor": {
            "timeout_seconds": 2.5,
            "max_retries": 2,
            "retry_delay_seconds": 0.25,
        },
    }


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
    assert len(state.trace_steps) == 1
    assert state.trace_steps[0].tool_name == "missing_tool"
    assert state.trace_steps[0].status == "failed"
    assert state.trace_steps[0].error_code == "tool_execution_failed"


def test_agent_runtime_rejects_uncited_retrieved_policy() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(
                tool_name="search_policy",
                arguments={
                    "query": "quality refund policy",
                    "as_of_date": "2026-08-14",
                },
            ),
            AgentFinalAnswer(answer="Policy claim without a citation."),
        ]
    )
    registry = ToolRegistry()
    registry.register(PolicyEvidenceTool())
    runtime = AgentRuntime(registry, provider)

    state = runtime.run(
        AgentRequest(
            query="Use policy evidence.",
            as_of_date="2026-08-14",
        )
    )

    assert state.status == AgentRunStatus.FAILED
    assert state.error_code == "invalid_final_answer"


def test_agent_runtime_normalizes_observed_policy_citation_syntax() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(
                tool_name="search_policy",
                arguments={
                    "query": "quality refund policy",
                    "as_of_date": "2026-08-14",
                },
            ),
            AgentFinalAnswer(
                answer="质量问题可以申请退款。[ policy-v1#quality ]"
            ),
        ]
    )
    registry = ToolRegistry()
    registry.register(PolicyEvidenceTool())
    runtime = AgentRuntime(registry, provider)

    state = runtime.run(
        AgentRequest(
            query="Use policy evidence.",
            as_of_date="2026-08-14",
        )
    )

    assert state.status == AgentRunStatus.COMPLETED
    assert state.final_answer == (
        "质量问题可以申请退款。[policy-v1#quality]"
    )


def test_agent_runtime_rejects_mismatched_tool_analysis_date() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(
                tool_name="search_policy",
                arguments={
                    "query": "quality refund policy",
                    "as_of_date": "2026-08-13",
                },
            )
        ]
    )
    registry = ToolRegistry()
    registry.register(PolicyEvidenceTool())
    runtime = AgentRuntime(registry, provider)

    state = runtime.run(
        AgentRequest(
            query="Use one consistent analysis date.",
            as_of_date="2026-08-14",
        )
    )

    assert state.status == AgentRunStatus.FAILED
    assert state.error_code == "invalid_tool_time_scope"
    assert state.observations == []


def test_agent_runtime_rejects_duplicate_tool_call() -> None:
    duplicate_call = AgentToolCall(
        tool_name="echo",
        arguments={"text": "same evidence"},
    )
    provider = ScriptedDecisionProvider(
        [duplicate_call, duplicate_call.model_copy(deep=True)]
    )
    runtime = AgentRuntime(build_registry(), provider)

    state = runtime.run(AgentRequest(query="Do not repeat tools."))

    assert state.status == AgentRunStatus.FAILED
    assert state.step_count == 2
    assert len(state.observations) == 1
    assert state.error_code == "duplicate_tool_call"


def test_agent_runtime_allows_same_tool_with_different_arguments() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(tool_name="echo", arguments={"text": "first"}),
            AgentToolCall(tool_name="echo", arguments={"text": "second"}),
            AgentFinalAnswer(answer="Used two different inputs."),
        ]
    )
    runtime = AgentRuntime(build_registry(), provider)

    state = runtime.run(AgentRequest(query="Use two different inputs."))

    assert state.status == AgentRunStatus.COMPLETED
    assert state.step_count == 3
    assert [
        observation.arguments["text"]
        for observation in state.observations
    ] == ["first", "second"]


def test_agent_runtime_normalizes_tool_timeout() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(
                tool_name="slow_tool",
                arguments={"delay_seconds": 0.05},
            )
        ]
    )
    registry = ToolRegistry()
    registry.register(SlowTool())
    runtime = AgentRuntime(
        registry,
        provider,
        tool_executor=ToolExecutor(registry, timeout_seconds=0.001),
    )

    state = runtime.run(AgentRequest(query="Run a slow tool."))

    assert state.status == AgentRunStatus.FAILED
    assert state.step_count == 1
    assert state.observations == []
    assert state.error_code == "tool_timeout"
    assert state.finished_at is not None
    assert state.duration_ms is not None
    assert len(state.trace_steps) == 1
    timeout_trace = state.trace_steps[0]
    assert timeout_trace.decision_type == "tool_call"
    assert timeout_trace.tool_name == "slow_tool"
    assert timeout_trace.arguments == {"delay_seconds": 0.05}
    assert timeout_trace.result is None
    assert timeout_trace.tool_duration_ms is not None
    assert len(timeout_trace.attempts) == 1
    assert timeout_trace.attempts[0].status == "failed"
    assert timeout_trace.status == "failed"
    assert timeout_trace.error_code == "tool_timeout"


def test_agent_runtime_records_retry_attempts_in_one_step() -> None:
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(
                tool_name="recovering_tool",
                arguments={"text": "retry once"},
            ),
            AgentFinalAnswer(answer="Recovered from a transient failure."),
        ]
    )
    registry = ToolRegistry()
    tool = RecoveringTool()
    registry.register(tool)
    runtime = AgentRuntime(
        registry,
        provider,
        tool_executor=ToolExecutor(
            registry,
            max_retries=1,
            retry_delay_seconds=0,
        ),
    )

    state = runtime.run(AgentRequest(query="Recover and answer."))

    assert state.status == AgentRunStatus.COMPLETED
    assert state.step_count == 2
    assert tool.call_count == 2
    assert len(state.observations) == 1
    assert state.observations[0].step_number == 1
    tool_trace = state.trace_steps[0]
    assert tool_trace.step_number == 1
    assert [attempt.attempt_number for attempt in tool_trace.attempts] == [
        1,
        2,
    ]
    assert [attempt.status for attempt in tool_trace.attempts] == [
        "failed",
        "completed",
    ]
    assert tool_trace.attempts[0].error_code == "temporary_unavailable"


def test_agent_runtime_fails_after_operations_database_retry_limit(
    monkeypatch,
) -> None:
    def raise_database_error(_engine, **_parameters):
        raise OperationalError("SELECT", {}, Exception("connection lost"))

    monkeypatch.setattr(
        operations_tool_module,
        "fetch_product_operations",
        raise_database_error,
    )
    provider = ScriptedDecisionProvider(
        [
            AgentToolCall(
                tool_name="analyze_product_operations",
                arguments={
                    "sku": "SKU-001",
                    "window_days": 30,
                    "as_of_date": "2026-08-14",
                },
            )
        ]
    )
    registry = ToolRegistry()
    registry.register(ProductOperationsTool(Mock(spec=Engine)))
    runtime = AgentRuntime(
        registry,
        provider,
        tool_executor=ToolExecutor(
            registry,
            max_retries=1,
            retry_delay_seconds=0,
        ),
    )

    state = runtime.run(
        AgentRequest(
            query="分析SKU-001退款趋势",
            as_of_date="2026-08-14",
        )
    )

    assert state.status == AgentRunStatus.FAILED
    assert state.error_code == "database_unavailable"
    assert len(state.observations) == 1
    assert state.observations[0].result["status"] == "error"
    assert len(state.trace_steps) == 1
    assert state.trace_steps[0].status == "failed"
    assert state.trace_steps[0].error_code == "database_unavailable"
    assert [
        attempt.error_code for attempt in state.trace_steps[0].attempts
    ] == ["database_unavailable", "database_unavailable"]


def test_agent_runtime_persists_finished_state_when_store_is_configured() -> None:
    provider = ScriptedDecisionProvider(
        [AgentFinalAnswer(answer="Persist this answer.")]
    )
    store = RecordingRunStore()
    runtime = AgentRuntime(
        build_registry(),
        provider,
        run_store=store,
    )

    state = runtime.run(AgentRequest(query="Finish and persist."))

    assert state.status == AgentRunStatus.COMPLETED
    assert state.persistence_status == "persisted"
    assert state.persistence_error is None
    assert store.saved_states == [state]
    assert store.saved_states[0].finished_at is not None


def test_agent_runtime_keeps_agent_outcome_when_persistence_fails() -> None:
    provider = ScriptedDecisionProvider(
        [AgentFinalAnswer(answer="Generated but not persisted.")]
    )
    runtime = AgentRuntime(
        build_registry(),
        provider,
        run_store=FailingRunStore(),
    )

    state = runtime.run(AgentRequest(query="Finish without storage."))

    assert state.status == AgentRunStatus.COMPLETED
    assert state.final_answer == "Generated but not persisted."
    assert state.persistence_status == "failed"
    assert state.persistence_error == "Unable to persist the Agent Run."
