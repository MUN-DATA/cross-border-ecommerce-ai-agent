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
INSUFFICIENT_DATA_CONCLUSION = "[结论]样本不足，无法判断退款趋势"
PRODUCT_NOT_FOUND_CONCLUSION = "[结论]未找到商品，无法进行运营分析"
NO_POLICY_EVIDENCE_STATEMENT = (
    "[政策依据]未检索到当前有效政策，不能给出具体政策结论"
)
POLICY_UNAVAILABLE_STATEMENT = (
    "[政策依据]政策检索暂时不可用，不能给出具体政策结论"
)
PARTIAL_CAUSE_EVIDENCE_STATEMENT = "[关联信号]原因证据不足"
TEXT_TO_SQL_REJECTED_STATEMENT = (
    "[数据依据]SQL候选未通过安全校验，不能执行"
)
TEXT_TO_SQL_ABSTAINED_STATEMENT = (
    "[数据依据]允许的分析Schema无法回答该问题"
)
TEXT_TO_SQL_UNAVAILABLE_STATEMENT = (
    "[数据依据]安全数据查询暂时不可用，不能给出查询结论"
)
_CITATION_LABELS = ("数据证据ID", "政策证据ID")
_POLICY_TOOL_NAMES = {"search_policy", "search_policy_agentic"}


def normalize_observed_citation_format(
    answer: str,
    observations: list[AgentObservation],
) -> str:
    """Canonicalize syntax only for evidence observed in the current Run."""

    observed_ids = {
        chunk_id
        for observation in observations
        if observation.tool_name in _POLICY_TOOL_NAMES
        for chunk_id in _extract_chunk_ids(observation)
    }
    observed_ids.update(
        evidence_id
        for observation in observations
        if observation.tool_name == "analyze_product_operations"
        for evidence_id, _ in _extract_data_evidence(observation)
    )
    normalized = answer
    for evidence_id in sorted(observed_ids, key=len, reverse=True):
        escaped_id = re.escape(evidence_id)
        normalized = re.sub(
            rf"\[\s*{escaped_id}\s*\]",
            f"[{evidence_id}]",
            normalized,
        )
        for label in _CITATION_LABELS:
            normalized = re.sub(
                rf"\[{re.escape(label)}\]\s*{escaped_id}",
                f"[{evidence_id}]",
                normalized,
            )
    return normalized


def validate_final_answer(
    answer: str,
    observations: list[AgentObservation],
) -> None:
    """Validate citations and the V2 operations-answer structure."""

    validate_grounded_citations(answer, observations)
    _validate_business_outcome_language(answer, observations)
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
        if observation.tool_name in _POLICY_TOOL_NAMES
        for chunk_id in _extract_chunk_ids(observation)
    }
    allowed_data_evidence = {
        evidence_id: evidence_type
        for observation in observations
        if observation.tool_name == "analyze_product_operations"
        for evidence_id, evidence_type in _extract_data_evidence(observation)
    }
    allowed_data_evidence.update(
        evidence
        for observation in observations
        if observation.tool_name == "safe_text_to_sql"
        for evidence in _extract_text_to_sql_evidence(observation)
    )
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
        if evidence_type in {"metric", "text_to_sql_result"}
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


def _validate_business_outcome_language(
    answer: str,
    observations: list[AgentObservation],
) -> None:
    """Require deterministic refusal language for non-success outcomes."""

    operations_statuses = {
        observation.result.get("status")
        for observation in observations
        if observation.tool_name == "analyze_product_operations"
    }
    if (
        "insufficient_data" in operations_statuses
        and INSUFFICIENT_DATA_CONCLUSION not in answer
    ):
        raise InvalidPolicyCitationError(
            "Final answer did not refuse an unsupported operations trend."
        )
    if (
        "not_found" in operations_statuses
        and PRODUCT_NOT_FOUND_CONCLUSION not in answer
    ):
        raise InvalidPolicyCitationError(
            "Final answer did not report that the product was not found."
        )

    has_partial_operations_without_cause = any(
        observation.tool_name == "analyze_product_operations"
        and observation.result.get("status") == "success"
        and observation.result.get("evidence_quality") == "partial"
        and not any(
            evidence_type in {"refund_reason", "review"}
            for _, evidence_type in _extract_data_evidence(observation)
        )
        for observation in observations
    )
    if (
        has_partial_operations_without_cause
        and PARTIAL_CAUSE_EVIDENCE_STATEMENT not in answer
    ):
        raise InvalidPolicyCitationError(
            "Final answer did not disclose missing cause evidence."
        )

    policy_statuses = {
        _normalized_policy_status(observation)
        for observation in observations
        if observation.tool_name in _POLICY_TOOL_NAMES
    }
    if (
        "no_results" in policy_statuses
        and NO_POLICY_EVIDENCE_STATEMENT not in answer
    ):
        raise InvalidPolicyCitationError(
            "Final answer made no explicit no-policy-evidence statement."
        )
    if (
        "error" in policy_statuses
        and POLICY_UNAVAILABLE_STATEMENT not in answer
    ):
        raise InvalidPolicyCitationError(
            "Final answer made no explicit policy-unavailable statement."
        )

    text_to_sql_statuses = {
        observation.result.get("status")
        for observation in observations
        if observation.tool_name == "safe_text_to_sql"
    }
    required_statements = {
        "rejected": TEXT_TO_SQL_REJECTED_STATEMENT,
        "abstained": TEXT_TO_SQL_ABSTAINED_STATEMENT,
        "error": TEXT_TO_SQL_UNAVAILABLE_STATEMENT,
    }
    for result_status, statement in required_statements.items():
        if result_status in text_to_sql_statuses and statement not in answer:
            raise InvalidPolicyCitationError(
                "Final answer omitted the Safe Text-to-SQL outcome boundary."
            )


def _normalized_policy_status(observation: AgentObservation) -> str | None:
    status = observation.result.get("status")
    if observation.tool_name == "search_policy_agentic":
        if status == "sufficient":
            return "success"
        if status == "insufficient":
            return "no_results"
    return status if isinstance(status, str) else None


def _extract_chunk_ids(observation: AgentObservation) -> set[str]:
    if observation.tool_name == "search_policy":
        if observation.result.get("status") != "success":
            return set()
        evidence = observation.result.get("matches")
    elif observation.tool_name == "search_policy_agentic":
        if observation.result.get("status") != "sufficient":
            return set()
        evidence = observation.result.get("evidence")
    else:
        return set()

    if not isinstance(evidence, list):
        return set()

    chunk_ids: set[str] = set()
    for match in evidence:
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


def _extract_text_to_sql_evidence(
    observation: AgentObservation,
) -> set[tuple[str, str]]:
    if observation.result.get("status") != "success":
        return set()
    evidence_id = observation.result.get("evidence_id")
    if not isinstance(evidence_id, str) or not evidence_id.startswith(
        "data:text2sql:"
    ):
        return set()
    return {(evidence_id, "text_to_sql_result")}
