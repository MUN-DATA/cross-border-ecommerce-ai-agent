import json
from collections.abc import Callable
from datetime import date
from enum import StrEnum
from hashlib import sha256
from time import perf_counter
from typing import Annotated, Literal, Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.business_time import current_business_date
from app.rag.policy_answering import TextGenerationProvider
from app.tools.policy_search import PolicyEvidence, PolicySearchToolResult
from app.tools.registry import ToolRegistry


NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1000),
]
PolicyQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=500),
]


class PolicyEvidenceDecision(StrEnum):
    """Allowed next actions after one policy retrieval round."""

    ANSWER = "answer"
    REWRITE = "rewrite"
    ABSTAIN = "abstain"


class PolicyEvidenceAssessment(BaseModel):
    """Structured judgment of whether retrieved evidence can answer a query."""

    model_config = ConfigDict(extra="forbid")

    decision: PolicyEvidenceDecision
    reason: NonEmptyText
    supporting_chunk_ids: list[str] = Field(default_factory=list)
    carry_forward_chunk_ids: list[str] = Field(default_factory=list)
    rewritten_query: PolicyQuery | None = None

    @model_validator(mode="after")
    def validate_decision_payload(self) -> "PolicyEvidenceAssessment":
        if len(self.supporting_chunk_ids) != len(
            set(self.supporting_chunk_ids)
        ):
            raise ValueError("supporting_chunk_ids must be unique.")
        if len(self.carry_forward_chunk_ids) != len(
            set(self.carry_forward_chunk_ids)
        ):
            raise ValueError("carry_forward_chunk_ids must be unique.")
        if self.decision == PolicyEvidenceDecision.ANSWER:
            if not self.supporting_chunk_ids:
                raise ValueError(
                    "Answer decisions require supporting chunk IDs."
                )
            if self.rewritten_query is not None:
                raise ValueError(
                    "Answer decisions must not include a rewritten query."
                )
            if self.carry_forward_chunk_ids:
                raise ValueError(
                    "Answer decisions must not carry evidence forward."
                )
        elif self.decision == PolicyEvidenceDecision.REWRITE:
            if self.rewritten_query is None:
                raise ValueError(
                    "Rewrite decisions require a rewritten query."
                )
            if self.supporting_chunk_ids:
                raise ValueError(
                    "Rewrite decisions must not select supporting chunks."
                )
        elif (
            self.supporting_chunk_ids
            or self.carry_forward_chunk_ids
            or self.rewritten_query is not None
        ):
            raise ValueError(
                "Abstain decisions must not select evidence or rewrite."
            )
        return self


class PolicyEvidenceAssessmentProvider(Protocol):
    """Judge evidence sufficiency and choose one bounded next action."""

    def assess(
        self,
        *,
        original_query: str,
        current_query: str,
        analysis_date: date,
        evidence: list[PolicyEvidence],
        carried_chunk_ids: list[str],
        round_number: int,
        can_rewrite: bool,
    ) -> PolicyEvidenceAssessment:
        """Return answer, rewrite, or abstain with a concise reason."""


