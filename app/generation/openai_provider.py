import os
from threading import Lock

from openai import OpenAI, OpenAIError


DEFAULT_GENERATION_MODEL = "gpt-5.6-luna"

# 把OpenAI接入统一接口
class OpenAIResponsesProvider:
    """Adapt the OpenAI Responses API to the project generation protocol."""

    def __init__(
        self,
        model_name: str | None = None,
        client: OpenAI | None = None,
    ) -> None:
        self._model_name = model_name or os.getenv(
            "OPENAI_GENERATION_MODEL",
            DEFAULT_GENERATION_MODEL,
        )
        # 延迟创建Client，作用类似于LazyPolicySearchBackend
        self._client = client
        self._client_lock = Lock()

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Generate one concise response with the configured model."""

        try:
            response = self._get_client().responses.create(
                model=self._model_name,
                instructions=system_prompt,
                input=user_prompt,
                reasoning={"effort": "none"},
                max_output_tokens=500,
                store=False,
            )
        except OpenAIError as exc:
            raise RuntimeError("OpenAI text generation failed.") from exc

        output_text = response.output_text.strip()
        if not output_text:
            raise RuntimeError("OpenAI returned an empty text response.")
        return output_text

    def _get_client(self) -> OpenAI:
        if self._client is not None:
            return self._client

        with self._client_lock:
            if self._client is None:
                self._client = OpenAI()

        return self._client
