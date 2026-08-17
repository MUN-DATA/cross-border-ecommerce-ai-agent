from datetime import date
from math import ceil, log2
from pathlib import Path
from time import perf_counter
from typing import Literal, Protocol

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
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        """Return policy matches ordered by relevance."""


class PolicyRetrievalCase(BaseModel):
    """One dated query with explicit relevance and abstention truth."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    query: str = Field(min_length=2)
    query_types: list[str] = Field(
        default_factory=lambda: ["legacy"],
        min_length=1,
    )
    as_of_date: date = date(2026, 8, 14)
    answerable: bool
    expected_chunk_ids: list[str] = Field(default_factory=list)
    excluded_chunk_ids: list[str] = Field(default_factory=list)
    expected_tool_status: Literal["success", "no_results"] | None = None

    @model_validator(mode="after")
    def validate_expected_evidence(self) -> "PolicyRetrievalCase":
        if self.answerable and not self.expected_chunk_ids:
            raise ValueError("Answerable cases require expected chunk IDs.")
        if not self.answerable and self.expected_chunk_ids:
            raise ValueError(
                "Unanswerable cases must not declare expected chunk IDs."
            )
        if self.expected_tool_status is None:
            self.expected_tool_status = (
                "success" if self.answerable else "no_results"
            )
        if self.answerable != (self.expected_tool_status == "success"):
            raise ValueError(
                "expected_tool_status must agree with answerable."
            )
        if set(self.expected_chunk_ids) & set(self.excluded_chunk_ids):
            raise ValueError(
                "Expected and excluded policy chunk IDs must not overlap."
            )
        if len(self.expected_chunk_ids) != len(set(self.expected_chunk_ids)):
            raise ValueError("Expected policy chunk IDs must be unique.")
        if len(self.excluded_chunk_ids) != len(set(self.excluded_chunk_ids)):
            raise ValueError("Excluded policy chunk IDs must be unique.")
        return self


class PolicyRetrievalCaseResult(BaseModel):
    """Ranking, abstention, and latency measurements for one query."""

    case_id: str
    query_types: list[str]
    answerable: bool
    as_of_date: date
    expected_chunk_ids: list[str]
    excluded_chunk_ids: list[str]
    retrieved_chunk_ids: list[str]
    threshold_retrieved_chunk_ids: list[str]
    recall_at_k: dict[str, float]
    reciprocal_rank: float = Field(ge=0.0, le=1.0)
    ndcg_at_k: dict[str, float]
    excluded_chunks_retrieved: list[str]
    top_1_score: float | None
    abstained: bool
    threshold_outcome_correct: bool
    ranking_latency_ms: float = Field(ge=0.0)
    threshold_latency_ms: float = Field(ge=0.0)


class PolicyRetrievalReport(BaseModel):
    """Comparable ranking, abstention, and warm-latency baseline."""

    strategy: Literal["vector", "hybrid", "hybrid_reranked"]
    top_k_values: list[int]
    threshold_min_score: float = Field(ge=-1.0, le=1.0)
    total_cases: int
    answerable_cases: int
    unanswerable_cases: int
    recall_at_k: dict[str, float]
    mrr_at_k: float = Field(ge=0.0, le=1.0)
    ndcg_at_k: dict[str, float]
    answerable_acceptance_rate: float = Field(ge=0.0, le=1.0)
    no_answer_rejection_rate: float = Field(ge=0.0, le=1.0)
    no_answer_false_positive_rate: float = Field(ge=0.0, le=1.0)
    threshold_outcome_accuracy: float = Field(ge=0.0, le=1.0)
    excluded_chunk_violation_rate: float = Field(ge=0.0, le=1.0)
    minimum_answerable_top_1_score: float | None
    maximum_unanswerable_top_1_score: float | None
    top_1_score_gap: float | None
    cold_start_latency_ms: float = Field(ge=0.0)
    warm_latency_mean_ms: float | None = Field(default=None, ge=0.0)
    warm_latency_p50_ms: float | None = Field(default=None, ge=0.0)
    warm_latency_p95_ms: float | None = Field(default=None, ge=0.0)
    cases: list[PolicyRetrievalCaseResult]


def load_policy_retrieval_cases(
    path: Path,
) -> list[PolicyRetrievalCase]:
    """Load and validate one versioned fixed retrieval dataset."""

    adapter = TypeAdapter(list[PolicyRetrievalCase])
    cases = adapter.validate_json(path.read_text(encoding="utf-8"))
    if not cases:
        raise ValueError("Policy retrieval evaluation requires cases.")
    case_ids = [case.case_id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("Policy retrieval case_id values must be unique.")
    return cases


def evaluate_policy_retrieval(
    search_backend: PolicyRetrievalBackend,
    cases: list[PolicyRetrievalCase],
    top_k_values: tuple[int, ...] = (1, 3, 5),
    threshold_min_score: float = 0.64,
    strategy: Literal[
        "vector",
        "hybrid",
        "hybrid_reranked",
    ] = "vector",
) -> PolicyRetrievalReport:
    """Measure vector ranking separately from thresholded abstention."""

    if not cases:
        raise ValueError("Policy retrieval evaluation requires cases.")
    normalized_top_k = sorted(set(top_k_values))
    if not normalized_top_k or any(top_k <= 0 for top_k in normalized_top_k):
        raise ValueError("top_k values must be greater than zero.")
    if not -1.0 <= threshold_min_score <= 1.0:
        raise ValueError("threshold_min_score must be between -1 and 1.")

    max_top_k = normalized_top_k[-1]
    case_results: list[PolicyRetrievalCaseResult] = []
    answerable_scores: list[float] = []
    unanswerable_scores: list[float] = []
    all_latencies: list[float] = []

    for case in cases:
        ranking_started = perf_counter()
        ranking_matches = search_backend.search(
            query=case.query,
            top_k=max_top_k,
            min_score=-1.0,
            as_of_date=case.as_of_date,
        )
        ranking_latency_ms = (perf_counter() - ranking_started) * 1000
        all_latencies.append(ranking_latency_ms)

        threshold_started = perf_counter()
        threshold_matches = search_backend.search(
            query=case.query,
            top_k=max_top_k,
            min_score=threshold_min_score,
            as_of_date=case.as_of_date,
        )
        threshold_latency_ms = (perf_counter() - threshold_started) * 1000
        all_latencies.append(threshold_latency_ms)

        retrieved_ids = [match.chunk.chunk_id for match in ranking_matches]
        threshold_ids = [
            match.chunk.chunk_id for match in threshold_matches
        ]
        relevant_ids = set(case.expected_chunk_ids)
        top_1_score = ranking_matches[0].score if ranking_matches else None
        if top_1_score is not None:
            (answerable_scores if case.answerable else unanswerable_scores).append(
                top_1_score
            )

        recall_by_k = {
            str(top_k): _recall_at_k(
                retrieved_ids,
                relevant_ids,
                top_k,
            )
            for top_k in normalized_top_k
        }
        ndcg_by_k = {
            str(top_k): _ndcg_at_k(
                retrieved_ids,
                relevant_ids,
                top_k,
            )
            for top_k in normalized_top_k
        }
        reciprocal_rank = _reciprocal_rank(
            retrieved_ids,
            relevant_ids,
            max_top_k,
        )
        excluded_retrieved = sorted(
            set(case.excluded_chunk_ids) & set(retrieved_ids)
        )
        abstained = not threshold_matches
        threshold_outcome_correct = (
            bool(relevant_ids & set(threshold_ids))
            if case.answerable
            else abstained
        )

        case_results.append(
            PolicyRetrievalCaseResult(
                case_id=case.case_id,
                query_types=case.query_types,
                answerable=case.answerable,
                as_of_date=case.as_of_date,
                expected_chunk_ids=case.expected_chunk_ids,
                excluded_chunk_ids=case.excluded_chunk_ids,
                retrieved_chunk_ids=retrieved_ids,
                threshold_retrieved_chunk_ids=threshold_ids,
                recall_at_k=recall_by_k,
                reciprocal_rank=reciprocal_rank,
                ndcg_at_k=ndcg_by_k,
                excluded_chunks_retrieved=excluded_retrieved,
                top_1_score=top_1_score,
                abstained=abstained,
                threshold_outcome_correct=threshold_outcome_correct,
                ranking_latency_ms=ranking_latency_ms,
                threshold_latency_ms=threshold_latency_ms,
            )
        )

    answerable_results = [result for result in case_results if result.answerable]
    unanswerable_results = [
        result for result in case_results if not result.answerable
    ]
    recall_at_k = {
        str(top_k): _mean(
            [result.recall_at_k[str(top_k)] for result in answerable_results]
        )
        for top_k in normalized_top_k
    }
    ndcg_at_k = {
        str(top_k): _mean(
            [result.ndcg_at_k[str(top_k)] for result in answerable_results]
        )
        for top_k in normalized_top_k
    }
    minimum_answerable_score = (
        min(answerable_scores) if answerable_scores else None
    )
    maximum_unanswerable_score = (
        max(unanswerable_scores) if unanswerable_scores else None
    )
    warm_latencies = all_latencies[1:]
    excluded_violations = sum(
        bool(result.excluded_chunks_retrieved) for result in case_results
    )
    no_answer_rejection_rate = _mean(
        [float(result.abstained) for result in unanswerable_results]
    )

    return PolicyRetrievalReport(
        strategy=strategy,
        top_k_values=normalized_top_k,
        threshold_min_score=threshold_min_score,
        total_cases=len(case_results),
        answerable_cases=len(answerable_results),
        unanswerable_cases=len(unanswerable_results),
        recall_at_k=recall_at_k,
        mrr_at_k=_mean(
            [result.reciprocal_rank for result in answerable_results]
        ),
        ndcg_at_k=ndcg_at_k,
        answerable_acceptance_rate=_mean(
            [
                float(result.threshold_outcome_correct)
                for result in answerable_results
            ]
        ),
        no_answer_rejection_rate=no_answer_rejection_rate,
        no_answer_false_positive_rate=(
            1.0 - no_answer_rejection_rate
            if unanswerable_results
            else 0.0
        ),
        threshold_outcome_accuracy=_mean(
            [float(result.threshold_outcome_correct) for result in case_results]
        ),
        excluded_chunk_violation_rate=(
            excluded_violations / len(case_results)
        ),
        minimum_answerable_top_1_score=minimum_answerable_score,
        maximum_unanswerable_top_1_score=maximum_unanswerable_score,
        top_1_score_gap=(
            minimum_answerable_score - maximum_unanswerable_score
            if minimum_answerable_score is not None
            and maximum_unanswerable_score is not None
            else None
        ),
        cold_start_latency_ms=all_latencies[0],
        warm_latency_mean_ms=(
            _mean(warm_latencies) if warm_latencies else None
        ),
        warm_latency_p50_ms=_percentile(warm_latencies, 0.50),
        warm_latency_p95_ms=_percentile(warm_latencies, 0.95),
        cases=case_results,
    )


def _recall_at_k(
    retrieved_ids: list[str],
    relevant_ids: set[str],
    top_k: int,
) -> float:
    if not relevant_ids:
        return 0.0
    return len(set(retrieved_ids[:top_k]) & relevant_ids) / len(relevant_ids)


def _reciprocal_rank(
    retrieved_ids: list[str],
    relevant_ids: set[str],
    top_k: int,
) -> float:
    for rank, chunk_id in enumerate(retrieved_ids[:top_k], start=1):
        if chunk_id in relevant_ids:
            return 1.0 / rank
    return 0.0


def _ndcg_at_k(
    retrieved_ids: list[str],
    relevant_ids: set[str],
    top_k: int,
) -> float:
    if not relevant_ids:
        return 0.0
    dcg = sum(
        1.0 / log2(rank + 1)
        for rank, chunk_id in enumerate(retrieved_ids[:top_k], start=1)
        if chunk_id in relevant_ids
    )
    ideal_relevant_count = min(len(relevant_ids), top_k)
    ideal_dcg = sum(
        1.0 / log2(rank + 1)
        for rank in range(1, ideal_relevant_count + 1)
    )
    return dcg / ideal_dcg


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, ceil(percentile * len(ordered)) - 1)
    return ordered[index]
