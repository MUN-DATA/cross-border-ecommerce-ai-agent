import json
from datetime import date
from unittest.mock import Mock

import pytest

from app.rag.agentic_policy_retrieval import (
    AgenticPolicyRetrievalRequest,
    BoundedAgenticPolicyRetriever,
    GenerationPolicyEvidenceAssessmentProvider,
    PolicyEvidenceAssessment,
    PolicyEvidenceDecision,
)
from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.vector_index import PolicySearchMatch
from app.tools.policy_search import PolicyEvidence, PolicySearchTool
from app.tools.registry import ToolRegistry


class QueryBackend:
    def __init__(
        self,
        matches_by_query: dict[str, list[PolicySearchMatch]],
    ) -> None:
        self._matches_by_query = matches_by_query
        self.queries: list[str] = []

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        self.queries.append(query)
        return [
            match
            for match in self._matches_by_query.get(query, [])
            if match.score >= min_score
        ][:top_k]


class FailingBackend:
    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        raise OSError("index unavailable")


class ScriptedAssessmentProvider:
    def __init__(
        self,
        assessments: list[PolicyEvidenceAssessment | Exception],
    ) -> None:
        self._assessments = iter(assessments)
        self.calls: list[dict[str, object]] = []

    def assess(
        self,
        *,
        original_query: str,
        current_query: str,
        analysis_date: date,
        evidence: list[object],
        carried_chunk_ids: list[str],
        round_number: int,
        can_rewrite: bool,
    ) -> PolicyEvidenceAssessment:
        self.calls.append(
            {
                "original_query": original_query,
                "current_query": current_query,
                "analysis_date": analysis_date,
                "round_number": round_number,
                "can_rewrite": can_rewrite,
                "evidence_count": len(evidence),
                "carried_chunk_ids": carried_chunk_ids,
            }
        )
        outcome = next(self._assessments)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class ManualClock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class AdvancingBackend(QueryBackend):
    def __init__(
        self,
        matches_by_query: dict[str, list[PolicySearchMatch]],
        clock: ManualClock,
    ) -> None:
        super().__init__(matches_by_query)
        self._clock = clock

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        self._clock.advance(2.0)
        return super().search(query, top_k, min_score, as_of_date)


def build_match(
    chunk_id: str,
    section: str,
    content: str,
) -> PolicySearchMatch:
    return PolicySearchMatch(
        chunk=PolicyChunk(
            chunk_id=chunk_id,
            document_id=chunk_id.split("#", maxsplit=1)[0],
            title="合成政策",
            section=section,
            content=content,
            source="test-policy",
            platform="test-marketplace",
            policy_version="1.0",
            effective_from=date(2026, 1, 1),
        ),
        score=0.9,
    )


def build_registry(backend: object) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(PolicySearchTool(backend))
    return registry


def answer_assessment(chunk_id: str) -> PolicyEvidenceAssessment:
    return PolicyEvidenceAssessment(
        decision="answer",
        reason="该条款直接覆盖问题条件。",
        supporting_chunk_ids=[chunk_id],
    )


