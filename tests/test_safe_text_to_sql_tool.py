from datetime import datetime, timezone
from uuid import UUID

import pytest
from pydantic import BaseModel

from app.agent.contracts import (
    AgentFinalAnswer,
    AgentObservation,
    AgentRequest,
    AgentRunState,
    AgentToolCall,
)
from app.agent.grounding import (
    TEXT_TO_SQL_ABSTAINED_STATEMENT,
    TEXT_TO_SQL_REJECTED_STATEMENT,
    TEXT_TO_SQL_UNAVAILABLE_STATEMENT,
    validate_final_answer,
)
from app.agent.runtime import AgentRuntime
from app.text_to_sql.service import SafeTextToSQLResult
from app.text_to_sql.tracing import TextToSQLTrace
from app.tools.base import BaseTool, ToolDefinition
from app.tools.executor import ToolExecutor
from app.tools.safe_text_to_sql import (
    SafeTextToSQLRequest,
    SafeTextToSQLTool,
    SafeTextToSQLToolResult,
)
from app.tools.registry import ToolRegistry


TRACE_ID = UUID("00000000-0000-0000-0000-000000000123")
EVIDENCE_ID = f"data:text2sql:{TRACE_ID}"


def build_trace(*, status: str = "success") -> TextToSQLTrace:
    now = datetime(2026, 9, 13, tzinfo=timezone.utc)
    return TextToSQLTrace(
        trace_id=TRACE_ID,
        started_at=now,
        finished_at=now,
        duration_ms=2.0,
        question_sha256="a" * 64,
        provider_name="fixed",
        model_name="none",
        generation_status="completed",
        generation_duration_ms=1.0,
        generation_attempts=1,
        candidate_decision="generate",
        candidate_sql_redacted=(
            "SELECT sku FROM text2sql_analytics.products "
            "LIMIT '[REDACTED]'"
        ),
        candidate_sql_sha256="b" * 64,
        candidate_sql_length=60,
        validation_decision="allow",
        execution_status=status,
        execution_error_code=(
            "database_unavailable" if status == "error" else None
        ),
        row_count=1 if status == "success" else 0,
    )


class FixedService:
    def __init__(self, result: SafeTextToSQLResult) -> None:
        self.result = result
        self.call_count = 0

    def run(self, _request: SafeTextToSQLRequest) -> SafeTextToSQLResult:
        self.call_count += 1
        return self.result


class MarkerInput(BaseModel):
    value: str


class MarkerResult(BaseModel):
    status: str = "success"


class ControlledTool(BaseTool[MarkerInput, MarkerResult]):
    name = "controlled_analytics"
    description = "A predefined controlled analytics tool."
    input_schema = MarkerInput
    output_schema = MarkerResult

    def run(self, _tool_input: MarkerInput) -> MarkerResult:
        return MarkerResult()


class ScriptedProvider:
    def __init__(self, decisions) -> None:
        self._decisions = iter(decisions)
        self.visible_tools: list[list[str]] = []

    def decide(
        self,
        _state: AgentRunState,
        tools: list[ToolDefinition],
    ):
        self.visible_tools.append([tool.name for tool in tools])
        return next(self._decisions)


def build_success_service() -> FixedService:
    return FixedService(
        SafeTextToSQLResult(
            status="success",
            columns=["sku"],
            rows=[{"sku": "SKU-001"}],
            row_count=1,
            trace=build_trace(),
            persistence_status="persisted",
        )
    )


def test_tool_adds_citable_result_id_without_exposing_raw_sql() -> None:
    service = build_success_service()
    tool = SafeTextToSQLTool(service)

    result = tool.invoke({"question": "列出一个商品"})

    assert result.status == "success"
    assert result.evidence_id == EVIDENCE_ID
    assert result.rows == [{"sku": "SKU-001"}]
    assert "SKU-001" not in result.trace.candidate_sql_redacted
    assert service.call_count == 1


