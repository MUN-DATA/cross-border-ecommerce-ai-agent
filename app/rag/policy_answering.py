import re
from datetime import date
from typing import Annotated, Literal, Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.tools.policy_search import PolicyEvidence, PolicySearchToolResult
from app.tools.registry import ToolRegistry
from app.business_time import current_business_date


class TextGenerationProvider(Protocol):
    """Generate text from one system instruction and user prompt."""

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Return one generated text response."""


class PolicyRAGRequest(BaseModel):
    """Validated input for one fixed policy RAG workflow."""

    model_config = ConfigDict(extra="forbid")

    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=2,
            max_length=500,
        ),
    ]
    top_k: int = Field(default=3, ge=1, le=10)
    as_of_date: date = Field(default_factory=current_business_date)

    @model_validator(mode="after")
    def reject_future_analysis_date(self) -> "PolicyRAGRequest":
        if self.as_of_date > current_business_date():
            raise ValueError("as_of_date must not be in the future")
        return self


class PolicyCitation(BaseModel):
    """One retrieved source explicitly referenced by the answer."""

    chunk_id: str
    title: str
    section: str
    source: str
    platform: str
    policy_version: str
    effective_from: date
    effective_to: date | None


class PolicyRAGResult(BaseModel):
    """Grounded-answer outcome with validated policy citations."""

    status: Literal["success", "no_evidence", "error"]
    answer: str | None = None
    citations: list[PolicyCitation] = Field(default_factory=list)
    error_code: Literal[
        "policy_evidence_not_found",
        "retrieval_unavailable",
        "generation_unavailable",
        "invalid_citation",
    ] | None = None
    message: str | None = None
    retryable: bool = False


class PolicyRAGService:
    """Retrieve once, generate once, and validate answer citations."""

    _SYSTEM_PROMPT = (
        "Answer only from the supplied policy evidence. "
        "Answer in the same language as the question. "
        "Cite supporting evidence with its exact chunk ID in square brackets. "
        "Do not invent policy terms or citation IDs."
    )

    def __init__(
        self,
        tool_registry: ToolRegistry,
        generation_provider: TextGenerationProvider,
    ) -> None:
        self._tool_registry = tool_registry
        self._generation_provider = generation_provider

    def answer(self, request: PolicyRAGRequest) -> PolicyRAGResult:
        """Run the fixed policy retrieval-and-answer workflow."""

        # model_validate()再次确认Registry返回的结果符不符合PolicySearchToolResult格式
        search_result = PolicySearchToolResult.model_validate(
            self._tool_registry.invoke(
                "search_policy",
                {
                    "query": request.query,
                    "top_k": request.top_k,
                    "as_of_date": request.as_of_date,
                },
            )
        )

        if search_result.status == "error":
            return PolicyRAGResult(
                status="error",
                error_code="retrieval_unavailable",
                message=search_result.message,
                retryable=search_result.retryable,
            )

        if search_result.status == "no_results":
            return PolicyRAGResult(
                status="no_evidence",
                error_code="policy_evidence_not_found",
                message="No relevant policy evidence was found.",
            )

        user_prompt = self._build_user_prompt(
            request.query,
            search_result.matches,
        )
        try:
            answer = self._generation_provider.generate(
                self._SYSTEM_PROMPT,
                user_prompt,
            ).strip()
        except (OSError, RuntimeError, ValueError):
            return PolicyRAGResult(
                status="error",
                error_code="generation_unavailable",
                message="Unable to generate a policy answer.",
                retryable=True,
            )

        citations = self._validated_citations(
            answer,
            search_result.matches,
        )
        if citations is None:
            return PolicyRAGResult(
                status="error",
                error_code="invalid_citation",
                message="Generated answer did not contain valid citations.",
            )

        return PolicyRAGResult(
            status="success",
            answer=answer,
            citations=citations,
        )

    # 解决幻视问题，是RAG 中的 Grounding，让模型的回答受检索证据约束。
    @staticmethod
    def _build_user_prompt(
        query: str,
        evidence: list[PolicyEvidence],
    ) -> str:
        evidence_text = "\n\n".join(
            (
                f"[{item.chunk_id}]\n"
                f"Document: {item.title}\n"
                f"Section: {item.section}\n"
                f"Platform: {item.platform}\n"
                f"Version: {item.policy_version}\n"
                f"Effective: {item.effective_from} to "
                f"{item.effective_to or 'open-ended'}\n"
                f"Policy: {item.content}"
            )
            for item in evidence
        )
        return f"Question:\n{query}\n\nPolicy evidence:\n{evidence_text}"

    # 引用校验
    @staticmethod
    def _validated_citations(
        answer: str,
        evidence: list[PolicyEvidence],
    ) -> list[PolicyCitation] | None:
        cited_ids = set(re.findall(r"\[([^\[\]]+)\]", answer))
        evidence_by_id = {
            item.chunk_id: item
            for item in evidence
        }

        if not cited_ids or not cited_ids <= set(evidence_by_id):
            return None

        return [
            PolicyCitation(
                chunk_id=item.chunk_id,
                title=item.title,
                section=item.section,
                source=item.source,
                platform=item.platform,
                policy_version=item.policy_version,
                effective_from=item.effective_from,
                effective_to=item.effective_to,
            )
            for item in evidence
            if item.chunk_id in cited_ids
        ]
