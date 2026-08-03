import json
import os
from threading import Lock
from typing import Any

from openai import OpenAI, OpenAIError

from app.agent.contracts import (
    AgentDecision,
    AgentFinalAnswer,
    AgentRunState,
    AgentToolCall,
)
from app.tools.base import ToolDefinition


DEFAULT_AGENT_MODEL = "gpt-5.6-luna"

AGENT_INSTRUCTIONS = """
You are a cross-border ecommerce analysis agent.
Choose exactly one next action from the tools provided, or answer the user when
the available observations are sufficient. Use tools when evidence is needed.
Never invent tool results or policy evidence. Keep the final answer concise and
ground it in the observations.
""".strip()


class OpenAIAgentDecisionProvider:
    """Use OpenAI tool calling to choose one next Agent action."""

    def __init__(
        self,
        model_name: str | None = None,
        client: OpenAI | None = None,
    ) -> None:
        # 允许使用外部模型--没有传入就读取环境变量--环境变量也没有配置，则用gpt-5.6-luna
        self._model_name = model_name or os.getenv(
            "OPENAI_AGENT_MODEL",
            DEFAULT_AGENT_MODEL,
        )
        # client是专门用来和 OpenAI 服务器建立网络连接、发送 API 请求的那个连接对象/工具人
        self._client = client
        self._client_lock = Lock()

    def decide(
        self,
        state: AgentRunState,
        tools: list[ToolDefinition],
    ) -> AgentDecision:
        """Return one tool call or one final answer for the current state."""

        try:
            response = self._get_client().responses.create(
                model=self._model_name,
                instructions=AGENT_INSTRUCTIONS,
                input=self._build_input(state),
                tools=[self._build_tool(tool) for tool in tools],
                tool_choice="auto",
                parallel_tool_calls=False,
                reasoning={"effort": "low"},
                max_output_tokens=500,
                store=False,
            )
        except OpenAIError as exc:
            raise RuntimeError("OpenAI agent decision failed.") from exc

        tool_calls = [
            item
            for item in response.output
            if item.type == "function_call"
        ]
        if len(tool_calls) > 1:
            raise RuntimeError("OpenAI returned multiple tool calls.")

        if tool_calls:
            tool_call = tool_calls[0]
            try:
                arguments = json.loads(tool_call.arguments)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    "OpenAI returned invalid tool arguments."
                ) from exc

            if not isinstance(arguments, dict):
                raise RuntimeError("OpenAI tool arguments must be an object.")

            return AgentToolCall(
                tool_name=tool_call.name,
                arguments=arguments,
            )

        output_text = response.output_text.strip()
        if not output_text:
            raise RuntimeError("OpenAI returned an empty agent decision.")

        return AgentFinalAnswer(answer=output_text)

    @staticmethod
    def _build_input(state: AgentRunState) -> str:
        context = {
            "user_query": state.request.query,
            "observations": [
                observation.model_dump(mode="json")
                for observation in state.observations
            ],
        }
        return json.dumps(context, ensure_ascii=False)

    @staticmethod
    def _build_tool(tool: ToolDefinition) -> dict[str, Any]:
        return {
            "type": "function",
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.input_schema,
            "strict": False,
        }

    def _get_client(self) -> OpenAI:
        if self._client is not None:
            return self._client

        with self._client_lock:
            if self._client is None:
                self._client = OpenAI()

        return self._client
