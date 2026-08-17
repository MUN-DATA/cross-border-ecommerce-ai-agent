from collections.abc import Mapping
from concurrent.futures import (
    ThreadPoolExecutor,
    TimeoutError as FutureTimeoutError,
)
from dataclasses import dataclass
from time import perf_counter, sleep
from typing import Any, Callable

from pydantic import BaseModel

from app.tools.registry import ToolRegistry


DEFAULT_TOOL_TIMEOUT_SECONDS = 30.0
DEFAULT_TOOL_MAX_RETRIES = 1
DEFAULT_TOOL_RETRY_DELAY_SECONDS = 0.1


class ToolTimeoutError(TimeoutError):
    """Raised when one tool call exceeds its configured wait time."""


@dataclass(frozen=True)
class ToolExecutionAttempt:
    """Timing and outcome metadata for one executor attempt."""

    attempt_number: int
    duration_ms: float
    retryable: bool
    error_code: str | None


@dataclass(frozen=True)
class ToolExecutionOutcome:
    """Final tool result plus all attempts used to obtain it."""

    result: BaseModel
    attempts: tuple[ToolExecutionAttempt, ...]


class ToolExecutor:
    """Execute registered tools with one shared timeout policy."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        timeout_seconds: float = DEFAULT_TOOL_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_TOOL_MAX_RETRIES,
        retry_delay_seconds: float = DEFAULT_TOOL_RETRY_DELAY_SECONDS,
        sleeper: Callable[[float], None] = sleep,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero.")
        if max_retries < 0:
            raise ValueError("max_retries must be zero or greater.")
        if retry_delay_seconds < 0:
            raise ValueError(
                "retry_delay_seconds must be zero or greater."
            )

        self._tool_registry = tool_registry
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._retry_delay_seconds = retry_delay_seconds
        self._sleeper = sleeper

    def evaluation_configuration(self) -> dict[str, float | int]:
        """Expose non-secret execution limits for reproducible reports."""

        return {
            "timeout_seconds": self._timeout_seconds,
            "max_retries": self._max_retries,
            "retry_delay_seconds": self._retry_delay_seconds,
        }

    def execute(
        self,
        name: str,
        arguments: Mapping[str, Any],
    ) -> ToolExecutionOutcome:
        """Invoke one tool with bounded retries for explicit transient errors."""

        attempts: list[ToolExecutionAttempt] = []
        max_attempts = self._max_retries + 1

        for attempt_number in range(1, max_attempts + 1):
            if attempt_number > 1 and self._retry_delay_seconds > 0:
                self._sleeper(self._retry_delay_seconds)
            attempt_started = perf_counter()
            result = self._invoke_once(name, arguments)
            retryable = getattr(result, "retryable", False) is True
            attempts.append(
                ToolExecutionAttempt(
                    attempt_number=attempt_number,
                    duration_ms=(perf_counter() - attempt_started) * 1000,
                    retryable=retryable,
                    error_code=getattr(result, "error_code", None),
                )
            )
            if not retryable or attempt_number == max_attempts:
                return ToolExecutionOutcome(
                    result=result,
                    attempts=tuple(attempts),
                )

        raise RuntimeError("Tool retry loop ended without a result.")

    def _invoke_once(
        self,
        name: str,
        arguments: Mapping[str, Any],
    ) -> BaseModel:
        """Invoke one attempt and stop waiting after the configured timeout."""

        worker_pool = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="agent-tool",
        )
        future = worker_pool.submit(
            self._tool_registry.invoke,
            name,
            dict(arguments),
        )
        try:
            return future.result(timeout=self._timeout_seconds)
        except FutureTimeoutError as exc:
            future.cancel()
            raise ToolTimeoutError(
                f"Tool '{name}' exceeded {self._timeout_seconds} seconds."
            ) from exc
        finally:
            worker_pool.shutdown(wait=False, cancel_futures=True)