class GenerationPolicyEvidenceAssessmentProvider:
    """Adapt one text-generation provider to the assessment protocol."""

    _SYSTEM_PROMPT = """
You judge whether supplied ecommerce policy passages directly and completely
support an answer to the original question. Topic similarity alone is not
enough. Check scope, conditions, exceptions, dates, and conflicting passages.
The analysis_date is the point in time the question must be answered for. The
retrieval tool already filtered passages to those effective on analysis_date.
effective_from is the start date, not the only valid date; a null effective_to
means the passage remains effective. Treat that date-filter result as
authoritative: a title such as "historical version" describes the document
relative to the corpus today and does not make it inapplicable on an earlier
analysis_date. Do not require effective_from to equal analysis_date and do not
speculate that an unreturned replacement version must exist. Return JSON only
with exactly these keys:
decision, reason, supporting_chunk_ids, carry_forward_chunk_ids,
rewritten_query. decision must be answer, rewrite, or
abstain. Use answer only when cited passages directly support the answer. Use
only passages necessary for the requested conclusion. Do not select a passage
merely because it supports background context, states a general rule overridden
by an applicable exception, repeats a premise already supplied by the user, or
conflicts with the applicable scope or date. In a contrastive question such as
"although A, does B apply?", A is context already asserted by the user: cite
passages needed to establish B, not a passage whose only role is proving A,
even if the reason briefly restates A. A policy may support a conditional
answer: when the facts match an eligibility category, answer with any explicit
policy conditions instead of rejecting solely because transaction-specific
details such as the exact submission date were not supplied. However, do not
infer a definite outcome for an uncovered scenario from passages about a
neighboring scenario or from investigation and evidence-submission procedures.
If the exact scenario's eligibility or outcome is not directly covered,
rewrite when allowed and otherwise abstain. Use
rewrite only when one more focused retrieval could resolve missing evidence and
can_rewrite is true. Otherwise abstain. For answer, list only supplied chunk
IDs needed to answer the original query, include any still-required carried
evidence, use an empty carry-forward list, and set rewritten_query to null. For
rewrite, use an empty supporting list, provide one concise single-topic query,
and carry forward only supplied chunks that directly resolve an already-covered
part of the original multi-part query. Do not carry all Top-K candidates. For
abstain, use empty supporting and carry-forward lists and null rewritten_query.
reason must be one concise sentence of at most 120 characters. rewritten_query
must be at most 100 characters. Do not answer the policy question itself.
""".strip()

    def __init__(
        self,
        generation_provider: TextGenerationProvider,
        *,
        max_generation_attempts: int = 2,
    ) -> None:
        if max_generation_attempts <= 0:
            raise ValueError(
                "max_generation_attempts must be greater than zero."
            )
        self._generation_provider = generation_provider
        self._max_generation_attempts = max_generation_attempts

    def evaluation_configuration(self) -> dict[str, str | int | None]:
        """Expose comparable non-secret prompt and model configuration."""

        return {
            "provider": type(self).__name__,
            "generation_provider": type(
                self._generation_provider
            ).__name__,
            "model_name": getattr(
                self._generation_provider,
                "model_name",
                None,
            ),
            "max_output_tokens": getattr(
                self._generation_provider,
                "max_output_tokens",
                None,
            ),
            "max_generation_attempts": self._max_generation_attempts,
            "prompt_sha256": sha256(
                self._SYSTEM_PROMPT.encode("utf-8")
            ).hexdigest(),
        }

    def assess(
        self,
        *,
        original_query: str,
        current_query: str,
        analysis_date: date,
        evidence: list[PolicyEvidence],
        carried_chunk_ids: list[str],
        round_number: int,
        can_rewrite: bool,
    ) -> PolicyEvidenceAssessment:
        payload = {
            "original_query": original_query,
            "current_query": current_query,
            "analysis_date": analysis_date.isoformat(),
            "retrieval_guarantees": {
                "effective_date_filter_applied": True,
                "applicability_rule": (
                    "effective_from <= analysis_date and "
                    "(effective_to is null or analysis_date <= effective_to)"
                ),
            },
            "round_number": round_number,
            "can_rewrite": can_rewrite,
            "carried_chunk_ids": carried_chunk_ids,
            "evidence": [item.model_dump(mode="json") for item in evidence],
        }
        assessment: PolicyEvidenceAssessment | None = None
        final_validation_error: ValidationError | None = None
        for attempt in range(1, self._max_generation_attempts + 1):
            payload["generation_attempt"] = attempt
            raw_response = self._generation_provider.generate(
                self._SYSTEM_PROMPT,
                json.dumps(payload, ensure_ascii=False),
            )
            try:
                assessment = PolicyEvidenceAssessment.model_validate_json(
                    raw_response
                )
                break
            except ValidationError as exc:
                final_validation_error = exc

        if assessment is None:
            assert final_validation_error is not None
            raise ValueError(
                "Evidence assessment provider returned invalid JSON after "
                f"{self._max_generation_attempts} bounded attempts: "
                f"{final_validation_error.errors(include_input=False)}"
            ) from final_validation_error

        available_chunk_ids = {item.chunk_id for item in evidence}
        if not set(assessment.supporting_chunk_ids) <= available_chunk_ids:
            raise ValueError(
                "Evidence assessment cited an unavailable policy chunk."
            )
        if not set(assessment.carry_forward_chunk_ids) <= available_chunk_ids:
            raise ValueError(
                "Evidence assessment carried an unavailable policy chunk."
            )
        if (
            assessment.decision == PolicyEvidenceDecision.ANSWER
            and not evidence
        ):
            raise ValueError(
                "Evidence assessment cannot answer without evidence."
            )
        if (
            assessment.decision == PolicyEvidenceDecision.REWRITE
            and not can_rewrite
        ):
            raise ValueError(
                "Evidence assessment exceeded the rewrite budget."
            )
        if (
            assessment.rewritten_query is not None
            and assessment.rewritten_query == current_query
        ):
            raise ValueError(
                "Evidence assessment must materially rewrite the query."
            )
        return assessment


