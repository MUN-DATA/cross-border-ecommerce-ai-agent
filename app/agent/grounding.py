import re

from app.agent.contracts import AgentObservation


POLICY_CITATION_PATTERN = re.compile(
    r"\[([^\[\]\s]+#[^\[\]\s]+)\]"
)


class InvalidPolicyCitationError(ValueError):
    """Raised when a final answer does not cite retrieved policy evidence."""


def validate_policy_citations(
    answer: str,
    observations: list[AgentObservation],
) -> None:
    """Require policy citations to come from successful search observations."""

    allowed_chunk_ids = {
        chunk_id
        for observation in observations
        if observation.tool_name == "search_policy"
        for chunk_id in _extract_chunk_ids(observation)
    }
    cited_chunk_ids = set(POLICY_CITATION_PATTERN.findall(answer))

    unknown_chunk_ids = cited_chunk_ids - allowed_chunk_ids
    if unknown_chunk_ids:
        raise InvalidPolicyCitationError(
            "Final answer cited policy evidence that was not retrieved."
        )

    if allowed_chunk_ids and not cited_chunk_ids:
        raise InvalidPolicyCitationError(
            "Final answer omitted retrieved policy citations."
        )


def _extract_chunk_ids(observation: AgentObservation) -> set[str]:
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
