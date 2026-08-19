import pytest

from app.agent.contracts import AgentObservation
from app.agent.grounding import (
    INSUFFICIENT_DATA_CONCLUSION,
    NO_POLICY_EVIDENCE_STATEMENT,
    PARTIAL_CAUSE_EVIDENCE_STATEMENT,
    POLICY_UNAVAILABLE_STATEMENT,
    PRODUCT_NOT_FOUND_CONCLUSION,
    normalize_observed_citation_format,
    validate_final_answer,
    validate_grounded_citations,
    validate_policy_citations,
)


def build_policy_observation(
    chunk_ids: list[str],
) -> AgentObservation:
    return AgentObservation(
        step_number=1,
        tool_name="search_policy",
        arguments={"query": "商品质量问题如何退款？"},
        result={
            "status": "success" if chunk_ids else "no_results",
            "matches": [
                {"chunk_id": chunk_id}
                for chunk_id in chunk_ids
            ],
        },
    )


def test_policy_citation_accepts_retrieved_chunk_id() -> None:
    observations = [build_policy_observation(["policy-v1#quality"])]

    validate_policy_citations(
        "质量问题可以申请退款。[policy-v1#quality]",
        observations,
    )


def test_policy_citation_rejects_missing_citation() -> None:
    observations = [build_policy_observation(["policy-v1#quality"])]

    with pytest.raises(ValueError, match="omitted"):
        validate_policy_citations("质量问题可以申请退款。", observations)


def test_policy_citation_rejects_unknown_chunk_id() -> None:
    observations = [build_policy_observation(["policy-v1#quality"])]

    with pytest.raises(ValueError, match="not retrieved"):
        validate_policy_citations(
            "质量问题可以申请退款。[policy-v1#invented]",
            observations,
        )


def test_policy_citation_allows_no_results_without_policy_claim() -> None:
    observations = [build_policy_observation([])]

    validate_policy_citations(
        "未找到相关政策证据，暂不提供具体政策结论。",
        observations,
    )


def build_operations_observation(
    *,
    status: str = "success",
    evidence_quality: str = "partial",
) -> AgentObservation:
    return AgentObservation(
        step_number=1,
        tool_name="analyze_product_operations",
        arguments={
            "sku": "SKU-001",
            "window_days": 30,
            "as_of_date": "2026-08-14",
        },
        result={
            "status": status,
            "evidence_quality": evidence_quality,
            "evidence": (
                [
                    {
                        "evidence_id": (
                            "data:product-operations:"
                            "SKU-001:2026-08-14:trend"
                        ),
                        "evidence_type": "metric",
                    },
                    {
                        "evidence_id": "data:review:10",
                        "evidence_type": "review",
                    },
                ]
                if status == "success"
                else []
            ),
        },
    )


def test_grounding_accepts_observed_operations_metric() -> None:
    validate_grounded_citations(
        (
            "退款申请率上升30个百分点。"
            "[data:product-operations:SKU-001:2026-08-14:trend]"
        ),
        [build_operations_observation()],
    )


def test_grounding_rejects_missing_operations_metric_citation() -> None:
    with pytest.raises(ValueError, match="omitted required"):
        validate_grounded_citations(
            "退款申请率上升30个百分点。",
            [build_operations_observation()],
        )


def test_grounding_rejects_unobserved_data_evidence() -> None:
    with pytest.raises(ValueError, match="not observed"):
        validate_grounded_citations(
            "出现质量问题。[data:review:999]",
            [build_operations_observation(status="insufficient_data")],
        )


def test_grounding_requires_both_data_and_policy_evidence() -> None:
    observations = [
        build_operations_observation(),
        build_policy_observation(["policy-v1#quality"]),
    ]

    validate_grounded_citations(
        (
            "退款率上升，质量问题可按政策申请退款。"
            "[data:product-operations:SKU-001:2026-08-14:trend]"
            "[policy-v1#quality]"
        ),
        observations,
    )

    with pytest.raises(ValueError, match="omitted retrieved policy"):
        validate_grounded_citations(
            (
                "退款率上升。"
                "[data:product-operations:SKU-001:2026-08-14:trend]"
            ),
            observations,
        )


def test_citation_normalization_repairs_only_observed_ids() -> None:
    metric_id = "data:product-operations:SKU-001:2026-08-14:trend"
    observations = [
        build_operations_observation(),
        build_policy_observation(["policy-v1#quality"]),
    ]

    normalized = normalize_observed_citation_format(
        (
            f"趋势证据[ {metric_id} ]，政策证据"
            "[政策证据ID]policy-v1#quality，未知证据"
            "[数据证据ID]data:review:999。"
        ),
        observations,
    )

    assert f"[{metric_id}]" in normalized
    assert "[policy-v1#quality]" in normalized
    assert "[数据证据ID]data:review:999" in normalized


def test_grounding_requires_cause_evidence_when_quality_is_sufficient() -> None:
    observation = build_operations_observation(
        evidence_quality="sufficient"
    )
    metric_id = "data:product-operations:SKU-001:2026-08-14:trend"

    with pytest.raises(ValueError, match="omitted required operations cause"):
        validate_grounded_citations(
            f"退款率上升且差评出现异常。[{metric_id}]",
            [observation],
        )

    validate_grounded_citations(
        f"退款率上升且差评出现异常。[{metric_id}][data:review:10]",
        [observation],
    )


