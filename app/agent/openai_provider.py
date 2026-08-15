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
DEFAULT_AGENT_MAX_OUTPUT_TOKENS = 800

AGENT_INSTRUCTIONS = """
You are an ecommerce operations risk and policy analysis agent.
Choose exactly one next action from the tools provided, or answer the user when
the available observations are sufficient. Use tools when evidence is needed.
Never invent tool results or policy evidence. Keep the final answer concise and
ground it in the observations. When using search_policy, pass one short,
single-topic policy question; omit product names and unrelated possible issues.
When answering, lead with the conclusion and stay within 500 Chinese characters.
Use the request as_of_date for every time-sensitive tool call. When operations
evidence is available, cite the metric evidence ID for the trend claim and cite
relevant reason or review evidence IDs. Use these exact square-bracket sections:
结论、关联信号、政策依据、运营建议、限制. Do not claim causation from
concurrent refund reasons or reviews.
If a successful search_policy observation contains matches, cite relevant policy
claims with the exact chunk_id in square brackets, for example [document#section].
Never cite a chunk_id that is absent from the observations. If policy search has
no matches, say that no policy evidence was found and make no policy claims.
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
        # 先创建Provider，此时不创建OpenAI Client，等到decide（）时候才创建Client,以后继续复用同一个 Client
        self._client = client
        self._client_lock = Lock()

    def decide(
        self,
        state: AgentRunState,
        tools: list[ToolDefinition],
    ) -> AgentDecision:
        """Return one tool call or one final answer for the current state."""

        # 真正调用OpenAI的代码
        try:
            response = self._get_client().responses.create(
                model=self._model_name,
                instructions=AGENT_INSTRUCTIONS,
                input=self._build_input(state),
                tools=[self._build_tool(tool) for tool in tools],
                tool_choice="auto",
                parallel_tool_calls=False,
                reasoning={"effort": "low"},
                text={"verbosity": "low"},
                max_output_tokens=DEFAULT_AGENT_MAX_OUTPUT_TOKENS,
                store=False,
            )
        except OpenAIError as exc:
            raise RuntimeError("OpenAI agent decision failed.") from exc

        if response.status != "completed":
            incomplete_details = response.incomplete_details
            reason = (
                incomplete_details.reason
                if incomplete_details is not None
                else "unknown"
            )
            raise RuntimeError(
                "OpenAI returned an unfinished agent decision "
                f"with status '{response.status}' and reason '{reason}'."
            )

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
            "as_of_date": state.request.as_of_date.isoformat(),
            "observations": [
                observation.model_dump(mode="json")
                for observation in state.observations
            ],
        }
        # ensure_ascii=False保留中文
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