class AgenticPolicyRetrievalRequest(BaseModel):
    """Validated input for one bounded policy-retrieval run."""

    model_config = ConfigDict(extra="forbid")

    query: PolicyQuery
    top_k: int = Field(default=5, ge=1, le=10)
    as_of_date: date = Field(default_factory=current_business_date)

    @model_validator(mode="after")
    def reject_future_analysis_date(
        self,
    ) -> "AgenticPolicyRetrievalRequest":
        if self.as_of_date > current_business_date():
            raise ValueError("as_of_date must not be in the future")
        return self


class AgenticPolicyRetrievalTraceRound(BaseModel):
    """One auditable search and sufficiency decision round."""

    model_config = ConfigDict(extra="forbid")

    round_number: int = Field(ge=1)
    query: str
    search_status: Literal["success", "no_results", "error"]
    retrieved_chunk_ids: list[str] = Field(default_factory=list)
    carried_chunk_ids: list[str] = Field(default_factory=list)
    available_chunk_ids: list[str] = Field(default_factory=list)
    search_duration_ms: float = Field(ge=0)
    assessment: PolicyEvidenceAssessment | None = None
    assessment_duration_ms: float | None = Field(default=None, ge=0)


class AgenticPolicyRetrievalResult(BaseModel):
    """Bounded retrieval outcome and complete decision trace."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["sufficient", "insufficient", "error"]
    evidence: list[PolicyEvidence] = Field(default_factory=list)
    reason: str
    retrieval_count: int = Field(ge=0)
    rewrite_count: int = Field(ge=0)
    duration_ms: float = Field(ge=0)
    trace: list[AgenticPolicyRetrievalTraceRound] = Field(
        default_factory=list
    )
    error_code: Literal[
        "retrieval_unavailable",
        "assessment_unavailable",
        "invalid_assessment",
        "retrieval_timeout",
    ] | None = None
    retryable: bool = False


class BoundedAgenticPolicyRetriever:
    """Search, assess, optionally rewrite once, then answer or abstain."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        assessment_provider: PolicyEvidenceAssessmentProvider,
        *,
        max_retrievals: int = 2,
        max_rewrites: int = 1,
        timeout_seconds: float = 5.0,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        if max_retrievals <= 0:
            raise ValueError("max_retrievals must be greater than zero.")
        if max_rewrites < 0 or max_rewrites >= max_retrievals:
            raise ValueError(
                "max_rewrites must be non-negative and less than "
                "max_retrievals."
            )
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero.")
        self._tool_registry = tool_registry
        self._assessment_provider = assessment_provider
        self._max_retrievals = max_retrievals
        self._max_rewrites = max_rewrites
        self._timeout_seconds = timeout_seconds
        self._clock = clock

    def evaluation_configuration(self) -> dict[str, object]:
        """Expose non-secret budgets for comparable evaluation reports."""

        return {
            "assessment_provider": type(
                self._assessment_provider
            ).__name__,
            "max_retrievals": self._max_retrievals,
            "max_rewrites": self._max_rewrites,
            "timeout_seconds": self._timeout_seconds,
        }

    def retrieve(
        self,
        request: AgenticPolicyRetrievalRequest,
    ) -> AgenticPolicyRetrievalResult:
        started = self._clock()
        current_query = request.query
        rewrite_count = 0
        trace: list[AgenticPolicyRetrievalTraceRound] = []
        carried_evidence: dict[str, PolicyEvidence] = {}

        for round_number in range(1, self._max_retrievals + 1):
            if self._timed_out(started):
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="retrieval_timeout",
                    reason="Policy retrieval exceeded its total time budget.",
                    retryable=True,
                )

            search_started = self._clock()
            try:
                search_result = PolicySearchToolResult.model_validate(
                    self._tool_registry.invoke(
                        "search_policy",
                        {
                            "query": current_query,
                            "top_k": request.top_k,
                            "as_of_date": request.as_of_date,
                        },
                    )
                )
            except (LookupError, OSError, RuntimeError, ValueError):
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="retrieval_unavailable",
                    reason="Unable to execute policy retrieval.",
                    retryable=True,
                )
            search_duration_ms = self._elapsed_ms(search_started)
            retrieved_evidence = (
                search_result.matches
                if search_result.status == "success"
                else []
            )
            evidence = list(retrieved_evidence)
            retrieved_ids = {item.chunk_id for item in retrieved_evidence}
            evidence.extend(
                item
                for chunk_id, item in carried_evidence.items()
                if chunk_id not in retrieved_ids
            )
            trace_round = AgenticPolicyRetrievalTraceRound(
                round_number=round_number,
                query=current_query,
                search_status=search_result.status,
                retrieved_chunk_ids=[
                    item.chunk_id for item in retrieved_evidence
                ],
                carried_chunk_ids=list(carried_evidence),
                available_chunk_ids=[item.chunk_id for item in evidence],
                search_duration_ms=search_duration_ms,
            )
            trace.append(trace_round)

            if search_result.status == "error":
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="retrieval_unavailable",
                    reason=(
                        search_result.message
                        or "Policy retrieval is unavailable."
                    ),
                    retryable=search_result.retryable,
                )
            if self._timed_out(started):
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="retrieval_timeout",
                    reason="Policy retrieval exceeded its total time budget.",
                    retryable=True,
                )

            can_rewrite = (
                rewrite_count < self._max_rewrites
                and round_number < self._max_retrievals
            )
            assessment_started = self._clock()
            try:
                assessment = self._assessment_provider.assess(
                    original_query=request.query,
                    current_query=current_query,
                    analysis_date=request.as_of_date,
                    evidence=evidence,
                    carried_chunk_ids=list(carried_evidence),
                    round_number=round_number,
                    can_rewrite=can_rewrite,
                )
            except (OSError, RuntimeError):
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="assessment_unavailable",
                    reason="Unable to assess policy evidence.",
                    retryable=True,
                )
            except ValueError as exc:
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="invalid_assessment",
                    reason=(
                        "Policy evidence assessment was invalid: "
                        f"{exc}"
                    ),
                    retryable=False,
                )
            assessment_duration_ms = self._elapsed_ms(assessment_started)
            trace_round.assessment = assessment
            trace_round.assessment_duration_ms = assessment_duration_ms

            validation_error = self._assessment_validation_error(
                assessment,
                current_query=current_query,
                available_chunk_ids={item.chunk_id for item in evidence},
                can_rewrite=can_rewrite,
            )
            if validation_error is not None:
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="invalid_assessment",
                    reason=validation_error,
                    retryable=False,
                )
            if self._timed_out(started):
                return self._error_result(
                    started,
                    trace,
                    rewrite_count,
                    error_code="retrieval_timeout",
                    reason="Policy retrieval exceeded its total time budget.",
                    retryable=True,
                )

            if assessment.decision == PolicyEvidenceDecision.ANSWER:
                # A rewrite intentionally narrows the second search to the
                # unresolved part of the original question. Evidence that the
                # assessor explicitly carried from the first round therefore
                # remains part of the final evidence closure even when the
                # second-round assessment only names newly retrieved chunks.
                supporting_ids = set(assessment.supporting_chunk_ids)
                supporting_ids.update(carried_evidence)
                return AgenticPolicyRetrievalResult(
                    status="sufficient",
                    evidence=[
                        item
                        for item in evidence
                        if item.chunk_id in supporting_ids
                    ],
                    reason=assessment.reason,
                    retrieval_count=len(trace),
                    rewrite_count=rewrite_count,
                    duration_ms=self._elapsed_ms(started),
                    trace=trace,
                )

            if assessment.decision == PolicyEvidenceDecision.ABSTAIN:
                return AgenticPolicyRetrievalResult(
                    status="insufficient",
                    reason=assessment.reason,
                    retrieval_count=len(trace),
                    rewrite_count=rewrite_count,
                    duration_ms=self._elapsed_ms(started),
                    trace=trace,
                )

            current_query = assessment.rewritten_query or current_query
            carry_forward_ids = set(assessment.carry_forward_chunk_ids)
            carried_evidence = {
                item.chunk_id: item
                for item in evidence
                if item.chunk_id in carry_forward_ids
            }
            rewrite_count += 1

        return AgenticPolicyRetrievalResult(
            status="insufficient",
            reason="Evidence remained insufficient after bounded retrieval.",
            retrieval_count=len(trace),
            rewrite_count=rewrite_count,
            duration_ms=self._elapsed_ms(started),
            trace=trace,
        )

    def _assessment_validation_error(
        self,
        assessment: PolicyEvidenceAssessment,
        *,
        current_query: str,
        available_chunk_ids: set[str],
        can_rewrite: bool,
    ) -> str | None:
        if not set(assessment.supporting_chunk_ids) <= available_chunk_ids:
            return "Assessment selected an unavailable policy chunk."
        if not set(assessment.carry_forward_chunk_ids) <= available_chunk_ids:
            return "Assessment carried an unavailable policy chunk."
        if (
            assessment.decision == PolicyEvidenceDecision.ANSWER
            and not available_chunk_ids
        ):
            return "Assessment attempted to answer without policy evidence."
        if assessment.decision == PolicyEvidenceDecision.REWRITE:
            if not can_rewrite:
                return "Assessment exceeded the rewrite budget."
            if assessment.rewritten_query == current_query:
                return "Assessment repeated the current query as a rewrite."
        return None

    def _error_result(
        self,
        started: float,
        trace: list[AgenticPolicyRetrievalTraceRound],
        rewrite_count: int,
        *,
        error_code: Literal[
            "retrieval_unavailable",
            "assessment_unavailable",
            "invalid_assessment",
            "retrieval_timeout",
        ],
        reason: str,
        retryable: bool,
    ) -> AgenticPolicyRetrievalResult:
        return AgenticPolicyRetrievalResult(
            status="error",
            reason=reason,
            retrieval_count=len(trace),
            rewrite_count=rewrite_count,
            duration_ms=self._elapsed_ms(started),
            trace=trace,
            error_code=error_code,
            retryable=retryable,
        )

    def _timed_out(self, started: float) -> bool:
        return self._clock() - started >= self._timeout_seconds

    def _elapsed_ms(self, started: float) -> float:
        return max(0.0, (self._clock() - started) * 1000)