def test_operations_answer_requires_fixed_sections() -> None:
    citation = "[data:product-operations:SKU-001:2026-08-14:trend]"

    validate_final_answer(
        (
            f"[结论]退款申请率上升。{citation}\n"
            "[关联信号]出现连接问题。\n"
            "[政策依据]尚未检索政策。\n"
            "[运营建议]优先检查批次。\n"
            "[限制]同期信号不证明因果。"
        ),
        [build_operations_observation()],
    )

    with pytest.raises(ValueError, match="omitted required sections"):
        validate_final_answer(
            f"退款申请率上升。{citation}",
            [build_operations_observation()],
        )


def build_refusal_answer(conclusion: str, policy_statement: str) -> str:
    return (
        f"{conclusion}。\n"
        "[关联信号]没有足够数据支持关联信号。\n"
        f"{policy_statement}。\n"
        "[运营建议]建议核对商品和数据范围。\n"
        "[限制]当前证据不足。"
    )


@pytest.mark.parametrize(
    ("status", "required_conclusion"),
    [
        ("insufficient_data", INSUFFICIENT_DATA_CONCLUSION),
        ("not_found", PRODUCT_NOT_FOUND_CONCLUSION),
    ],
)
def test_operations_answer_accepts_required_refusal_language(
    status: str,
    required_conclusion: str,
) -> None:
    validate_final_answer(
        build_refusal_answer(
            required_conclusion,
            "[政策依据]本任务未检索政策",
        ),
        [build_operations_observation(status=status)],
    )


@pytest.mark.parametrize("status", ["insufficient_data", "not_found"])
def test_operations_answer_rejects_unsupported_strong_conclusion(
    status: str,
) -> None:
    with pytest.raises(ValueError, match="did not"):
        validate_final_answer(
            build_refusal_answer(
                "[结论]退款率明显上升，建议立即下架",
                "[政策依据]本任务未检索政策",
            ),
            [build_operations_observation(status=status)],
        )


def test_operations_answer_requires_no_policy_evidence_statement() -> None:
    observations = [
        build_operations_observation(),
        build_policy_observation([]),
    ]
    metric_id = "data:product-operations:SKU-001:2026-08-14:trend"
    answer = (
        f"[结论]退款率上升。[{metric_id}]\n"
        "[关联信号]当前只有趋势证据。\n"
        f"{NO_POLICY_EVIDENCE_STATEMENT}。\n"
        "[运营建议]建议人工核查适用规则。\n"
        "[限制]不能形成具体政策结论。"
    )

    validate_final_answer(answer, observations)

    with pytest.raises(ValueError, match="no-policy-evidence"):
        validate_final_answer(
            answer.replace(
                NO_POLICY_EVIDENCE_STATEMENT,
                "[政策依据]该商品可以直接退款",
            ),
            observations,
        )


def test_policy_only_answer_requires_no_policy_evidence_statement() -> None:
    observations = [build_policy_observation([])]

    validate_final_answer(
        f"{NO_POLICY_EVIDENCE_STATEMENT}。建议人工核查。",
        observations,
    )

    with pytest.raises(ValueError, match="no-policy-evidence"):
        validate_final_answer(
            "[政策依据]该商品符合退款政策。",
            observations,
        )


def test_operations_answer_requires_policy_unavailable_statement() -> None:
    policy_error = AgentObservation(
        step_number=2,
        tool_name="search_policy",
        arguments={"query": "质量问题", "as_of_date": "2026-08-14"},
        result={
            "status": "error",
            "error_code": "retrieval_unavailable",
            "retryable": True,
        },
    )
    metric_id = "data:product-operations:SKU-001:2026-08-14:trend"
    answer = (
        f"[结论]退款率上升。[{metric_id}]\n"
        "[关联信号]当前只有趋势证据。\n"
        f"{POLICY_UNAVAILABLE_STATEMENT}。\n"
        "[运营建议]待检索恢复后核查政策。\n"
        "[限制]政策依赖当前不可用。"
    )

    validate_final_answer(
        answer,
        [build_operations_observation(), policy_error],
    )


def test_operations_answer_requires_partial_cause_evidence_disclosure() -> None:
    observation = build_operations_observation(
        evidence_quality="partial"
    ).model_copy(
        update={
            "result": {
                "status": "success",
                "evidence_quality": "partial",
                "evidence": [
                    {
                        "evidence_id": (
                            "data:product-operations:"
                            "SKU-009:2026-08-14:trend"
                        ),
                        "evidence_type": "metric",
                    }
                ],
            }
        }
    )
    metric_id = "data:product-operations:SKU-009:2026-08-14:trend"
    answer = (
        f"[结论]退款率下降30个百分点。[{metric_id}]\n"
        f"{PARTIAL_CAUSE_EVIDENCE_STATEMENT}。\n"
        "[政策依据]本任务未检索政策。\n"
        "[运营建议]继续收集原因与评论。\n"
        "[限制]不能判断下降原因。"
    )

    validate_final_answer(answer, [observation])

    with pytest.raises(ValueError, match="missing cause evidence"):
        validate_final_answer(
            answer.replace(
                PARTIAL_CAUSE_EVIDENCE_STATEMENT,
                "[关联信号]主要原因是质量问题",
            ),
            [observation],
        )
