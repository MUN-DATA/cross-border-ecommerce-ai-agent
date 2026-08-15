import pytest

from app.agent.contracts import AgentObservation
from app.agent.grounding import (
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
