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
    LazyPolicySearchBackend,
)


EVALUATION_PATH = (
    Path(__file__).parents[2]
    / "data"
    / "evaluation"
    / "policy_retrieval_cases.json"
)


def test_real_policy_retrieval_evaluation() -> None:
    cases = load_policy_retrieval_cases(EVALUATION_PATH)
    report = evaluate_policy_retrieval(
        LazyPolicySearchBackend(),
        cases,
        top_k=1,
    )

    assert report.total_cases == 9
    assert report.answerable_cases == 6
    assert report.unanswerable_cases == 3
    assert report.recall_at_k == 1.0
