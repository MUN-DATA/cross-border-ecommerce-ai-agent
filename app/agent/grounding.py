import re

from app.agent.contracts import AgentObservation


CITATION_PATTERN = re.compile(
    r"\[((?:data:[^\[\]\s]+)|(?:[^\[\]\s]+#[^\[\]\s]+))\]"
)
POLICY_CITATION_PATTERN = re.compile(
    r"\[([^\[\]\s]+#[^\[\]\s]+)\]"
)


class InvalidPolicyCitationError(ValueError):
    """Raised when a final answer does not cite retrieved policy evidence."""


REQUIRED_OPERATIONS_ANSWER_SECTIONS = (
    "结论",
    "关联信号",
    "政策依据",
    "运营建议",
    "限制",
)


def validate_final_answer(
    answer: str,
    observations: list[AgentObservation],
) -> None:
    """Validate citations and the V2 operations-answer structure."""

    validate_grounded_citations(answer, observations)
    has_operations_observation = any(
        observation.tool_name == "analyze_product_operations"
        for observation in observations
    )
    if not has_operations_observation:
        return

    missing_sections = [
        section
        for section in REQUIRED_OPERATIONS_ANSWER_SECTIONS
        if f"[{section}]" not in answer
    ]
    if missing_sections:
        raise InvalidPolicyCitationError(
            "Final operations answer omitted required sections."
        )


def validate_policy_citations(
    answer: str,
    observations: list[AgentObservation],
) -> None:
    """Backward-compatible entry point for all current grounding checks."""

    validate_grounded_citations(answer, observations)


def validate_grounded_citations(
    answer: str,
    observations: list[AgentObservation],
) -> None:
    """Validate data and policy citations against this Run's observations."""

    allowed_chunk_ids = {
        chunk_id
        for observation in observations
        if observation.tool_name == "search_policy"
        for chunk_id in _extract_chunk_ids(observation)
    }
    allowed_data_evidence = {
        evidence_id: evidence_type
        for observation in observations
        if observation.tool_name == "analyze_product_operations"
        for evidence_id, evidence_type in _extract_data_evidence(observation)
    }
    cited_ids = set(CITATION_PATTERN.findall(answer))
    cited_data_ids = {
        citation for citation in cited_ids if citation.startswith("data:")
    }
    cited_chunk_ids = cited_ids - cited_data_ids

    unknown_chunk_ids = cited_chunk_ids - allowed_chunk_ids
    if unknown_chunk_ids:
        raise InvalidPolicyCitationError(
            "Final answer cited policy evidence that was not retrieved."
        )

    if allowed_chunk_ids and not cited_chunk_ids:
        raise InvalidPolicyCitationError(
            "Final answer omitted retrieved policy citations."
        )

    unknown_data_ids = cited_data_ids - set(allowed_data_evidence)
    if unknown_data_ids:
        raise InvalidPolicyCitationError(
            "Final answer cited data evidence that was not observed."
        )

    required_metric_ids = {
        evidence_id
        for evidence_id, evidence_type in allowed_data_evidence.items()
        if evidence_type == "metric"
    }
    if required_metric_ids and not required_metric_ids <= cited_data_ids:
        raise InvalidPolicyCitationError(
            "Final answer omitted required operations metric evidence."
        )

    requires_cause_evidence = any(
        observation.tool_name == "analyze_product_operations"
        and observation.result.get("status") == "success"
        and observation.result.get("evidence_quality") == "sufficient"
        for observation in observations
    )
    cause_evidence_ids = {
        evidence_id
        for evidence_id, evidence_type in allowed_data_evidence.items()
        if evidence_type in {"refund_reason", "review"}
    }
    if (
        requires_cause_evidence
        and cause_evidence_ids
        and not cause_evidence_ids & cited_data_ids
    ):
        raise InvalidPolicyCitationError(
            "Final answer omitted required operations cause evidence."
        )


def _extract_chunk_ids(observation: AgentObservation) -> set[str]:
    if observation.result.get("status") != "success":
        return set()

    matches = observation.result.get("matches")
    if not isinstance(matches, list):
        return set()

    chunk_ids: set[str] = set()
    for match in matches:
        if not isinstance(match, dict):
            continue
        chunk_id = match.get("chunk_id")
        if isinstance(chunk_id, str) and chunk_id:
            chunk_ids.add(chunk_id)
    return chunk_ids


def _extract_data_evidence(
    observation: AgentObservation,
) -> set[tuple[str, str]]:
    if observation.result.get("status") != "success":
        return set()

    evidence = observation.result.get("evidence")
    if not isinstance(evidence, list):
        return set()

    extracted: set[tuple[str, str]] = set()
    for item in evidence:
        if not isinstance(item, dict):
            continue
        evidence_id = item.get("evidence_id")
        evidence_type = item.get("evidence_type")
        if (
            isinstance(evidence_id, str)
            and evidence_id.startswith("data:")
            and isinstance(evidence_type, str)
        ):
            extracted.add((evidence_id, evidence_type))
    return extracted
