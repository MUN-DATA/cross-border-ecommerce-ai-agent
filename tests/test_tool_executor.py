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


def build_executor(timeout_seconds: float) -> ToolExecutor:
    registry = ToolRegistry()
    registry.register(WaitTool())
    return ToolExecutor(registry, timeout_seconds=timeout_seconds)


def test_tool_executor_returns_completed_tool_result() -> None:
    executor = build_executor(timeout_seconds=0.1)

    result = executor.execute("wait", {"delay_seconds": 0.0})

    assert result == WaitToolResult()


def test_tool_executor_raises_when_tool_exceeds_timeout() -> None:
    executor = build_executor(timeout_seconds=0.001)

    with pytest.raises(ToolTimeoutError, match="exceeded"):
        executor.execute("wait", {"delay_seconds": 0.05})


def test_tool_executor_rejects_non_positive_timeout() -> None:
    registry = ToolRegistry()

    with pytest.raises(ValueError, match="greater than zero"):
        ToolExecutor(registry, timeout_seconds=0)