def test_unconfigured_tool_fails_before_any_model_or_database_call() -> None:
    result = SafeTextToSQLTool(None).invoke({"question": "列出一个商品"})

    assert result.status == "error"
    assert result.error_code == "safe_text_to_sql_not_configured"
    assert result.trace is None
    assert result.persistence_status == "not_run"


def test_outer_executor_does_not_replay_whole_safe_sql_service() -> None:
    service = FixedService(
        SafeTextToSQLResult(
            status="error",
            error_code="database_unavailable",
            trace=build_trace(status="error"),
            persistence_status="persisted",
        )
    )
    registry = ToolRegistry()
    registry.register(SafeTextToSQLTool(service))

    outcome = ToolExecutor(
        registry,
        max_retries=2,
        retry_delay_seconds=0,
    ).execute("safe_text_to_sql", {"question": "列出一个商品"})

    assert outcome.result.status == "error"
    assert len(outcome.attempts) == 1
    assert service.call_count == 1


def test_default_mode_hides_safe_text_to_sql_but_keeps_controlled_tool() -> None:
    registry = ToolRegistry()
    registry.register(ControlledTool())
    service = build_success_service()
    registry.register(SafeTextToSQLTool(service))
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="safe_text_to_sql",
                arguments={"question": "列出一个商品"},
            )
        ]
    )

    state = AgentRuntime(registry, provider).run(
        AgentRequest(query="默认不启用长尾SQL")
    )

    assert state.status == "failed"
    assert state.error_code == "tool_not_allowed"
    assert provider.visible_tools[0] == ["controlled_analytics"]
    assert service.call_count == 0


def test_enabled_mode_runs_safe_sql_and_requires_its_evidence_id() -> None:
    registry = ToolRegistry()
    registry.register(ControlledTool())
    service = build_success_service()
    registry.register(SafeTextToSQLTool(service))
    private_tool_question = "列出内部允许视图中的一个商品"
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="safe_text_to_sql",
                arguments={"question": private_tool_question},
            ),
            AgentFinalAnswer(answer=f"结果是SKU-001。[{EVIDENCE_ID}]"),
        ]
    )

    state = AgentRuntime(registry, provider).run(
        AgentRequest(
            query="执行长尾商品分析",
            enable_safe_text_to_sql=True,
        )
    )

    assert state.status == "completed"
    assert provider.visible_tools[0] == [
        "controlled_analytics",
        "safe_text_to_sql",
    ]
    assert state.observations[0].arguments.keys() == {"question_sha256"}
    assert private_tool_question not in state.observations[0].model_dump_json()
    assert private_tool_question not in state.trace_steps[0].model_dump_json()


def test_success_without_text_to_sql_evidence_citation_is_rejected() -> None:
    observation = AgentObservation(
        step_number=1,
        tool_name="safe_text_to_sql",
        arguments={"question_sha256": "a" * 64},
        result=SafeTextToSQLToolResult(
            status="success",
            columns=["sku"],
            rows=[{"sku": "SKU-001"}],
            row_count=1,
            evidence_id=EVIDENCE_ID,
            trace=build_trace(),
            persistence_status="persisted",
        ).model_dump(mode="json"),
    )

    with pytest.raises(ValueError):
        validate_final_answer("结果是SKU-001。", [observation])


@pytest.mark.parametrize(
    ("status", "statement"),
    [
        ("rejected", TEXT_TO_SQL_REJECTED_STATEMENT),
        ("abstained", TEXT_TO_SQL_ABSTAINED_STATEMENT),
        ("error", TEXT_TO_SQL_UNAVAILABLE_STATEMENT),
    ],
)
def test_non_success_status_requires_exact_boundary_statement(
    status: str,
    statement: str,
) -> None:
    observation = AgentObservation(
        step_number=1,
        tool_name="safe_text_to_sql",
        arguments={"question_sha256": "a" * 64},
        result={"status": status},
    )

    with pytest.raises(ValueError):
        validate_final_answer("无法查询。", [observation])
    validate_final_answer(statement, [observation])
