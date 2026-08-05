import pytest

from app.agent.contracts import AgentObservation
from app.agent.grounding import validate_policy_citations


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
