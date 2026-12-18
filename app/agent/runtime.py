from datetime import date, datetime, timezone
from hashlib import sha256
from time import perf_counter

from app.agent.contracts import (
    AgentDecisionProvider,
    AgentFinalAnswer,
    AgentObservation,
    AgentPersistenceStatus,
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentTraceAttempt,
    AgentTraceStep,
    AgentToolCall,
    PolicyRetrievalMode,
)
from app.agent.grounding import (
    normalize_observed_citation_format,
    validate_final_answer,
)
from app.agent.persistence import AgentRunPersistenceError, AgentRunStore
from app.tools.executor import ToolExecutor, ToolTimeoutError
from app.tools.base import ToolDefinition
from app.tools.registry import ToolRegistry


class AgentRuntime:
    """Coordinate decisions, tool execution, observations, and termination."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        decision_provider: AgentDecisionProvider,
        max_steps: int = 4,
        tool_executor: ToolExecutor | None = None,
        run_store: AgentRunStore | None = None,
    ) -> None:
        if max_steps <= 0:
            raise ValueError("max_steps must be greater than zero.")

        self._tool_registry = tool_registry
        self._decision_provider = decision_provider
        self._max_steps = max_steps
        self._tool_executor = tool_executor or ToolExecutor(tool_registry)
        self._run_store = run_store

    def evaluation_configuration(self) -> dict[str, object]:
        """Expose non-secret runtime settings required to compare reports."""

        model_name = getattr(self._decision_provider, "model_name", None)
        return {
            "decision_provider": type(self._decision_provider).__name__,
            "model_name": model_name,
            "max_steps": self._max_steps,
            "tool_executor": self._tool_executor.evaluation_configuration(),
        }

    def run(self, request: AgentRequest) -> AgentRunState:
        """Run until the provider answers, a step limit is hit, or work fails."""

        state = AgentRunState(request=request)
        run_started = perf_counter()
        registered_tools = self._tool_registry.list_definitions()
        registered_tool_names = {tool.name for tool in registered_tools}
        tools = self._available_tools(
            request.policy_retrieval_mode,
            request.enable_safe_text_to_sql,
            registered_tools,
        )
        available_tool_names = {tool.name for tool in tools}

        while state.step_count < self._max_steps:
            state.status = AgentRunStatus.PLANNING
            state.step_count += 1

            decision_started = perf_counter()
            try:
                decision = self._decision_provider.decide(state, tools)
            except (OSError, RuntimeError, ValueError):
                decision_duration_ms = self._elapsed_ms(decision_started)
                state.trace_steps.append(
                    AgentTraceStep(
                        step_number=state.step_count,
                        decision_duration_ms=decision_duration_ms,
                        status="failed",
                        error_code="decision_unavailable",
                    )
                )
                return self._finish(
                    self._fail(
                        state,
                        error_code="decision_unavailable",
                        message="Unable to decide the next agent step.",
                    ),
                    run_started,
                )
            decision_duration_ms = self._elapsed_ms(decision_started)
            # 判断是当前的decision是不是最终的final answer
            if isinstance(decision, AgentFinalAnswer):
                normalized_answer = normalize_observed_citation_format(
                    decision.answer,
                    state.observations,
                )
                try:
                    validate_final_answer(
                        normalized_answer,
                        state.observations,
                    )
                except ValueError:
                    state.trace_steps.append(
                        AgentTraceStep(
                            step_number=state.step_count,
                            decision_type="final_answer",
                            result={"answer": normalized_answer},
                            decision_duration_ms=decision_duration_ms,
                            status="failed",
                            error_code="invalid_final_answer",
                        )
                    )
                    return self._finish(
                        self._fail(
                            state,
                            error_code="invalid_final_answer",
                            message=(
                                "Final answer did not cite observed "
                                "data or policy evidence correctly."
                            ),
                        ),
                        run_started,
                    )
                state.trace_steps.append(
                    AgentTraceStep(
                        step_number=state.step_count,
                        decision_type="final_answer",
                        result={"answer": normalized_answer},
                        decision_duration_ms=decision_duration_ms,
                        status="completed",
                    )
                )
                state.final_answer = normalized_answer
                state.status = AgentRunStatus.COMPLETED
                return self._finish(state, run_started)

            if not isinstance(decision, AgentToolCall):
                state.trace_steps.append(
                    AgentTraceStep(
                        step_number=state.step_count,
                        decision_duration_ms=decision_duration_ms,
                        status="failed",
                        error_code="invalid_decision",
                    )
                )
                return self._finish(
                    self._fail(
                        state,
                        error_code="invalid_decision",
                        message=(
                            "Decision provider returned an unsupported result."
                        ),
                    ),
                    run_started,
                )

            if (
                decision.tool_name in registered_tool_names
                and decision.tool_name not in available_tool_names
            ):
                state.trace_steps.append(
                    AgentTraceStep(
                        step_number=state.step_count,
                        decision_type="tool_call",
                        tool_name=decision.tool_name,
                        arguments=self._trace_arguments(decision),
                        decision_duration_ms=decision_duration_ms,
                        status="failed",
                        error_code="tool_not_allowed",
                    )
                )
                return self._finish(
                    self._fail(
                        state,
                        error_code="tool_not_allowed",
                        message=(
                            "Requested tool is not available in the selected "
                            "Agent mode."
                        ),
                    ),
                    run_started,
                )

            if self._is_duplicate_tool_call(
                decision,
                state.observations,
            ):
                state.trace_steps.append(
                    AgentTraceStep(
                        step_number=state.step_count,
                        decision_type="tool_call",
                        tool_name=decision.tool_name,
                        arguments=self._trace_arguments(decision),
                        decision_duration_ms=decision_duration_ms,
                        status="failed",
                        error_code="duplicate_tool_call",
                    )
                )
                return self._finish(
                    self._fail(
                        state,
                        error_code="duplicate_tool_call",
                        message=(
                            "Agent repeated an identical tool call "
                            "within the same run."
                        ),
                    ),
                    run_started,
                )

            if not self._uses_run_analysis_date(decision, state):
                state.trace_steps.append(
                    AgentTraceStep(
                        step_number=state.step_count,
                        decision_type="tool_call",
                        tool_name=decision.tool_name,
                        arguments=self._trace_arguments(decision),
                        decision_duration_ms=decision_duration_ms,
                        status="failed",
                        error_code="invalid_tool_time_scope",
                    )
                )
                return self._finish(
                    self._fail(
                        state,
                        error_code="invalid_tool_time_scope",
                        message=(
                            "Time-sensitive tools must use the Agent Run "
                            "analysis date."
                        ),
                    ),
                    run_started,
                )

            state.status = AgentRunStatus.TOOL_REQUESTED
            state.status = AgentRunStatus.TOOL_RUNNING

            tool_started = perf_counter()
            try:
                tool_outcome = self._tool_executor.execute(
                    decision.tool_name,
                    decision.arguments,
                )
            except ToolTimeoutError:
                state.trace_steps.append(
                    self._tool_failure_trace(
                        state,
                        decision,
                        decision_duration_ms,
                        tool_started,
                        "tool_timeout",
                    )
                )
                return self._finish(
                    self._fail(
                        state,
                        error_code="tool_timeout",
                        message=(
                            "Requested tool exceeded its execution timeout."
                        ),
                    ),
                    run_started,
                )
            except (LookupError, OSError, RuntimeError, ValueError):
                state.trace_steps.append(
                    self._tool_failure_trace(
                        state,
                        decision,
                        decision_duration_ms,
                        tool_started,
                        "tool_execution_failed",
                    )
                )
                return self._finish(
                    self._fail(
                        state,
                        error_code="tool_execution_failed",
                        message="Unable to execute the requested tool.",
                    ),
                    run_started,
                )

            tool_duration_ms = self._elapsed_ms(tool_started)
            serialized_result = tool_outcome.result.model_dump(mode="json")
            terminal_operations_error = (
                decision.tool_name == "analyze_product_operations"
                and serialized_result.get("status") == "error"
            )
            terminal_operations_error_code = (
                str(serialized_result.get("error_code") or "internal_error")
                if terminal_operations_error
                else None
            )
            trace_attempts = [
                AgentTraceAttempt(
                    attempt_number=attempt.attempt_number,
                    duration_ms=attempt.duration_ms,
                    status=(
                        "failed" if attempt.retryable else "completed"
                    ),
                    error_code=attempt.error_code,
                )
                for attempt in tool_outcome.attempts
            ]

            # append() 是列表（list）对象的一个内置方法，作用是把一个新的observation“追加添加到列表的末尾
            state.observations.append(
                AgentObservation(
                    step_number=state.step_count,
                    tool_name=decision.tool_name,
                    arguments=self._trace_arguments(decision),
                    # 把 Pydantic 对象转换成 Python 原生的字典（dict）
                    result=serialized_result,
                )
            )
            state.trace_steps.append(
                AgentTraceStep(
                    step_number=state.step_count,
                    decision_type="tool_call",
                    tool_name=decision.tool_name,
                    arguments=self._trace_arguments(decision),
                    result=serialized_result,
                    decision_duration_ms=decision_duration_ms,
                    tool_duration_ms=tool_duration_ms,
                    attempts=trace_attempts,
                    status=(
                        "failed" if terminal_operations_error else "completed"
                    ),
                    error_code=terminal_operations_error_code,
                )
            )
            if terminal_operations_error:
                return self._finish(
                    self._fail(
                        state,
                        error_code=terminal_operations_error_code
                        or "internal_error",
                        message=(
                            "The operations data dependency could not "
                            "complete the requested analysis."
                        ),
                    ),
                    run_started,
                )
            state.status = AgentRunStatus.OBSERVATION_READY

        return self._finish(
            self._fail(
                state,
                error_code="max_steps_exceeded",
                message=(
                    "Agent exceeded the configured "
                    "step limit."
                ),
            ),
            run_started,
        )

    @classmethod
    def _tool_failure_trace(
        cls,
        state: AgentRunState,
        decision: AgentToolCall,
        decision_duration_ms: float,
        tool_started: float,
        error_code: str,
    ) -> AgentTraceStep:
        tool_duration_ms = cls._elapsed_ms(tool_started)
        return AgentTraceStep(
            step_number=state.step_count,
            decision_type="tool_call",
            tool_name=decision.tool_name,
            arguments=cls._trace_arguments(decision),
            decision_duration_ms=decision_duration_ms,
            tool_duration_ms=tool_duration_ms,
            attempts=[
                AgentTraceAttempt(
                    attempt_number=1,
                    duration_ms=tool_duration_ms,
                    status="failed",
                    error_code=error_code,
                )
            ],
            status="failed",
            error_code=error_code,
        )

    @staticmethod
    def _uses_run_analysis_date(
        decision: AgentToolCall,
        state: AgentRunState,
    ) -> bool:
        if decision.tool_name not in {
            "analyze_product_operations",
            "search_policy",
            "search_policy_agentic",
        }:
            return True
        argument_date = decision.arguments.get("as_of_date")
        if isinstance(argument_date, date):
            argument_date = argument_date.isoformat()
        return argument_date == state.request.as_of_date.isoformat()

    def _available_tools(
        self,
        policy_retrieval_mode: PolicyRetrievalMode,
        enable_safe_text_to_sql: bool,
        registered_tools: list[ToolDefinition],
    ) -> list[ToolDefinition]:
        hidden_policy_tool = (
            "search_policy_agentic"
            if policy_retrieval_mode == PolicyRetrievalMode.STANDARD
            else "search_policy"
        )
        return [
            tool
            for tool in registered_tools
            if tool.name != hidden_policy_tool
            and (enable_safe_text_to_sql or tool.name != "safe_text_to_sql")
        ]

    @staticmethod
    def _trace_arguments(decision: AgentToolCall) -> dict[str, object]:
        if decision.tool_name != "safe_text_to_sql":
            return decision.arguments
        question = decision.arguments.get("question")
        if not isinstance(question, str):
            return {"question_sha256": "invalid"}
        return {
            "question_sha256": sha256(question.encode("utf-8")).hexdigest()
        }

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return (perf_counter() - started) * 1000

    def _finish(
        self,
        state: AgentRunState,
        run_started: float,
    ) -> AgentRunState:
        state.finished_at = datetime.now(timezone.utc)
        state.duration_ms = self._elapsed_ms(run_started)
        if self._run_store is not None:
            try:
                self._run_store.save(state)
            except AgentRunPersistenceError:
                state.persistence_status = AgentPersistenceStatus.FAILED
                state.persistence_error = "Unable to persist the Agent Run."
            else:
                state.persistence_status = AgentPersistenceStatus.PERSISTED
        return state

    @staticmethod
    def _is_duplicate_tool_call(
        decision: AgentToolCall,
        observations: list[AgentObservation],
    ) -> bool:
        return any(
            observation.tool_name == decision.tool_name
            and observation.arguments
            == AgentRuntime._trace_arguments(decision)
            for observation in observations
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
