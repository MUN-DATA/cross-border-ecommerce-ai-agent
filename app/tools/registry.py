from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from app.tools.base import BaseTool, ToolDefinition


class ToolAlreadyRegisteredError(ValueError):
    """Raised when two tools try to use the same public name."""


class ToolNotFoundError(LookupError):
    """Raised when a caller requests an unknown tool name."""


class ToolRegistry:
    """Register, discover, and invoke tools through one controlled entry point."""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool[Any, Any]] = {}  #此时Registry内部先创建一个空字典

    def register(self, tool: BaseTool[Any, Any]) -> None:
        """Register one tool while preventing ambiguous duplicate names."""

        if tool.name in self._tools:
            raise ToolAlreadyRegisteredError(
                f"Tool '{tool.name}' is already registered."
            )

        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool[Any, Any]:
        """Return a registered tool by name."""

        try:
            return self._tools[name]
        except KeyError as exc:
            raise ToolNotFoundError(
                f"Tool '{name}' is not registered."
            ) from exc

    def list_definitions(self) -> list[ToolDefinition]:
        """Return stable, machine-readable definitions for all tools."""

        return [
            self._tools[name].definition()
            for name in sorted(self._tools)
        ]

    def invoke(
        self,
        name: str,
        arguments: Mapping[str, Any],
    ) -> BaseModel:
        """Find a tool by name and invoke it with validated arguments."""

        return self.get(name).invoke(arguments)
