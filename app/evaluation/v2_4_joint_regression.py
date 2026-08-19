from collections.abc import Mapping
from typing import Any


RETRIEVAL_STRATEGIES = ("vector", "hybrid", "hybrid_reranked")
RETRIEVAL_QUALITY_KEYS = (
    "recall_at_k",
    "mrr_at_k",
    "ndcg_at_k",
    "answerable_acceptance_rate",
    "no_answer_rejection_rate",
    "no_answer_false_positive_rate",
    "threshold_outcome_accuracy",
    "excluded_chunk_violation_rate",
)
AGENT_TASK_ACCURACY_KEYS = (
    "run_completion_rate",
    "run_outcome_accuracy",
    "tool_selection_accuracy",
    "tool_argument_accuracy",
    "tool_result_accuracy",
    "retry_behavior_accuracy",
    "data_citation_accuracy",
    "policy_citation_accuracy",
    "answer_structure_accuracy",
    "answer_content_accuracy",
)


def build_v2_4_joint_regression_report(
    *,
    retrieval_baselines: Mapping[str, dict[str, Any]],
    retrieval_regressions: Mapping[str, dict[str, Any]],
    agentic_policy_report: dict[str, Any],
    agent_task_baseline: dict[str, Any],
    agent_task_regression: dict[str, Any],
) -> dict[str, Any]:
    """Validate and summarize V2-4 retrieval and V2-3 task regressions."""

    _require_strategies(retrieval_baselines, "retrieval_baselines")
    _require_strategies(retrieval_regressions, "retrieval_regressions")

    fixture_hashes = {
        payload["case_dataset_sha256"]
        for payload in retrieval_regressions.values()
    }
    corpus_hashes = {
        payload["policy_corpus_sha256"]
        for payload in retrieval_regressions.values()
    }
    fixture_hashes_match = (
        len(fixture_hashes) == 1
        and len(corpus_hashes) == 1
        and agentic_policy_report["case_dataset_sha256"]
        in fixture_hashes
        and agentic_policy_report["policy_corpus_sha256"]
        in corpus_hashes
    )

    retrieval = {}
    for strategy in RETRIEVAL_STRATEGIES:
        baseline = retrieval_baselines[strategy]
        current = retrieval_regressions[strategy]
        quality_baseline = _select(
            baseline["report"], RETRIEVAL_QUALITY_KEYS
        )
        quality_current = _select(
            current["report"], RETRIEVAL_QUALITY_KEYS
        )
        strategy_fixture_match = (
            baseline["case_dataset_sha256"]
            == current["case_dataset_sha256"]
            and baseline["policy_corpus_sha256"]
            == current["policy_corpus_sha256"]
        )
        retrieval[strategy] = {
            "fixture_hashes_match": strategy_fixture_match,
            "quality_preserved": (
                strategy_fixture_match
                and quality_current == quality_baseline
            ),
            "baseline_quality": quality_baseline,
            "current_quality": quality_current,
            "current_latency_ms": _select(
                current["report"],
                (
                    "cold_start_latency_ms",
                    "warm_latency_mean_ms",
                    "warm_latency_p50_ms",
                    "warm_latency_p95_ms",
                ),
            ),
        }

    retrieval_quality_preserved = all(
        item["quality_preserved"] for item in retrieval.values()
    )
    agentic_metrics = agentic_policy_report["report"]
    agentic_policy_passed = all(
        (
            agentic_metrics["correct_cases"]
            == agentic_metrics["total_cases"]
            == 24,
            agentic_metrics["outcome_accuracy"] == 1.0,
            agentic_metrics["answerable_correct_rate"] == 1.0,
            agentic_metrics["no_answer_rejection_rate"] == 1.0,
            agentic_metrics["no_answer_false_positive_rate"] == 0.0,
            agentic_metrics["error_rate"] == 0.0,
            agentic_metrics["mean_expected_evidence_recall"] == 1.0,
            agentic_metrics["excluded_chunk_selection_rate"] == 0.0,
            agentic_metrics["rewrite_harm_rate"] == 0.0,
        )
    )

    agent_task_fixture_match = (
        agent_task_baseline["case_dataset_sha256"]
        == agent_task_regression["case_dataset_sha256"]
        and agent_task_baseline["agent_prompt_sha256"]
        == agent_task_regression["agent_prompt_sha256"]
    )
    task_metrics = agent_task_regression["report"]
    minimum_accuracies = {
        key: min(
            run_report[key] for run_report in task_metrics["run_reports"]
        )
        for key in AGENT_TASK_ACCURACY_KEYS
    }
    agent_task_passed = all(
        (
            agent_task_fixture_match,
            task_metrics["runs_per_case"] == 3,
            task_metrics["total_case_runs"] == 24,
            task_metrics["passed_case_runs"] == 24,
            task_metrics["repeated_task_pass_rate"] == 1.0,
            task_metrics["complete_run_pass_rate"] == 1.0,
            all(value == 1.0 for value in minimum_accuracies.values()),
        )
    )

    gates = {
        "fixture_hashes_match": fixture_hashes_match,
        "retrieval_quality_preserved": retrieval_quality_preserved,
        "agentic_policy_passed": agentic_policy_passed,
        "agent_task_fixture_match": agent_task_fixture_match,
        "agent_task_passed": agent_task_passed,
    }
    return {
        "gates": gates,
        "overall_passed": all(gates.values()),
        "policy_fixture": {
            "case_dataset_sha256": next(iter(fixture_hashes), None),
            "policy_corpus_sha256": next(iter(corpus_hashes), None),
        },
        "retrieval": retrieval,
        "agentic_policy": {
            "passed": agentic_policy_passed,
            "strategy": agentic_policy_report["strategy"],
            "assessment_configuration": agentic_policy_report[
                "assessment_configuration"
            ],
            "controller_configuration": agentic_policy_report[
                "controller_configuration"
            ],
            "usage": agentic_policy_report["usage"],
            "metrics": _select(
                agentic_metrics,
                (
                    "total_cases",
                    "correct_cases",
                    "outcome_accuracy",
                    "answerable_correct_rate",
                    "answerable_false_rejection_rate",
                    "no_answer_rejection_rate",
                    "no_answer_false_positive_rate",
                    "error_rate",
                    "mean_expected_evidence_recall",
                    "excluded_chunk_selection_rate",
                    "rewrite_trigger_rate",
                    "rewrite_gain_rate",
                    "rewrite_harm_rate",
                    "duration_mean_ms",
                    "duration_p50_ms",
                    "duration_p95_ms",
                ),
            ),
        },
        "agent_task": {
            "fixture_hashes_match": agent_task_fixture_match,
            "passed": agent_task_passed,
            "runtime_configuration": agent_task_regression[
                "runtime_configuration"
            ],
            "usage": agent_task_regression["usage"],
            "runs_per_case": task_metrics["runs_per_case"],
            "total_case_runs": task_metrics["total_case_runs"],
            "passed_case_runs": task_metrics["passed_case_runs"],
            "repeated_task_pass_rate": task_metrics[
                "repeated_task_pass_rate"
            ],
            "complete_run_pass_rate": task_metrics[
                "complete_run_pass_rate"
            ],
            "mean_case_duration_ms": task_metrics[
                "mean_case_duration_ms"
            ],
            "minimum_accuracy_by_dimension": minimum_accuracies,
        },
        "boundaries": [
            "All quality metrics use fixed synthetic datasets.",
            "Retrieval latency is local single-process wall-clock time.",
            "Agentic policy metrics come from one full real-model run.",
            "Agent task stability requires three complete real-model runs.",
            "Missing token or price data remains unknown, not zero cost.",
            "Results do not represent production accuracy or load latency.",
        ],
    }


def _require_strategies(
    reports: Mapping[str, dict[str, Any]],
    name: str,
) -> None:
    if set(reports) != set(RETRIEVAL_STRATEGIES):
        raise ValueError(
            f"{name} must contain exactly: "
            + ", ".join(RETRIEVAL_STRATEGIES)
        )


def _select(payload: Mapping[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {key: payload[key] for key in keys}
