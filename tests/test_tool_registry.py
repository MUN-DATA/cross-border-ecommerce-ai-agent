from typing import Literal

import pytest
from pydantic import BaseModel, Field, ValidationError

from app.tools.base import BaseTool
from app.tools.registry import (
    ToolAlreadyRegisteredError,
    ToolNotFoundError,
    ToolRegistry,
)


class EchoToolInput(BaseModel):
    text: str = Field(min_length=1)


class EchoToolOutput(BaseModel):
    status: Literal["success"]
    text: str


class EchoTool(BaseTool[EchoToolInput, EchoToolOutput]):
    name = "echo"
    description = "Return the provided text."
    input_schema = EchoToolInput
    output_schema = EchoToolOutput

    def run(self, tool_input: EchoToolInput) -> EchoToolOutput:
        return EchoToolOutput(
            status="success",
            text=tool_input.text,
        )


def test_registry_registers_discovers_and_invokes_tool() -> None:
    registry = ToolRegistry()
    registry.register(EchoTool())

    definitions = registry.list_definitions()
    result = registry.invoke("echo", {"text": "hello"})

    assert len(definitions) == 1
    assert definitions[0].name == "echo"
    assert definitions[0].input_schema["properties"]["text"]["type"] == "string"
    assert result.model_dump() == {
        "status": "success",
        "text": "hello",
    }


def test_registry_rejects_duplicate_tool_name() -> None:
    registry = ToolRegistry()
    registry.register(EchoTool())

    with pytest.raises(ToolAlreadyRegisteredError):
        registry.register(EchoTool())


def test_registry_rejects_unknown_tool_name() -> None:
    registry = ToolRegistry()

    with pytest.raises(ToolNotFoundError):
        registry.invoke("missing_tool", {})


def test_registry_validates_raw_tool_arguments() -> None:
    registry = ToolRegistry()
    registry.register(EchoTool())

    with pytest.raises(ValidationError):
        registry.invoke("echo", {"text": ""})
