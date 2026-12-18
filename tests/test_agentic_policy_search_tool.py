from datetime import date
from time import sleep

from app.agent.contracts import (
    AgentFinalAnswer,
    AgentRequest,
    AgentRunState,
    AgentToolCall,
)
from app.agent.runtime import AgentRuntime
from app.agent.grounding import (
    NO_POLICY_EVIDENCE_STATEMENT,
    POLICY_UNAVAILABLE_STATEMENT,
)
from app.rag.agentic_policy_retrieval import (
    AgenticPolicyRetrievalResult,
    AgenticPolicyRetrievalTraceRound,
    PolicyEvidenceAssessment,
)
from app.tools.agentic_policy_search import AgenticPolicySearchTool
from app.tools.base import ToolDefinition
from app.tools.executor import ToolExecutor
from app.tools.policy_search import PolicyEvidence
from app.tools.registry import ToolRegistry


def build_evidence() -> PolicyEvidence:
    return PolicyEvidence(
        chunk_id="policy-v1#quality",
        document_id="policy-v1",
        title="平台售后政策",
        section="质量问题",
        content="商品存在质量问题时可以申请退款。",
        source="test-policy",
        platform="test-marketplace",
        policy_version="1.0",
        effective_from=date(2026, 1, 1),
        effective_to=None,
        score=0.9,
    )


def build_result(
    *,
    status: str = "sufficient",
    retryable: bool = False,
) -> AgenticPolicyRetrievalResult:
    evidence = build_evidence()
    return AgenticPolicyRetrievalResult(
        status=status,
        evidence=[evidence] if status == "sufficient" else [],
        reason=(
            "证据直接覆盖质量退款条件。"
            if status == "sufficient"
            else "证据不足。"
        ),
        retrieval_count=1,
        rewrite_count=0,
        duration_ms=2.0,
        trace=[
            AgenticPolicyRetrievalTraceRound(
                round_number=1,
                query="质量问题退款政策",
                search_status=("success" if status != "error" else "error"),
                retrieved_chunk_ids=(
                    [evidence.chunk_id] if status != "error" else []
                ),
                available_chunk_ids=(
                    [evidence.chunk_id] if status != "error" else []
                ),
                search_duration_ms=1.0,
                assessment=(
                    PolicyEvidenceAssessment(
                        decision="answer",
                        reason="证据直接覆盖质量退款条件。",
                        supporting_chunk_ids=[evidence.chunk_id],
                    )
                    if status == "sufficient"
                    else None
                ),
                assessment_duration_ms=(
                    1.0 if status == "sufficient" else None
                ),
            )
        ],
        error_code=("retrieval_unavailable" if status == "error" else None),
        retryable=retryable,
    )


class FixedRetriever:
    def __init__(self, result: AgenticPolicyRetrievalResult) -> None:
        self.result = result
        self.call_count = 0

    def retrieve(self, _request) -> AgenticPolicyRetrievalResult:
        self.call_count += 1
        return self.result


class SlowRetriever:
    def retrieve(self, _request) -> AgenticPolicyRetrievalResult:
        sleep(0.05)
        return build_result()


class ScriptedProvider:
    def __init__(self, decisions) -> None:
        self._decisions = iter(decisions)
        self.visible_tools: list[list[str]] = []

    def decide(
        self,
        _state: AgentRunState,
        tools: list[ToolDefinition],
    ):
        self.visible_tools.append([tool.name for tool in tools])
        return next(self._decisions)


def build_registry(result: AgenticPolicyRetrievalResult) -> tuple[
    ToolRegistry,
    FixedRetriever,
]:
    registry = ToolRegistry()
    retriever = FixedRetriever(result)
    registry.register(AgenticPolicySearchTool(retriever))
    return registry, retriever


def test_tool_disables_outer_whole_controller_retry() -> None:
    registry, retriever = build_registry(
        build_result(status="error", retryable=True)
    )

    result = registry.invoke(
        "search_policy_agentic",
        {
            "query": "质量问题退款政策",
            "as_of_date": "2026-08-14",
        },
    )

    assert result.status == "error"
    assert result.error_code == "retrieval_unavailable"
    assert result.retryable is False
    assert retriever.call_count == 1


def test_agentic_mode_runs_composite_tool_and_keeps_round_trace() -> None:
    registry, retriever = build_registry(build_result())
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "质量问题退款政策",
                    "as_of_date": "2026-08-14",
                },
            ),
            AgentFinalAnswer(
                answer="质量问题可申请退款。[policy-v1#quality]"
            ),
        ]
    )
    runtime = AgentRuntime(registry, provider)

    state = runtime.run(
        AgentRequest(
            query="查询质量问题退款政策",
            as_of_date="2026-08-14",
            policy_retrieval_mode="agentic",
        )
    )

    assert state.status == "completed"
    assert retriever.call_count == 1
    assert provider.visible_tools[0] == ["search_policy_agentic"]
    result = state.trace_steps[0].result
    assert result is not None
    assert result["status"] == "sufficient"
    assert result["trace"][0]["assessment"]["decision"] == "answer"
    assert result["trace"][0]["retrieved_chunk_ids"] == [
        "policy-v1#quality"
    ]


def test_standard_mode_rejects_hidden_agentic_tool() -> None:
    registry, retriever = build_registry(build_result())
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "质量问题退款政策",
                    "as_of_date": "2026-08-14",
                },
            )
        ]
    )
    runtime = AgentRuntime(registry, provider)

    state = runtime.run(
        AgentRequest(
            query="默认模式不能使用复合检索工具",
            as_of_date="2026-08-14",
        )
    )

    assert state.status == "failed"
    assert state.error_code == "tool_not_allowed"
    assert retriever.call_count == 0


