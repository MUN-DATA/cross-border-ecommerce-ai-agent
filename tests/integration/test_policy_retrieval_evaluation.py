"""Real BGE evaluation for the fixed policy retrieval dataset."""

import os
from pathlib import Path

import pytest


if os.getenv("RUN_EMBEDDING_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_EMBEDDING_INTEGRATION=1 to run real embedding tests.",
        allow_module_level=True,
    )


from app.evaluation.policy_retrieval import (  # noqa: E402
    evaluate_policy_retrieval,
    load_policy_retrieval_cases,
)
from app.retrieval.policy_backend import (  # noqa: E402
    LazyHybridPolicySearchBackend,
    LazyPolicySearchBackend,
    LazyRerankedHybridPolicySearchBackend,
)


EVALUATION_PATH = (
    Path(__file__).parents[2]
    / "data"
    / "evaluation"
    / "policy_retrieval_cases_v2_4.json"
)
CORPUS_PATH = (
    Path(__file__).parents[2]
    / "data"
    / "policies"
    / "v2_4"
)


def test_real_policy_retrieval_evaluation() -> None:
    cases = load_policy_retrieval_cases(EVALUATION_PATH)
    report = evaluate_policy_retrieval(
        LazyPolicySearchBackend(policy_path=CORPUS_PATH),
        cases,
        top_k_values=(1, 3, 5),
    )

    assert report.total_cases == 24
    assert report.answerable_cases == 20
    assert report.unanswerable_cases == 4
    assert set(report.recall_at_k) == {"1", "3", "5"}
    assert 0.0 <= report.mrr_at_k <= 1.0
    assert set(report.ndcg_at_k) == {"1", "3", "5"}


def test_real_hybrid_policy_retrieval_evaluation() -> None:
    cases = load_policy_retrieval_cases(EVALUATION_PATH)
    report = evaluate_policy_retrieval(
        LazyHybridPolicySearchBackend(policy_path=CORPUS_PATH),
        cases,
        top_k_values=(1, 3, 5),
        strategy="hybrid",
    )

    assert report.recall_at_k == {
        "1": 0.875,
        "3": 1.0,
        "5": 1.0,
    }
    assert report.mrr_at_k == 0.975
    assert report.ndcg_at_k["5"] > 0.98
    assert report.excluded_chunk_violation_rate < 0.5


def test_real_reranked_hybrid_policy_retrieval_evaluation() -> None:
    cases = load_policy_retrieval_cases(EVALUATION_PATH)
    report = evaluate_policy_retrieval(
        LazyRerankedHybridPolicySearchBackend(policy_path=CORPUS_PATH),
        cases,
        top_k_values=(1, 3, 5),
        strategy="hybrid_reranked",
    )

    assert report.total_cases == 24
    assert report.recall_at_k == {
        "1": 0.925,
        "3": 1.0,
        "5": 1.0,
    }
    assert report.mrr_at_k == 1.0
    assert report.ndcg_at_k["5"] > 0.99
    assert report.excluded_chunk_violation_rate == 0.5
    assert report.no_answer_false_positive_rate == 1.0
