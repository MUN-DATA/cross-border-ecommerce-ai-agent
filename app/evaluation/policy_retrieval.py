from pathlib import Path
from typing import Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from app.retrieval.vector_index import PolicySearchMatch


class PolicyRetrievalBackend(Protocol):
    """Minimal search capability required by retrieval evaluation."""

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
    ) -> list[PolicySearchMatch]:
        """Return policy matches ordered by relevance."""


class PolicyRetrievalCase(BaseModel):
    """One fixed query with its expected retrieval evidence."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    query: str = Field(min_length=2)
    answerable: bool
    expected_chunk_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_expected_evidence(self) -> "PolicyRetrievalCase":
        if self.answerable and not self.expected_chunk_ids:
            raise ValueError("Answerable cases require expected chunk IDs.")
        if not self.answerable and self.expected_chunk_ids:
            raise ValueError(
                "Unanswerable cases must not declare expected chunk IDs."
            )
        return self


class PolicyRetrievalCaseResult(BaseModel):
    """Measured retrieval outcome for one evaluation case."""

    case_id: str
    answerable: bool
    retrieved_chunk_ids: list[str]
    hit: bool
    top_1_score: float


class PolicyRetrievalReport(BaseModel):
    """Aggregate Recall@K and score separation for one fixed dataset."""

    top_k: int
    total_cases: int
    answerable_cases: int
    unanswerable_cases: int
    answerable_hits: int
    recall_at_k: float = Field(ge=0.0, le=1.0)
    minimum_answerable_top_1_score: float | None
    maximum_unanswerable_top_1_score: float | None
    top_1_score_gap: float | None
    cases: list[PolicyRetrievalCaseResult]


def load_policy_retrieval_cases(
    path: Path,
) -> list[PolicyRetrievalCase]:
    """Load and validate a fixed JSON retrieval dataset."""

    adapter = TypeAdapter(list[PolicyRetrievalCase])
    cases = adapter.validate_json(path.read_text(encoding="utf-8"))
    if not cases:
        raise ValueError("Policy retrieval evaluation requires cases.")
    return cases


def evaluate_policy_retrieval(
    search_backend: PolicyRetrievalBackend,
    cases: list[PolicyRetrievalCase],
    top_k: int = 1,
) -> PolicyRetrievalReport:
    """Evaluate expected-chunk recall and answerability score separation."""

    if top_k <= 0:
        raise ValueError("top_k must be greater than zero.")
    if not cases:
        raise ValueError("Policy retrieval evaluation requires cases.")

    case_results: list[PolicyRetrievalCaseResult] = []
    answerable_scores: list[float] = []
    unanswerable_scores: list[float] = []

    for case in cases:
        matches = search_backend.search(
            query=case.query,
            top_k=top_k,
            min_score=-1.0,
        )
        if not matches:
            raise RuntimeError(
                "Evaluation requires at least one retrieved policy chunk."
            )

        retrieved_chunk_ids = [
            match.chunk.chunk_id
            for match in matches
        ]
        hit = bool(
            set(case.expected_chunk_ids) & set(retrieved_chunk_ids)
        )
        top_1_score = matches[0].score

        if case.answerable:
            answerable_scores.append(top_1_score)
        else:
            unanswerable_scores.append(top_1_score)

        case_results.append(
            PolicyRetrievalCaseResult(
                case_id=case.case_id,
                answerable=case.answerable,
                retrieved_chunk_ids=retrieved_chunk_ids,
                hit=hit,
                top_1_score=top_1_score,
            )
        )

    answerable_hits = sum(
        result.hit
        for result in case_results
        if result.answerable
    )
    minimum_answerable_score = (
        min(answerable_scores) if answerable_scores else None
    )
    maximum_unanswerable_score = (
        max(unanswerable_scores) if unanswerable_scores else None
    )
    score_gap = (
        minimum_answerable_score - maximum_unanswerable_score
        if minimum_answerable_score is not None
        and maximum_unanswerable_score is not None
        else None
    )

    return PolicyRetrievalReport(
        top_k=top_k,
        total_cases=len(cases),
        answerable_cases=len(answerable_scores),
        unanswerable_cases=len(unanswerable_scores),
        answerable_hits=answerable_hits,
        recall_at_k=(
            answerable_hits / len(answerable_scores)
            if answerable_scores
            else 0.0
        ),
        minimum_answerable_top_1_score=minimum_answerable_score,
        maximum_unanswerable_top_1_score=maximum_unanswerable_score,
        top_1_score_gap=score_gap,
        cases=case_results,
    )