def test_agentic_insufficient_result_requires_explicit_refusal() -> None:
    registry, _ = build_registry(build_result(status="insufficient"))
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "质量问题退款政策",
                    "as_of_date": "2026-08-14",
                },
            ),
            AgentFinalAnswer(answer="没有找到相关政策。"),
        ]
    )

    state = AgentRuntime(registry, provider).run(
        AgentRequest(
            query="查询不存在的政策",
            as_of_date="2026-08-14",
            policy_retrieval_mode="agentic",
        )
    )

    assert state.status == "failed"
    assert state.error_code == "invalid_final_answer"


def test_agentic_budget_exhaustion_allows_explicit_refusal() -> None:
    first_round = AgenticPolicyRetrievalTraceRound(
        round_number=1,
        query="退款什么时候到账",
        search_status="success",
        retrieved_chunk_ids=["policy-v1#quality"],
        available_chunk_ids=["policy-v1#quality"],
        search_duration_ms=1.0,
        assessment=PolicyEvidenceAssessment(
            decision="rewrite",
            reason="需要区分审核和到账。",
            rewritten_query="退款审核完成后的到账时限",
        ),
        assessment_duration_ms=1.0,
    )
    second_round = AgenticPolicyRetrievalTraceRound(
        round_number=2,
        query="退款审核完成后的到账时限",
        search_status="no_results",
        search_duration_ms=1.0,
        assessment=PolicyEvidenceAssessment(
            decision="abstain",
            reason="两轮检索后仍无到账时限证据。",
        ),
        assessment_duration_ms=1.0,
    )
    result = AgenticPolicyRetrievalResult(
        status="insufficient",
        reason="两轮检索后仍无到账时限证据。",
        retrieval_count=2,
        rewrite_count=1,
        duration_ms=4.0,
        trace=[first_round, second_round],
    )
    registry, _ = build_registry(result)
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "退款什么时候到账",
                    "as_of_date": "2026-08-14",
                },
            ),
            AgentFinalAnswer(answer=NO_POLICY_EVIDENCE_STATEMENT),
        ]
    )

    state = AgentRuntime(registry, provider).run(
        AgentRequest(
            query="退款什么时候到账",
            as_of_date="2026-08-14",
            policy_retrieval_mode="agentic",
        )
    )

    assert state.status == "completed"
    assert state.trace_steps[0].result is not None
    assert state.trace_steps[0].result["retrieval_count"] == 2
    assert state.trace_steps[0].result["rewrite_count"] == 1


def test_agentic_dependency_failure_degrades_without_outer_retry() -> None:
    registry, retriever = build_registry(
        build_result(status="error", retryable=True)
    )
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "质量问题退款政策",
                    "as_of_date": "2026-08-14",
                },
            ),
            AgentFinalAnswer(answer=POLICY_UNAVAILABLE_STATEMENT),
        ]
    )

    state = AgentRuntime(registry, provider).run(
        AgentRequest(
            query="查询质量问题退款政策",
            as_of_date="2026-08-14",
            policy_retrieval_mode="agentic",
        )
    )

    assert state.status == "completed"
    assert retriever.call_count == 1
    assert len(state.trace_steps[0].attempts) == 1
    assert state.trace_steps[0].result is not None
    assert state.trace_steps[0].result["retryable"] is False


def test_agentic_mode_rejects_unobserved_policy_citation() -> None:
    registry, _ = build_registry(build_result())
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "质量问题退款政策",
                    "as_of_date": "2026-08-14",
                },
            ),
            AgentFinalAnswer(answer="可以退款。[policy-v1#invented]"),
        ]
    )

    state = AgentRuntime(registry, provider).run(
        AgentRequest(
            query="查询质量问题退款政策",
            as_of_date="2026-08-14",
            policy_retrieval_mode="agentic",
        )
    )

    assert state.status == "failed"
    assert state.error_code == "invalid_final_answer"


def test_agentic_composite_tool_obeys_outer_wait_timeout() -> None:
    registry = ToolRegistry()
    registry.register(AgenticPolicySearchTool(SlowRetriever()))
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "质量问题退款政策",
                    "as_of_date": "2026-08-14",
                },
            )
        ]
    )
    runtime = AgentRuntime(
        registry,
        provider,
        tool_executor=ToolExecutor(registry, timeout_seconds=0.001),
    )

    state = runtime.run(
        AgentRequest(
            query="检查复合工具等待超时",
            as_of_date="2026-08-14",
            policy_retrieval_mode="agentic",
        )
    )

    assert state.status == "failed"
    assert state.error_code == "tool_timeout"
    assert state.observations == []


def test_agentic_mode_rejects_mismatched_analysis_date() -> None:
    registry, retriever = build_registry(build_result())
    provider = ScriptedProvider(
        [
            AgentToolCall(
                tool_name="search_policy_agentic",
                arguments={
                    "query": "质量问题退款政策",
                    "as_of_date": "2026-08-13",
                },
            )
        ]
    )

    state = AgentRuntime(registry, provider).run(
        AgentRequest(
            query="检查统一分析日期",
            as_of_date="2026-08-14",
            policy_retrieval_mode="agentic",
        )
    )

    assert state.status == "failed"
    assert state.error_code == "invalid_tool_time_scope"
    assert retriever.call_count == 0
