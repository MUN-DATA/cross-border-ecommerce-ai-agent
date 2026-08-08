import json

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from app.agent.contracts import AgentRunState, AgentRunStatus
from app.agent.persistence import AgentRunPersistenceError


INSERT_AGENT_RUN = text(
    """
    INSERT INTO agent_runs (
        run_id,
        query,
        status,
        started_at,
        finished_at,
        duration_ms,
        final_answer,
        error_code,
        message
    ) VALUES (
        :run_id,
        :query,
        :status,
        :started_at,
        :finished_at,
        :duration_ms,
        :final_answer,
        :error_code,
        :message
    )
    """
)

INSERT_TRACE_STEP = text(
    """
    INSERT INTO agent_trace_steps (
        run_id,
        step_number,
        decision_type,
        tool_name,
        arguments,
        result,
        decision_duration_ms,
        tool_duration_ms,
        status,
        error_code
    ) VALUES (
        :run_id,
        :step_number,
        :decision_type,
        :tool_name,
        CAST(:arguments AS JSONB),
        CAST(:result AS JSONB),
        :decision_duration_ms,
        :tool_duration_ms,
        :status,
        :error_code
    )
    """
)

INSERT_TRACE_ATTEMPT = text(
    """
    INSERT INTO agent_trace_attempts (
        run_id,
        step_number,
        attempt_number,
        duration_ms,
        status,
        error_code
    ) VALUES (
        :run_id,
        :step_number,
        :attempt_number,
        :duration_ms,
        :status,
        :error_code
    )
    """
)


class AgentRunRepository:
    """Persist one finished Agent Run and its complete Trace atomically."""

    def __init__(self, database_engine: Engine) -> None:
        self._database_engine = database_engine

    def save(self, state: AgentRunState) -> None:
        """Insert one terminal Run, its Steps, and Attempts in one transaction."""

        self._validate_terminal_state(state)

        try:
            with self._database_engine.begin() as connection:
                self._insert_state(connection, state)
        except SQLAlchemyError as exc:
            raise AgentRunPersistenceError(
                "Unable to persist the Agent Run."
            ) from exc

    @staticmethod
    def _insert_state(
        connection: Connection,
        state: AgentRunState,
    ) -> None:
        connection.execute(
            INSERT_AGENT_RUN,
            {
                "run_id": state.run_id,
                "query": state.request.query,
                "status": state.status.value,
                "started_at": state.started_at,
                "finished_at": state.finished_at,
                "duration_ms": state.duration_ms,
                "final_answer": state.final_answer,
                "error_code": state.error_code,
                "message": state.message,
            },
        )

        for step in state.trace_steps:
            connection.execute(
                INSERT_TRACE_STEP,
                {
                    "run_id": state.run_id,
                    "step_number": step.step_number,
                    "decision_type": step.decision_type,
                    "tool_name": step.tool_name,
                    "arguments": json.dumps(
                        step.arguments,
                        ensure_ascii=False,
                    ),
                    "result": (
                        json.dumps(step.result, ensure_ascii=False)
                        if step.result is not None
                        else None
                    ),
                    "decision_duration_ms": step.decision_duration_ms,
                    "tool_duration_ms": step.tool_duration_ms,
                    "status": step.status,
                    "error_code": step.error_code,
                },
            )

            for attempt in step.attempts:
                connection.execute(
                    INSERT_TRACE_ATTEMPT,
                    {
                        "run_id": state.run_id,
                        "step_number": step.step_number,
                        "attempt_number": attempt.attempt_number,
                        "duration_ms": attempt.duration_ms,
                        "status": attempt.status,
                        "error_code": attempt.error_code,
                    },
                )

    @staticmethod
    def _validate_terminal_state(state: AgentRunState) -> None:
        if state.status not in {
            AgentRunStatus.COMPLETED,
            AgentRunStatus.FAILED,
        }:
            raise ValueError("Only a completed or failed Agent Run can be saved.")
        if state.finished_at is None or state.duration_ms is None:
            raise ValueError("A saved Agent Run must contain finish timing.")
