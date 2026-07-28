from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, Generic, TypeVar

from pydantic import BaseModel


ToolInput = TypeVar("ToolInput", bound=BaseModel)
ToolOutput = TypeVar("ToolOutput", bound=BaseModel)


class ToolDefinition(BaseModel):
    """Metadata used to discover a registered tool and its data contract."""

    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class BaseTool(ABC, Generic[ToolInput, ToolOutput]):
    """Shared contract implemented by every callable project tool."""

    name: str
    description: str
    input_schema: type[ToolInput]
    output_schema: type[ToolOutput]

    def definition(self) -> ToolDefinition:
        """Return machine-readable metadata for tool discovery."""

        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.input_schema.model_json_schema(),
            output_schema=self.output_schema.model_json_schema(),
        )

    def invoke(self, arguments: Mapping[str, Any]) -> ToolOutput:
        """Validate raw arguments, run the tool, and validate its result."""

        tool_input = self.input_schema.model_validate(dict(arguments))
        result = self.run(tool_input)
        return self.output_schema.model_validate(result)

    @abstractmethod
    def run(self, tool_input: ToolInput) -> ToolOutput:
        """Execute the tool using already validated input."""

