from app.agent.contracts import (
    AgentDecisionProvider,
    AgentFinalAnswer,
    AgentObservation,
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentToolCall,
)
from app.tools.registry import ToolRegistry


class AgentRuntime:
    """Coordinate decisions, tool execution, observations, and termination."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        decision_provider: AgentDecisionProvider,
        max_steps: int = 4,
    ) -> None:
        if max_steps <= 0:
            raise ValueError("max_steps must be greater than zero.")

        self._tool_registry = tool_registry
        self._decision_provider = decision_provider
        self._max_steps = max_steps

    def run(self, request: AgentRequest) -> AgentRunState:
        """Run until the provider answers, a step limit is hit, or work fails."""

        state = AgentRunState(request=request)
        tools = self._tool_registry.list_definitions()

        while state.step_count < self._max_steps:
            state.status = AgentRunStatus.PLANNING
            state.step_count += 1

            try:
                decision = self._decision_provider.decide(state, tools)
            except (OSError, RuntimeError, ValueError):
                return self._fail(
                    state,
                    error_code="decision_unavailable",
                    message="Unable to decide the next agent step.",
                )

            if isinstance(decision, AgentFinalAnswer):
                state.final_answer = decision.answer
                state.status = AgentRunStatus.COMPLETED
                return state

            if not isinstance(decision, AgentToolCall):
                return self._fail(
                    state,
                    error_code="invalid_decision",
                    message="Decision provider returned an unsupported result.",
                )

            state.status = AgentRunStatus.TOOL_REQUESTED
            state.status = AgentRunStatus.TOOL_RUNNING

            try:
                tool_result = self._tool_registry.invoke(
                    decision.tool_name,
                    decision.arguments,
                )
            except (LookupError, OSError, RuntimeError, ValueError):
                return self._fail(
                    state,
                    error_code="tool_execution_failed",
                    message="Unable to execute the requested tool.",
                )

            # append() 是列表（list）对象的一个内置方法，作用是把一个新的observation“追加添加到列表的末尾
            state.observations.append(
                AgentObservation(
                    step_number=state.step_count,
                    tool_name=decision.tool_name,
                    arguments=decision.arguments,
                    # 把 Pydantic 对象转换成 Python 原生的字典（dict）
                    result=tool_result.model_dump(mode="json"),
                )
            )
            state.status = AgentRunStatus.OBSERVATION_READY

        return self._fail(
            state,
            error_code="max_steps_exceeded",
            message=(
                "Agent exceeded the configured "
                "step limit."
            ),
        )

        
    @staticmethod
    def _fail(
        state: AgentRunState,
        error_code: str,
        message: str,
    ) -> AgentRunState:
        state.status = AgentRunStatus.FAILED
        state.error_code = error_code
        state.message = message
        return state
