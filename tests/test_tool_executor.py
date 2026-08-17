from time import sleep
from typing import Literal

import pytest
from pydantic import BaseModel

from app.tools.base import BaseTool
from app.tools.executor import ToolExecutor, ToolTimeoutError
from app.tools.registry import ToolRegistry


class WaitToolInput(BaseModel):
    delay_seconds: float


class WaitToolResult(BaseModel):
    status: Literal["success"] = "success"


class WaitTool(BaseTool[WaitToolInput, WaitToolResult]):
    name = "wait"
    description = "Wait for a requested duration."
    input_schema = WaitToolInput
    output_schema = WaitToolResult

    def run(self, tool_input: WaitToolInput) -> WaitToolResult:
        sleep(tool_input.delay_seconds)
        return WaitToolResult()


class RetryToolResult(BaseModel):
    status: Literal["success", "error"]
    error_code: str | None = None
    retryable: bool = False


class RetryTool(BaseTool[WaitToolInput, RetryToolResult]):
    name = "retry_tool"
    description = "Fail transiently before returning success."
    input_schema = WaitToolInput
    output_schema = RetryToolResult

    def __init__(self, failures_before_success: int) -> None:
        self._failures_before_success = failures_before_success
        self.call_count = 0

    def run(self, tool_input: WaitToolInput) -> RetryToolResult:
        self.call_count += 1
        if self.call_count <= self._failures_before_success:
            return RetryToolResult(
                status="error",
                error_code="temporary_unavailable",
                retryable=True,
            )
        return RetryToolResult(status="success")


def build_executor(timeout_seconds: float) -> ToolExecutor:
    registry = ToolRegistry()
    registry.register(WaitTool())
    return ToolExecutor(registry, timeout_seconds=timeout_seconds)


def test_tool_executor_returns_completed_tool_result() -> None:
    executor = build_executor(timeout_seconds=0.1)

    outcome = executor.execute("wait", {"delay_seconds": 0.0})

    assert outcome.result == WaitToolResult()
    assert len(outcome.attempts) == 1
    assert outcome.attempts[0].attempt_number == 1
    assert outcome.attempts[0].retryable is False


def test_tool_executor_exposes_reproducible_non_secret_configuration() -> None:
    executor = ToolExecutor(
        ToolRegistry(),
        timeout_seconds=4.0,
        max_retries=2,
        retry_delay_seconds=0.5,
    )

    assert executor.evaluation_configuration() == {
        "timeout_seconds": 4.0,
        "max_retries": 2,
        "retry_delay_seconds": 0.5,
    }


def test_tool_executor_raises_when_tool_exceeds_timeout() -> None:
    executor = build_executor(timeout_seconds=0.001)

    with pytest.raises(ToolTimeoutError, match="exceeded"):
        executor.execute("wait", {"delay_seconds": 0.05})


def test_tool_executor_rejects_non_positive_timeout() -> None:
    registry = ToolRegistry()

    with pytest.raises(ValueError, match="greater than zero"):
        ToolExecutor(registry, timeout_seconds=0)


def test_tool_executor_retries_explicit_transient_result() -> None:
    registry = ToolRegistry()
    tool = RetryTool(failures_before_success=1)
    registry.register(tool)
    executor = ToolExecutor(
        registry,
        max_retries=1,
        retry_delay_seconds=0,
    )

    outcome = executor.execute("retry_tool", {"delay_seconds": 0.0})

    assert outcome.result == RetryToolResult(status="success")
    assert tool.call_count == 2
    assert [attempt.attempt_number for attempt in outcome.attempts] == [1, 2]
    assert [attempt.retryable for attempt in outcome.attempts] == [True, False]
    assert outcome.attempts[0].error_code == "temporary_unavailable"


def test_tool_executor_stops_after_retry_limit() -> None:
    registry = ToolRegistry()
    tool = RetryTool(failures_before_success=2)
    registry.register(tool)
    executor = ToolExecutor(
        registry,
        max_retries=1,
        retry_delay_seconds=0,
    )

    outcome = executor.execute("retry_tool", {"delay_seconds": 0.0})

    assert outcome.result == RetryToolResult(
        status="error",
        error_code="temporary_unavailable",
        retryable=True,
    )
    assert tool.call_count == 2
    assert len(outcome.attempts) == 2


def test_tool_executor_does_not_retry_non_retryable_result() -> None:
    registry = ToolRegistry()
    tool = RetryTool(failures_before_success=0)
    registry.register(tool)
    executor = ToolExecutor(
        registry,
        max_retries=3,
        retry_delay_seconds=0,
    )

    outcome = executor.execute("retry_tool", {"delay_seconds": 0.0})

    assert outcome.result == RetryToolResult(status="success")
    assert tool.call_count == 1
    assert len(outcome.attempts) == 1


def test_tool_executor_rejects_negative_retry_limit() -> None:
    registry = ToolRegistry()

    with pytest.raises(ValueError, match="zero or greater"):
        ToolExecutor(registry, max_retries=-1)


def test_tool_executor_waits_once_before_retry() -> None:
    registry = ToolRegistry()
    tool = RetryTool(failures_before_success=1)
    registry.register(tool)
    delays: list[float] = []
    executor = ToolExecutor(
        registry,
        max_retries=1,
        retry_delay_seconds=0.25,
        sleeper=delays.append,
    )

    outcome = executor.execute("retry_tool", {"delay_seconds": 0.0})

    assert outcome.result == RetryToolResult(status="success")
    assert delays == [0.25]


def test_tool_executor_rejects_negative_retry_delay() -> None:
    registry = ToolRegistry()

    with pytest.raises(ValueError, match="retry_delay_seconds"):
        ToolExecutor(registry, retry_delay_seconds=-0.1)
