"""Real PostgreSQL integration test for Agent Run persistence."""

import os
from typing import Literal

import pytest
from pydantic import BaseModel
from sqlalchemy import text


if os.getenv("RUN_AGENT_PERSISTENCE_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_AGENT_PERSISTENCE_INTEGRATION=1 to run persistence tests.",
        allow_module_level=True,
    )


from app.agent.contracts import (  # noqa: E402
    AgentDecision,
    AgentFinalAnswer,
    AgentRequest,
    AgentRunState,
    AgentToolCall,
)
from app.agent.runtime import AgentRuntime  # noqa: E402
from app.database import engine  # noqa: E402
from app.repositories.agent_runs import AgentRunRepository  # noqa: E402
from app.tools.base import BaseTool, ToolDefinition  # noqa: E402
from app.tools.executor import ToolExecutor  # noqa: E402
from app.tools.registry import ToolRegistry  # noqa: E402


class PersistenceToolInput(BaseModel):
    query: str


class PersistenceToolResult(BaseModel):
    status: Literal["success", "error"]
    error_code: str | None = None
    retryable: bool = False


class RecoverOnceTool(
    BaseTool[PersistenceToolInput, PersistenceToolResult]
):
    name = "persistence_probe"
    description = "Fail once so persistence includes two attempts."
    input_schema = PersistenceToolInput
    output_schema = PersistenceToolResult

    def __init__(self) -> None:
        self._call_count = 0

    def run(self, tool_input: PersistenceToolInput) -> PersistenceToolResult:
        self._call_count += 1
        if self._call_count == 1:
            return PersistenceToolResult(
                status="error",
                error_code="temporary_unavailable",
                retryable=True,
            )
        return PersistenceToolResult(status="success")


class ScriptedProvider:
    def __init__(self) -> None:
        self._decisions: list[AgentDecision] = [
            AgentToolCall(
                tool_name="persistence_probe",
                arguments={"query": "验证真实持久化"},
            ),
            AgentFinalAnswer(answer="持久化链路验证完成。"),
        ]

    def decide(
        self,
        state: AgentRunState,
        tools: list[ToolDefinition],
    ) -> AgentDecision:
        return self._decisions.pop(0)


def test_runtime_persists_run_steps_and_attempts_to_postgres() -> None:
    registry = ToolRegistry()
    registry.register(RecoverOnceTool())
    repository = AgentRunRepository(engine)
    runtime = AgentRuntime(
        registry,
        ScriptedProvider(),
        tool_executor=ToolExecutor(
            registry,
            max_retries=1,
            retry_delay_seconds=0,
        ),
        run_store=repository,
    )

    state = runtime.run(AgentRequest(query="运行并保存一次Agent任务"))

    try:
        assert state.status == "completed"
        assert state.persistence_status == "persisted"

        with engine.connect() as connection:
            run_row = connection.execute(
                text(
                    """
                    SELECT status, query, final_answer
                    FROM agent_runs
                    WHERE run_id = :run_id
                    """
                ),
                {"run_id": state.run_id},
            ).mappings().one()
            step_rows = connection.execute(
                text(
                    """
                    SELECT step_number, decision_type, tool_name, arguments
                    FROM agent_trace_steps
                    WHERE run_id = :run_id
                    ORDER BY step_number
                    """
                ),
                {"run_id": state.run_id},
            ).mappings().all()
            attempt_rows = connection.execute(
                text(
                    """
                    SELECT step_number, attempt_number, status, error_code
                    FROM agent_trace_attempts
                    WHERE run_id = :run_id
                    ORDER BY step_number, attempt_number
                    """
                ),
                {"run_id": state.run_id},
            ).mappings().all()

        assert run_row["status"] == "completed"
        assert run_row["query"] == "运行并保存一次Agent任务"
        assert run_row["final_answer"] == "持久化链路验证完成。"
        assert [row["decision_type"] for row in step_rows] == [
            "tool_call",
            "final_answer",
        ]
        assert step_rows[0]["tool_name"] == "persistence_probe"
        assert step_rows[0]["arguments"] == {"query": "验证真实持久化"}
        assert [row["attempt_number"] for row in attempt_rows] == [1, 2]
        assert [row["status"] for row in attempt_rows] == [
            "failed",
            "completed",
        ]
        assert attempt_rows[0]["error_code"] == "temporary_unavailable"
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM agent_runs WHERE run_id = :run_id"),
                {"run_id": state.run_id},
            )
