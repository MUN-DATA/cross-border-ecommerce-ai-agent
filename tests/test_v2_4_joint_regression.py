from copy import deepcopy

from app.evaluation.v2_4_joint_regression import (
    AGENT_TASK_ACCURACY_KEYS,
    RETRIEVAL_QUALITY_KEYS,
    RETRIEVAL_STRATEGIES,
    build_v2_4_joint_regression_report,
)


def build_retrieval(strategy: str) -> dict[str, object]:
    quality = {
        "recall_at_k": {"1": 1.0, "3": 1.0, "5": 1.0},
        "mrr_at_k": 1.0,
        "ndcg_at_k": {"1": 1.0, "3": 1.0, "5": 1.0},
        "answerable_acceptance_rate": 1.0,
        "no_answer_rejection_rate": 0.0,
        "no_answer_false_positive_rate": 1.0,
        "threshold_outcome_accuracy": 0.8,
        "excluded_chunk_violation_rate": 0.25,
        "cold_start_latency_ms": 10.0,
        "warm_latency_mean_ms": 2.0,
        "warm_latency_p50_ms": 1.5,
        "warm_latency_p95_ms": 3.0,
    }
    return {
        "strategy": strategy,
        "case_dataset_sha256": "cases",
        "policy_corpus_sha256": "corpus",
        "report": quality,
    }


def build_agentic() -> dict[str, object]:
    return {
        "strategy": "vector",
        "case_dataset_sha256": "cases",
        "policy_corpus_sha256": "corpus",
        "assessment_configuration": {"model_name": "model"},
        "controller_configuration": {"max_retrievals": 2},
        "usage": {"total_tokens": 100},
        "report": {
            "total_cases": 24,
            "correct_cases": 24,
            "outcome_accuracy": 1.0,
            "answerable_correct_rate": 1.0,
            "answerable_false_rejection_rate": 0.0,
            "no_answer_rejection_rate": 1.0,
            "no_answer_false_positive_rate": 0.0,
            "error_rate": 0.0,
            "mean_expected_evidence_recall": 1.0,
            "excluded_chunk_selection_rate": 0.0,
            "rewrite_trigger_rate": 0.2,
            "rewrite_gain_rate": 0.2,
            "rewrite_harm_rate": 0.0,
            "duration_mean_ms": 2.0,
            "duration_p50_ms": 1.0,
            "duration_p95_ms": 3.0,
        },
    }


def build_agent_task() -> dict[str, object]:
    run_report = {
        key: 1.0 for key in AGENT_TASK_ACCURACY_KEYS
    }
    return {
        "case_dataset_sha256": "agent-cases",
        "agent_prompt_sha256": "agent-prompt",
        "runtime_configuration": {"model_name": "model"},
        "usage": {"token_usage_collected": False, "cost_usd": None},
        "report": {
            "runs_per_case": 3,
            "total_case_runs": 24,
            "passed_case_runs": 24,
            "repeated_task_pass_rate": 1.0,
            "complete_run_pass_rate": 1.0,
            "mean_case_duration_ms": 4.0,
            "run_reports": [run_report, run_report, run_report],
        },
    }


def test_joint_regression_passes_matching_reports() -> None:
    baselines = {
        strategy: build_retrieval(strategy)
        for strategy in RETRIEVAL_STRATEGIES
    }
    regressions = deepcopy(baselines)
    agent_task = build_agent_task()

    report = build_v2_4_joint_regression_report(
        retrieval_baselines=baselines,
        retrieval_regressions=regressions,
        agentic_policy_report=build_agentic(),
        agent_task_baseline=agent_task,
        agent_task_regression=deepcopy(agent_task),
    )

    assert report["overall_passed"] is True
    assert all(report["gates"].values())
    assert report["agent_task"]["minimum_accuracy_by_dimension"] == {
        key: 1.0 for key in AGENT_TASK_ACCURACY_KEYS
    }


def test_joint_regression_fails_quality_or_agent_task_regression() -> None:
    baselines = {
        strategy: build_retrieval(strategy)
        for strategy in RETRIEVAL_STRATEGIES
    }
    regressions = deepcopy(baselines)
    regressions["hybrid"]["report"][RETRIEVAL_QUALITY_KEYS[1]] = 0.5
    agent_task_baseline = build_agent_task()
    agent_task_regression = deepcopy(agent_task_baseline)
    agent_task_regression["report"]["run_reports"][1][
        "policy_citation_accuracy"
    ] = 0.5

    report = build_v2_4_joint_regression_report(
        retrieval_baselines=baselines,
        retrieval_regressions=regressions,
        agentic_policy_report=build_agentic(),
        agent_task_baseline=agent_task_baseline,
        agent_task_regression=agent_task_regression,
    )

    assert report["overall_passed"] is False
    assert report["retrieval"]["hybrid"]["quality_preserved"] is False
    assert report["agent_task"]["passed"] is False
