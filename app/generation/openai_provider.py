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
        max_output_tokens: int = 500,
    ) -> None:
        if max_output_tokens <= 0:
            raise ValueError("max_output_tokens must be greater than zero.")
        self._model_name = model_name or os.getenv(
            "OPENAI_GENERATION_MODEL",
            DEFAULT_GENERATION_MODEL,
        )
        self._max_output_tokens = max_output_tokens
        # 延迟创建Client，作用类似于LazyPolicySearchBackend
        self._client = client
        self._client_lock = Lock()
        self._usage_lock = Lock()
        self._request_count = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._total_tokens = 0

    @property
    def model_name(self) -> str:
        """Return the configured non-secret model identifier."""

        return self._model_name

    @property
    def max_output_tokens(self) -> int:
        """Return the configured generation output budget."""

        return self._max_output_tokens

    def usage_snapshot(self) -> dict[str, int]:
        """Return aggregate non-secret request and token counts."""

        with self._usage_lock:
            return {
                "request_count": self._request_count,
                "input_tokens": self._input_tokens,
                "output_tokens": self._output_tokens,
                "total_tokens": self._total_tokens,
            }

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Generate one concise response with the configured model."""

        with self._usage_lock:
            self._request_count += 1
        try:
            response = self._get_client().responses.create(
                model=self._model_name,
                instructions=system_prompt,
                input=user_prompt,
                reasoning={"effort": "none"},
                max_output_tokens=self._max_output_tokens,
                store=False,
            )
        except OpenAIError as exc:
            raise RuntimeError("OpenAI text generation failed.") from exc

        usage = getattr(response, "usage", None)
        if usage is not None:
            input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
            output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
            total_tokens = int(
                getattr(
                    usage,
                    "total_tokens",
                    input_tokens + output_tokens,
                )
                or 0
            )
            with self._usage_lock:
                self._input_tokens += input_tokens
                self._output_tokens += output_tokens
                self._total_tokens += total_tokens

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
