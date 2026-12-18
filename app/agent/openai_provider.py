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
    PolicyRetrievalMode,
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
If analyze_product_operations returns insufficient_data, begin the conclusion
with exactly: [结论]样本不足，无法判断退款趋势. If it returns not_found,
begin with exactly: [结论]未找到商品，无法进行运营分析. Do not invent trend,
reason, or review findings for either outcome.
If a successful analyze_product_operations result has evidence_quality=partial
and no cause evidence, use exactly: [关联信号]原因证据不足. Do not infer a
refund reason from the trend alone.
If a successful search_policy observation contains matches, cite relevant policy
claims with the exact chunk_id in square brackets, for example [document#section].
Never cite a chunk_id that is absent from the observations. If policy search has
no matches, use exactly: [政策依据]未检索到当前有效政策，不能给出具体政策结论.
If policy search is unavailable, use exactly: [政策依据]政策检索暂时不可用，不能给出具体政策结论.
""".strip()

AGENTIC_POLICY_INSTRUCTIONS = """
This run explicitly uses bounded agentic policy retrieval. Use
search_policy_agentic instead of search_policy. A sufficient result exposes
selected policy evidence in evidence and its internal retrieval decisions in
trace. Cite exact chunk_id values from evidence. If the result is insufficient,
use exactly: [政策依据]未检索到当前有效政策，不能给出具体政策结论. If it is
error, use exactly: [政策依据]政策检索暂时不可用，不能给出具体政策结论.
Do not repeat or independently rewrite a policy query after this composite Tool
has exhausted its own bounded rewrite budget.
""".strip()

SAFE_TEXT_TO_SQL_INSTRUCTIONS = """
This run explicitly enables safe_text_to_sql for long-tail analytics that the
predefined tools do not cover. Prefer get_product_risk or
analyze_product_operations whenever their fixed contracts answer the request.
Never provide SQL yourself and never ask the Tool to access hidden schema or
sensitive fields. For a success result, base every reported value only on rows
returned by the Tool and cite its exact evidence_id. For rejected, abstained,
or error results, do not infer an answer from the attempted query. For rejected
use exactly: [数据依据]SQL候选未通过安全校验，不能执行. For abstained use
exactly: [数据依据]允许的分析Schema无法回答该问题. For error use exactly:
[数据依据]安全数据查询暂时不可用，不能给出查询结论.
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

    @property
    def model_name(self) -> str:
        """Return the non-secret model identifier used for decisions."""

        return self._model_name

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
                instructions=self._instructions_for(state),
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
        if (
            state.request.policy_retrieval_mode
            == PolicyRetrievalMode.AGENTIC
        ):
            context["policy_retrieval_mode"] = "agentic"
        if state.request.enable_safe_text_to_sql:
            context["safe_text_to_sql_enabled"] = True
        # ensure_ascii=False保留中文
        return json.dumps(context, ensure_ascii=False)

    @staticmethod
    def _instructions_for(state: AgentRunState) -> str:
        instructions = AGENT_INSTRUCTIONS
        if (
            state.request.policy_retrieval_mode
            == PolicyRetrievalMode.AGENTIC
        ):
            instructions = (
                f"{instructions}\n\n{AGENTIC_POLICY_INSTRUCTIONS}"
            )
        if state.request.enable_safe_text_to_sql:
            instructions = (
                f"{instructions}\n\n{SAFE_TEXT_TO_SQL_INSTRUCTIONS}"
            )
        return instructions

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
