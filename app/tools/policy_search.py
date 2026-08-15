from datetime import date
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.retrieval.vector_index import PolicySearchMatch
from app.tools.base import BaseTool


DEFAULT_POLICY_MIN_SCORE = 0.64


# 跟InMemoryPolicyIndex协议一致，检索对象只要符合这个格式的search（）方法，就可以传入PolicySearchTool
class PolicySearchBackend(Protocol):
    """Search interface required by the policy tool."""

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Return policy matches ordered by relevance."""

# 与ProductRiskToolInput安全策略一致，定义调用Tool时，外部调用方允许传入的数据格式
class PolicySearchToolInput(BaseModel):
    """Validated arguments accepted by the policy-search tool."""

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
    as_of_date: date

# 保留证据来源
class PolicyEvidence(BaseModel):
    """One citable policy passage returned to a tool caller."""

    chunk_id: str
    document_id: str
    title: str
    section: str
    content: str
    source: str
    platform: str
    policy_version: str
    effective_from: date
    effective_to: date | None
    score: float = Field(ge=-1.0, le=1.0)

# 返回的三种结果
class PolicySearchToolResult(BaseModel):
    """Structured policy-search outcome for API and future Agent callers."""

    status: Literal["success", "no_results", "error"]
    matches: list[PolicyEvidence] = Field(default_factory=list)
    error_code: Literal[
        "policy_evidence_not_found",
        "retrieval_unavailable",
    ] | None = None
    message: str | None = None
    retryable: bool = False


class PolicySearchTool(
    BaseTool[PolicySearchToolInput, PolicySearchToolResult]
):
    """Retrieve citable policy passages for one natural-language query."""

    name = "search_policy"
    description = (
        "Search policy knowledge effective on the supplied analysis date and "
        "return the most relevant cited passages. Use one concise, "
        "single-topic policy question without product names."
    )
    input_schema = PolicySearchToolInput
    output_schema = PolicySearchToolResult

    def __init__(
        self,
        search_backend: PolicySearchBackend,
        min_score: float = DEFAULT_POLICY_MIN_SCORE,
    ) -> None:
        if not -1.0 <= min_score <= 1.0:
            raise ValueError("min_score must be between -1 and 1.")

        self._search_backend = search_backend
        self._min_score = min_score

    def run(
        self,
        tool_input: PolicySearchToolInput,
    ) -> PolicySearchToolResult:
        """Search policies and normalize retrieval outcomes."""

        try:
            matches = self._search_backend.search(
                query=tool_input.query,
                top_k=tool_input.top_k,
                min_score=self._min_score,
                as_of_date=tool_input.as_of_date,
            )
        except (OSError, RuntimeError, ValueError):
            return PolicySearchToolResult(
                status="error",
                error_code="retrieval_unavailable",
                message="Unable to search policy knowledge.",
                retryable=True,
            )

        if not matches:
            return PolicySearchToolResult(
                status="no_results",
                error_code="policy_evidence_not_found",
                message="No relevant policy evidence was found.",
            )

        return PolicySearchToolResult(
            status="success",
            matches=[
                PolicyEvidence(
                    **match.chunk.model_dump(),
                    score=match.score,
                )
                for match in matches
            ],
        )