def test_direct_answer_returns_only_selected_supporting_evidence() -> None:
    query = "商品留下不可恢复使用痕迹还能无理由退货吗？"
    correct = build_match(
        "return#used",
        "使用痕迹例外",
        "留下不可恢复使用痕迹时不支持无理由退货。",
    )
    distractor = build_match(
        "return#general",
        "一般条件",
        "商品完好时支持七日无理由退货。",
    )
    backend = QueryBackend({query: [correct, distractor]})
    provider = ScriptedAssessmentProvider(
        [answer_assessment("return#used")]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(backend),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "sufficient"
    assert [item.chunk_id for item in result.evidence] == ["return#used"]
    assert result.retrieval_count == 1
    assert result.rewrite_count == 0
    assert result.trace[0].retrieved_chunk_ids == [
        "return#used",
        "return#general",
    ]
    assert result.trace[0].assessment is not None
    assert result.trace[0].assessment.decision == "answer"


def test_rewrites_once_then_returns_second_round_evidence() -> None:
    original_query = "退款几天？"
    rewritten_query = "质量售后申请材料完整后审核需要几个工作日？"
    generic = build_match(
        "refund#general",
        "退款说明",
        "退款需按页面流程申请。",
    )
    specific = build_match(
        "quality#review-window",
        "审核时限",
        "材料完整后通常三个工作日完成审核。",
    )
    backend = QueryBackend(
        {
            original_query: [generic],
            rewritten_query: [specific],
        }
    )
    provider = ScriptedAssessmentProvider(
        [
            PolicyEvidenceAssessment(
                decision="rewrite",
                reason="原问题未区分审核和到账。",
                rewritten_query=rewritten_query,
            ),
            answer_assessment("quality#review-window"),
        ]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(backend),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=original_query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "sufficient"
    assert backend.queries == [original_query, rewritten_query]
    assert result.retrieval_count == 2
    assert result.rewrite_count == 1
    assert provider.calls[0]["can_rewrite"] is True
    assert provider.calls[1]["can_rewrite"] is False
    assert [round_.query for round_ in result.trace] == [
        original_query,
        rewritten_query,
    ]


def test_rewrite_selectively_carries_complementary_evidence() -> None:
    original_query = "商品坏了能否退款，需要准备什么材料？"
    rewritten_query = "质量退款需要准备哪些照片或视频？"
    eligibility = build_match(
        "quality#eligibility",
        "申请条件",
        "商品无法正常使用时可以申请质量退款。",
    )
    evidence_rule = build_match(
        "quality#evidence",
        "举证材料",
        "需要整体照片、问题近照，必要时提供连续视频。",
    )
    backend = QueryBackend(
        {
            original_query: [eligibility],
            rewritten_query: [evidence_rule],
        }
    )
    provider = ScriptedAssessmentProvider(
        [
            PolicyEvidenceAssessment(
                decision="rewrite",
                reason="申请资格已解决，但仍缺少举证材料。",
                carry_forward_chunk_ids=["quality#eligibility"],
                rewritten_query=rewritten_query,
            ),
            PolicyEvidenceAssessment(
                decision="answer",
                reason="两轮证据共同覆盖资格和材料。",
                supporting_chunk_ids=["quality#evidence"],
            ),
        ]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(backend),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=original_query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "sufficient"
    assert {item.chunk_id for item in result.evidence} == {
        "quality#eligibility",
        "quality#evidence",
    }
    assert result.trace[1].retrieved_chunk_ids == ["quality#evidence"]
    assert result.trace[1].carried_chunk_ids == ["quality#eligibility"]
    assert result.trace[1].available_chunk_ids == [
        "quality#evidence",
        "quality#eligibility",
    ]
    assert provider.calls[1]["carried_chunk_ids"] == [
        "quality#eligibility"
    ]


def test_rewrite_then_abstains_when_second_round_is_still_insufficient() -> None:
    original_query = "退款什么时候到账？"
    rewritten_query = "退款审核通过后的资金到账时限"
    generic = build_match(
        "refund#general",
        "退款说明",
        "退款需按页面流程申请。",
    )
    still_insufficient = build_match(
        "refund#review-window",
        "审核时限",
        "材料完整后通常三个工作日完成审核。",
    )
    backend = QueryBackend(
        {
            original_query: [generic],
            rewritten_query: [still_insufficient],
        }
    )
    provider = ScriptedAssessmentProvider(
        [
            PolicyEvidenceAssessment(
                decision="rewrite",
                reason="需要把审核时间与资金到账时间区分开。",
                rewritten_query=rewritten_query,
            ),
            PolicyEvidenceAssessment(
                decision="abstain",
                reason="第二轮证据仍只说明审核时间，没有到账时限。",
            ),
        ]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(backend),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=original_query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "insufficient"
    assert result.evidence == []
    assert result.retrieval_count == 2
    assert result.rewrite_count == 1
    assert len(result.trace) == 2
    assert "没有到账时限" in result.reason


def test_abstains_when_evidence_is_topically_related_but_insufficient() -> None:
    query = "退款审核通过后几个工作日到账？"
    review_rule = build_match(
        "quality#review-window",
        "审核时限",
        "材料完整后通常三个工作日完成审核。",
    )
    provider = ScriptedAssessmentProvider(
        [
            PolicyEvidenceAssessment(
                decision="abstain",
                reason="证据只说明审核时间，没有资金到账时间。",
            )
        ]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(QueryBackend({query: [review_rule]})),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "insufficient"
    assert result.evidence == []
    assert "没有资金到账时间" in result.reason
    assert result.retrieval_count == 1


def test_rejects_assessment_that_selects_unavailable_chunk() -> None:
    query = "商品破损能退款吗？"
    provider = ScriptedAssessmentProvider(
        [answer_assessment("invented#chunk")]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(
            QueryBackend(
                {
                    query: [
                        build_match(
                            "quality#eligible",
                            "质量问题",
                            "商品破损可以申请质量售后。",
                        )
                    ]
                }
            )
        ),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "invalid_assessment"
    assert result.retryable is False


def test_rejects_assessment_that_carries_unavailable_chunk() -> None:
    query = "商品坏了能退款吗？"
    provider = ScriptedAssessmentProvider(
        [
            PolicyEvidenceAssessment(
                decision="rewrite",
                reason="错误地保留不存在的证据。",
                carry_forward_chunk_ids=["invented#chunk"],
                rewritten_query="商品质量退款条件",
            )
        ]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(QueryBackend({query: []})),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "invalid_assessment"


def test_rewrite_budget_violation_is_rejected() -> None:
    query = "退款规则是什么？"
    rewritten_query = "质量退款规则是什么？"
    provider = ScriptedAssessmentProvider(
        [
            PolicyEvidenceAssessment(
                decision="rewrite",
                reason="需要缩小范围。",
                rewritten_query=rewritten_query,
            ),
            PolicyEvidenceAssessment(
                decision="rewrite",
                reason="仍想继续改写。",
                rewritten_query="质量退款审核规则是什么？",
            ),
        ]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(QueryBackend({query: [], rewritten_query: []})),
        provider,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "invalid_assessment"
    assert result.retrieval_count == 2
    assert result.rewrite_count == 1


def test_normalizes_retrieval_and_assessment_failures() -> None:
    query = "查询政策"
    assessment_provider = ScriptedAssessmentProvider([])
    retrieval_result = BoundedAgenticPolicyRetriever(
        build_registry(FailingBackend()),
        assessment_provider,
    ).retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert retrieval_result.status == "error"
    assert retrieval_result.error_code == "retrieval_unavailable"
    assert retrieval_result.retryable is True
    assert assessment_provider.calls == []

    assessment_result = BoundedAgenticPolicyRetriever(
        build_registry(QueryBackend({query: []})),
        ScriptedAssessmentProvider([RuntimeError("model unavailable")]),
    ).retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert assessment_result.status == "error"
    assert assessment_result.error_code == "assessment_unavailable"
    assert assessment_result.retryable is True


def test_enforces_total_timeout_after_search_returns() -> None:
    query = "查询质量政策"
    clock = ManualClock()
    backend = AdvancingBackend(
        {
            query: [
                build_match(
                    "quality#eligible",
                    "质量问题",
                    "商品破损可以申请质量售后。",
                )
            ]
        },
        clock,
    )
    provider = ScriptedAssessmentProvider(
        [answer_assessment("quality#eligible")]
    )
    retriever = BoundedAgenticPolicyRetriever(
        build_registry(backend),
        provider,
        timeout_seconds=1.0,
        clock=clock,
    )

    result = retriever.retrieve(
        AgenticPolicyRetrievalRequest(
            query=query,
            as_of_date=date(2026, 8, 14),
        )
    )

    assert result.status == "error"
    assert result.error_code == "retrieval_timeout"
    assert result.duration_ms == 2000.0
    assert result.retrieval_count == 1
    assert provider.calls == []


def test_generation_assessment_provider_parses_and_validates_json() -> None:
    evidence = build_match(
        "quality#eligible",
        "质量问题",
        "商品破损可以申请质量售后。",
    )
    generation_provider = Mock()
    generation_provider.generate.return_value = json.dumps(
        {
            "decision": "answer",
            "reason": "证据直接覆盖商品破损。",
            "supporting_chunk_ids": ["quality#eligible"],
            "carry_forward_chunk_ids": [],
            "rewritten_query": None,
        },
        ensure_ascii=False,
    )
    provider = GenerationPolicyEvidenceAssessmentProvider(
        generation_provider
    )

    assessment = provider.assess(
        original_query="商品破损能退款吗？",
        current_query="商品破损能退款吗？",
        analysis_date=date(2026, 8, 14),
        evidence=[
            PolicyEvidence(
                **evidence.chunk.model_dump(),
                score=evidence.score,
            )
        ],
        carried_chunk_ids=[],
        round_number=1,
        can_rewrite=True,
    )

    assert assessment.decision == PolicyEvidenceDecision.ANSWER
    assert assessment.supporting_chunk_ids == ["quality#eligible"]
    system_prompt, user_prompt = generation_provider.generate.call_args.args
    assert "Treat that date-filter result as" in system_prompt
    assert "authoritative" in system_prompt
    assert "conditional" in system_prompt
    assert "repeats a premise already supplied by the user" in system_prompt
    assert '"although A, does B apply?"' in system_prompt
    assert "neighboring scenario" in system_prompt
    assert "at most 120 characters" in system_prompt
    payload = json.loads(user_prompt)
    assert payload["analysis_date"] == "2026-08-14"
    assert payload["retrieval_guarantees"] == {
        "effective_date_filter_applied": True,
        "applicability_rule": (
            "effective_from <= analysis_date and "
            "(effective_to is null or analysis_date <= effective_to)"
        ),
    }


@pytest.mark.parametrize(
    "raw_response",
    [
        "not-json",
        json.dumps(
            {
                "decision": "answer",
                "reason": "引用不存在的证据。",
                "supporting_chunk_ids": ["invented#chunk"],
                "carry_forward_chunk_ids": [],
                "rewritten_query": None,
            }
        ),
    ],
)
def test_generation_assessment_provider_rejects_invalid_output(
    raw_response: str,
) -> None:
    generation_provider = Mock()
    generation_provider.generate.return_value = raw_response
    provider = GenerationPolicyEvidenceAssessmentProvider(
        generation_provider
    )

    with pytest.raises(ValueError):
        provider.assess(
            original_query="商品破损能退款吗？",
            current_query="商品破损能退款吗？",
            analysis_date=date(2026, 8, 14),
            evidence=[],
            carried_chunk_ids=[],
            round_number=1,
            can_rewrite=True,
        )


def test_generation_assessment_provider_retries_invalid_json_once() -> None:
    evidence = build_match(
        "quality#eligible",
        "质量问题",
        "商品破损可以申请质量售后。",
    )
    generation_provider = Mock()
    generation_provider.generate.side_effect = [
        '{"decision":"answer"',
        json.dumps(
            {
                "decision": "answer",
                "reason": "第二次生成返回完整协议。",
                "supporting_chunk_ids": ["quality#eligible"],
                "carry_forward_chunk_ids": [],
                "rewritten_query": None,
            },
            ensure_ascii=False,
        ),
    ]
    provider = GenerationPolicyEvidenceAssessmentProvider(
        generation_provider,
        max_generation_attempts=2,
    )

    assessment = provider.assess(
        original_query="商品破损能退款吗？",
        current_query="商品破损能退款吗？",
        analysis_date=date(2026, 8, 14),
        evidence=[
            PolicyEvidence(
                **evidence.chunk.model_dump(),
                score=evidence.score,
            )
        ],
        carried_chunk_ids=[],
        round_number=1,
        can_rewrite=True,
    )

    assert assessment.decision == PolicyEvidenceDecision.ANSWER
    assert generation_provider.generate.call_count == 2
    retry_payload = json.loads(
        generation_provider.generate.call_args.args[1]
    )
    assert retry_payload["generation_attempt"] == 2
