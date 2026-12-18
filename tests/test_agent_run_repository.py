from contextlib import AbstractContextManager
from datetime import datetime, timezone
import json
from typing import Any

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.elements import TextClause

from app.agent.contracts import (
    AgentRequest,
    AgentRunState,
    AgentTraceAttempt,
    AgentTraceStep,
)
from app.agent.persistence import AgentRunPersistenceError
from app.repositories.agent_runs import AgentRunRepository


class RecordingConnection:
    def __init__(self, fail_on_call: int | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._fail_on_call = fail_on_call

    def execute(
        self,
        statement: TextClause,
        parameters: dict[str, Any],
    ) -> None:
        if self._fail_on_call == len(self.calls) + 1:
            raise SQLAlchemyError("simulated write failure")
        self.calls.append((statement.text, parameters))


class RecordingTransaction(AbstractContextManager[RecordingConnection]):
    def __init__(self, connection: RecordingConnection) -> None:
        self._connection = connection
        self.committed = False
        self.rolled_back = False

    def __enter__(self) -> RecordingConnection:
        return self._connection

    def __exit__(
        self,
        exc_type: object,
        exc_value: object,
        traceback: object,
    ) -> None:
        self.committed = exc_type is None
        self.rolled_back = exc_type is not None
        return None


class RecordingEngine:
    def __init__(self, fail_on_call: int | None = None) -> None:
        self.connection = RecordingConnection(fail_on_call)
        self.begin_count = 0
        self.transaction: RecordingTransaction | None = None

    def begin(self) -> RecordingTransaction:
        self.begin_count += 1
        self.transaction = RecordingTransaction(self.connection)
        return self.transaction


def build_finished_state() -> AgentRunState:
    now = datetime.now(timezone.utc)
    return AgentRunState(
        request=AgentRequest(query="分析商品2并查询退款政策"),
        status="completed",
        started_at=now,
        finished_at=now,
        duration_ms=25.0,
        final_answer="退款风险较高。[policy#refund]",
        step_count=2,
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name="search_policy",
                arguments={"query": "退款政策"},
                result={"status": "success"},
                decision_duration_ms=10.0,
                tool_duration_ms=5.0,
                attempts=[
                    AgentTraceAttempt(
                        attempt_number=1,
                        duration_ms=2.0,
                        status="failed",
                        error_code="retrieval_unavailable",
                    ),
                    AgentTraceAttempt(
                        attempt_number=2,
                        duration_ms=3.0,
                        status="completed",
                    ),
                ],
                status="completed",
            ),
            AgentTraceStep(
                step_number=2,
                decision_type="final_answer",
                result={"answer": "退款风险较高。[policy#refund]"},
                decision_duration_ms=10.0,
                status="completed",
            ),
        ],
    )


def test_agent_run_repository_saves_run_steps_and_attempts() -> None:
    engine = RecordingEngine()
    repository = AgentRunRepository(engine)  # type: ignore[arg-type]
    state = build_finished_state()

    repository.save(state)

    assert engine.begin_count == 1
    assert engine.transaction is not None
    assert engine.transaction.committed is True
    calls = engine.connection.calls
    assert len(calls) == 5
    run_sql, run_parameters = calls[0]
    assert "INSERT INTO agent_runs" in run_sql
    assert run_parameters["run_id"] == state.run_id
    assert run_parameters["status"] == "completed"
    assert run_parameters["query"] == "分析商品2并查询退款政策"

    first_step_sql, first_step_parameters = calls[1]
    assert "INSERT INTO agent_trace_steps" in first_step_sql
    assert first_step_parameters["step_number"] == 1
    assert first_step_parameters["arguments"] == '{"query": "退款政策"}'
    assert first_step_parameters["result"] == '{"status": "success"}'

    first_attempt_sql, first_attempt_parameters = calls[2]
    assert "INSERT INTO agent_trace_attempts" in first_attempt_sql
    assert first_attempt_parameters["attempt_number"] == 1
    assert first_attempt_parameters["error_code"] == "retrieval_unavailable"
    assert calls[3][1]["attempt_number"] == 2
    assert calls[4][1]["step_number"] == 2


def test_agent_run_repository_keeps_nested_agentic_retrieval_trace() -> None:
    engine = RecordingEngine()
    state = build_finished_state()
    state.trace_steps[0].tool_name = "search_policy_agentic"
    state.trace_steps[0].result = {
        "status": "sufficient",
        "retrieval_count": 2,
        "rewrite_count": 1,
        "trace": [
            {
                "round_number": 1,
                "query": "退款政策",
                "retrieved_chunk_ids": ["policy#general"],
                "assessment": {"decision": "rewrite"},
            },
            {
                "round_number": 2,
                "query": "质量退款申请条件",
                "retrieved_chunk_ids": ["policy#quality"],
                "assessment": {"decision": "answer"},
            },
        ],
    }

    AgentRunRepository(engine).save(state)  # type: ignore[arg-type]

    persisted_result = json.loads(engine.connection.calls[1][1]["result"])
    assert persisted_result["retrieval_count"] == 2
    assert persisted_result["trace"][0]["assessment"]["decision"] == (
        "rewrite"
    )
    assert persisted_result["trace"][1]["assessment"]["decision"] == (
        "answer"
    )


def test_agent_run_repository_rejects_non_terminal_state_before_transaction() -> None:
    engine = RecordingEngine()
    repository = AgentRunRepository(engine)  # type: ignore[arg-type]
    state = AgentRunState(
        request=AgentRequest(query="仍在执行的任务"),
        status="planning",
    )

    with pytest.raises(ValueError, match="completed or failed"):
        repository.save(state)

    assert engine.begin_count == 0
    assert engine.connection.calls == []


def test_agent_run_repository_requires_finish_timing() -> None:
    engine = RecordingEngine()
    repository = AgentRunRepository(engine)  # type: ignore[arg-type]
    state = AgentRunState(
        request=AgentRequest(query="缺少结束时间的任务"),
        status="failed",
        error_code="test_failure",
    )

    with pytest.raises(ValueError, match="finish timing"):
        repository.save(state)

    assert engine.begin_count == 0


def test_agent_run_repository_rolls_back_when_one_insert_fails() -> None:
    engine = RecordingEngine(fail_on_call=2)
    repository = AgentRunRepository(engine)  # type: ignore[arg-type]

    with pytest.raises(AgentRunPersistenceError, match="Unable to persist"):
        repository.save(build_finished_state())

    assert engine.transaction is not None
    assert engine.transaction.committed is False
    assert engine.transaction.rolled_back is True
