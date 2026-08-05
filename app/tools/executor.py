from collections.abc import Mapping
from concurrent.futures import (
    ThreadPoolExecutor,
    TimeoutError as FutureTimeoutError,
)
from typing import Any

from pydantic import BaseModel

from app.tools.registry import ToolRegistry


DEFAULT_TOOL_TIMEOUT_SECONDS = 30.0


class ToolTimeoutError(TimeoutError):
    """Raised when one tool call exceeds its configured wait time."""


class ToolExecutor:
    """Execute registered tools with one shared timeout policy."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        timeout_seconds: float = DEFAULT_TOOL_TIMEOUT_SECONDS,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero.")

        self._tool_registry = tool_registry
        self._timeout_seconds = timeout_seconds

    def execute(
        self,
        name: str,
        arguments: Mapping[str, Any],
    ) -> BaseModel:
        """Invoke one tool and stop waiting after the configured timeout."""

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
