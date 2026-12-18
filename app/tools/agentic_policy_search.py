from typing import Protocol

from app.rag.agentic_policy_retrieval import (
    AgenticPolicyRetrievalRequest,
    AgenticPolicyRetrievalResult,
)
from app.tools.base import BaseTool


class AgenticPolicyRetriever(Protocol):
    """Bounded policy-retrieval controller required by the Tool adapter."""

    def retrieve(
        self,
        request: AgenticPolicyRetrievalRequest,
    ) -> AgenticPolicyRetrievalResult:
        """Return one bounded evidence-sufficiency result and its rounds."""


class AgenticPolicySearchTool(
    BaseTool[AgenticPolicyRetrievalRequest, AgenticPolicyRetrievalResult]
):
    """Expose bounded policy retrieval as one application-level Tool call."""

    name = "search_policy_agentic"
    description = (
        "Search policy knowledge with bounded evidence assessment. The Tool "
        "may rewrite once, retrieves at most twice, returns only selected "
        "evidence, and explicitly reports insufficient evidence. Use one "
        "policy question without product names."
    )
    input_schema = AgenticPolicyRetrievalRequest
    output_schema = AgenticPolicyRetrievalResult

    def __init__(self, retriever: AgenticPolicyRetriever) -> None:
        self._retriever = retriever

    def run(
        self,
        tool_input: AgenticPolicyRetrievalRequest,
    ) -> AgenticPolicyRetrievalResult:
        """Run the controller once without outer whole-controller replay."""

        result = self._retriever.retrieve(tool_input)
        if not result.retryable:
            return result
        return result.model_copy(update={"retryable": False})
