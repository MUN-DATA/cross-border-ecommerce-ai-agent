from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.generation.openai_provider import OpenAIResponsesProvider


def test_openai_provider_uses_responses_api_and_returns_text() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        output_text="  基于政策证据的回答。  ",
        usage=SimpleNamespace(
            input_tokens=120,
            output_tokens=20,
            total_tokens=140,
        ),
    )
    provider = OpenAIResponsesProvider(
        model_name="test-model",
        client=client,
    )

    result = provider.generate("system rules", "user evidence")

    assert result == "基于政策证据的回答。"
    assert provider.model_name == "test-model"
    assert provider.max_output_tokens == 500
    assert provider.usage_snapshot() == {
        "request_count": 1,
        "input_tokens": 120,
        "output_tokens": 20,
        "total_tokens": 140,
    }
    client.responses.create.assert_called_once_with(
        model="test-model",
        instructions="system rules",
        input="user evidence",
        reasoning={"effort": "none"},
        max_output_tokens=500,
        store=False,
    )


def test_openai_provider_rejects_empty_response() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(output_text="   ")
    provider = OpenAIResponsesProvider(
        model_name="test-model",
        client=client,
    )

    with pytest.raises(RuntimeError, match="empty text response"):
        provider.generate("system rules", "user evidence")

    assert provider.usage_snapshot()["request_count"] == 1


def test_openai_provider_accepts_a_larger_output_budget() -> None:
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(output_text="{}")
    provider = OpenAIResponsesProvider(
        model_name="test-model",
        client=client,
        max_output_tokens=1000,
    )

    provider.generate("system rules", "user evidence")

    assert provider.max_output_tokens == 1000
    assert (
        client.responses.create.call_args.kwargs["max_output_tokens"]
        == 1000
    )


def test_openai_provider_rejects_non_positive_output_budget() -> None:
    with pytest.raises(ValueError, match="greater than zero"):
        OpenAIResponsesProvider(max_output_tokens=0)
