from collections import Counter
from datetime import date
from pathlib import Path
import re
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from app.agent.contracts import (
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentTraceStep,
)
from app.agent.grounding import CITATION_PATTERN, POLICY_CITATION_PATTERN


class ExpectedToolCall(BaseModel):
    """One expected Tool decision with deterministic argument checks."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1)
    required_arguments: dict[str, Any] = Field(default_factory=dict)
    required_argument_names: list[str] = Field(default_factory=list)
    required_result: dict[str, Any] = Field(default_factory=dict)
    expected_attempt_count: int | None = Field(default=None, ge=1)
    expected_attempt_error_codes: list[str | None] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_attempt_expectations(self) -> "ExpectedToolCall":
        if (
            self.expected_attempt_error_codes
            and self.expected_attempt_count
            != len(self.expected_attempt_error_codes)
        ):
            raise ValueError(
                "expected_attempt_count must match "
                "expected_attempt_error_codes length"
            )
        return self


class AgentRunner(Protocol):
    """Minimal Agent execution capability required by offline evaluation."""

    def run(self, request: AgentRequest) -> AgentRunState:
        """Execute one fixed task and return its complete State and Trace."""


class AgentEvaluationCase(BaseModel):
    """One fixed Agent task and its deterministic expectations."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    query: str = Field(min_length=2)
    as_of_date: date | None = None
    expected_tool_calls: list[ExpectedToolCall] = Field(default_factory=list)
    tool_order_matters: bool = False
    expected_run_status: AgentRunStatus = AgentRunStatus.COMPLETED
    expected_error_code: str | None = None
    verify_observed_citations: bool = False
    required_data_evidence_ids: list[str] = Field(default_factory=list)
    required_policy_chunk_ids: list[str] = Field(default_factory=list)
    required_answer_sections: list[str] = Field(default_factory=list)
    required_answer_substrings: list[str] = Field(default_factory=list)
    forbidden_answer_substrings: list[str] = Field(default_factory=list)
    required_answer_patterns: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_answer_patterns(self) -> "AgentEvaluationCase":
        for pattern in self.required_answer_patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(
                    f"invalid required_answer_pattern: {pattern}"
                ) from exc
        return self


class AgentEvaluationCaseResult(BaseModel):
    """Deterministic scores for one terminal Agent Run."""

    case_id: str
    run_id: UUID
    duration_ms: float | None = Field(default=None, ge=0)
    run_completed: bool
    run_outcome_correct: bool
    tool_selection_correct: bool
    tool_arguments_correct: bool
    tool_results_correct: bool
    retry_behavior_correct: bool
    data_citations_correct: bool
    policy_citations_correct: bool
    answer_structure_correct: bool
    answer_content_correct: bool
    passed: bool
    actual_tool_names: list[str]
    missing_data_evidence_ids: list[str]
    missing_policy_chunk_ids: list[str]
    unexpected_citation_ids: list[str]
    missing_answer_sections: list[str]
    missing_answer_substrings: list[str]
    forbidden_answer_substrings_found: list[str]
    missing_answer_patterns: list[str]
    failure_reasons: list[str]


class AgentEvaluationReport(BaseModel):
    """Aggregate task, Tool, argument, and citation accuracy."""

    total_cases: int = Field(ge=1)
    passed_cases: int = Field(ge=0)
    task_pass_rate: float = Field(ge=0.0, le=1.0)
    run_completion_rate: float = Field(ge=0.0, le=1.0)
    run_outcome_accuracy: float = Field(ge=0.0, le=1.0)
    tool_selection_accuracy: float = Field(ge=0.0, le=1.0)
    tool_argument_accuracy: float = Field(ge=0.0, le=1.0)
    tool_result_accuracy: float = Field(ge=0.0, le=1.0)
    retry_behavior_accuracy: float = Field(ge=0.0, le=1.0)
    data_citation_accuracy: float = Field(ge=0.0, le=1.0)
    policy_citation_accuracy: float = Field(ge=0.0, le=1.0)
    answer_structure_accuracy: float = Field(ge=0.0, le=1.0)
    answer_content_accuracy: float = Field(ge=0.0, le=1.0)
    cases: list[AgentEvaluationCaseResult]


class AgentEvaluationStabilityReport(BaseModel):
    """Repeated-run stability metrics over one fixed case dataset."""

    runs_per_case: int = Field(ge=1)
    total_case_runs: int = Field(ge=1)
    passed_case_runs: int = Field(ge=0)
    repeated_task_pass_rate: float = Field(ge=0.0, le=1.0)
    complete_run_pass_rate: float = Field(ge=0.0, le=1.0)
    mean_case_duration_ms: float | None = Field(default=None, ge=0)
    case_pass_rates: dict[str, float]
    run_reports: list[AgentEvaluationReport]


def load_agent_evaluation_cases(path: Path) -> list[AgentEvaluationCase]:
    """Load and validate a fixed JSON Agent task dataset."""

    adapter = TypeAdapter(list[AgentEvaluationCase])
    cases = adapter.validate_json(path.read_text(encoding="utf-8"))
    if not cases:
        raise ValueError("Agent evaluation requires at least one case.")
    case_ids = [case.case_id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("Agent evaluation case_id values must be unique.")
    return cases


def evaluate_agent_run(
    case: AgentEvaluationCase,
    state: AgentRunState,
) -> AgentEvaluationCaseResult:
    """Score one Agent Run against deterministic case expectations."""

    tool_steps = [
        step
        for step in state.trace_steps
        if step.decision_type == "tool_call"
    ]
    actual_tool_names = [
        step.tool_name or ""
        for step in tool_steps
    ]
    expected_tool_names = [
        expected.tool_name
        for expected in case.expected_tool_calls
    ]
    tool_selection_correct = (
        actual_tool_names == expected_tool_names
        if case.tool_order_matters
        else Counter(actual_tool_names) == Counter(expected_tool_names)
    )
    tool_arguments_correct = _tool_arguments_match(
        case.expected_tool_calls,
        tool_steps,
        order_matters=case.tool_order_matters,
    )
    tool_results_correct = _tool_results_match(
        case.expected_tool_calls,
        tool_steps,
        order_matters=case.tool_order_matters,
    )
    retry_behavior_correct = _tool_attempts_match(
        case.expected_tool_calls,
        tool_steps,
        order_matters=case.tool_order_matters,
    )

    cited_ids = set(CITATION_PATTERN.findall(state.final_answer or ""))
    cited_data_ids = {
        citation for citation in cited_ids if citation.startswith("data:")
    }
    cited_chunk_ids = set(
        POLICY_CITATION_PATTERN.findall(state.final_answer or "")
    )
    missing_data_evidence_ids = sorted(
        set(case.required_data_evidence_ids) - cited_data_ids
    )
    missing_policy_chunk_ids = sorted(
        set(case.required_policy_chunk_ids) - cited_chunk_ids
    )
    observed_data_ids = _observed_data_evidence_ids(tool_steps)
    observed_policy = _observed_policy_evidence(tool_steps)
    unexpected_citation_ids = sorted(
        (
            cited_data_ids - observed_data_ids
            | cited_chunk_ids - set(observed_policy)
        )
        if case.verify_observed_citations
        else set()
    )
    data_citations_correct = (
        not missing_data_evidence_ids
        and not any(
            citation.startswith("data:")
            for citation in unexpected_citation_ids
        )
    )
    policy_citations_correct = (
        not missing_policy_chunk_ids
        and not any(
            "#" in citation for citation in unexpected_citation_ids
        )
        and _cited_policies_effective(
            cited_chunk_ids,
            observed_policy,
            case.as_of_date,
        )
    )
    final_answer = state.final_answer or ""
    missing_answer_sections = [
        section
        for section in case.required_answer_sections
        if f"[{section}]" not in final_answer
    ]
    answer_structure_correct = not missing_answer_sections
    missing_answer_substrings = [
        substring
        for substring in case.required_answer_substrings
        if substring not in final_answer
    ]
    forbidden_answer_substrings_found = [
        substring
        for substring in case.forbidden_answer_substrings
        if substring in final_answer
    ]
    missing_answer_patterns = [
        pattern
        for pattern in case.required_answer_patterns
        if re.search(pattern, final_answer) is None
    ]
    answer_content_correct = (
        not missing_answer_substrings
        and not forbidden_answer_substrings_found
        and not missing_answer_patterns
    )
    run_completed = state.status == AgentRunStatus.COMPLETED
    run_outcome_correct = (
        state.status == case.expected_run_status
        and (
            case.expected_error_code is None
            or state.error_code == case.expected_error_code
        )
    )
    passed = all(
        (
            run_outcome_correct,
            tool_selection_correct,
            tool_arguments_correct,
            tool_results_correct,
            retry_behavior_correct,
            data_citations_correct,
            policy_citations_correct,
            answer_structure_correct,
            answer_content_correct,
        )
    )

    score_flags = {
        "run_outcome": run_outcome_correct,
        "tool_selection": tool_selection_correct,
        "tool_arguments": tool_arguments_correct,
        "tool_results": tool_results_correct,
        "retry_behavior": retry_behavior_correct,
        "data_citations": data_citations_correct,
        "policy_citations": policy_citations_correct,
        "answer_structure": answer_structure_correct,
        "answer_content": answer_content_correct,
    }

    return AgentEvaluationCaseResult(
        case_id=case.case_id,
        run_id=state.run_id,
        duration_ms=state.duration_ms,
        run_completed=run_completed,
        run_outcome_correct=run_outcome_correct,
        tool_selection_correct=tool_selection_correct,
        tool_arguments_correct=tool_arguments_correct,
        tool_results_correct=tool_results_correct,
        retry_behavior_correct=retry_behavior_correct,
        data_citations_correct=data_citations_correct,
        policy_citations_correct=policy_citations_correct,
        answer_structure_correct=answer_structure_correct,
        answer_content_correct=answer_content_correct,
        passed=passed,
        actual_tool_names=actual_tool_names,
        missing_data_evidence_ids=missing_data_evidence_ids,
        missing_policy_chunk_ids=missing_policy_chunk_ids,
        unexpected_citation_ids=unexpected_citation_ids,
        missing_answer_sections=missing_answer_sections,
        missing_answer_substrings=missing_answer_substrings,
        forbidden_answer_substrings_found=forbidden_answer_substrings_found,
        missing_answer_patterns=missing_answer_patterns,
        failure_reasons=[
            name for name, correct in score_flags.items() if not correct
        ],
    )


def build_agent_evaluation_report(
    results: list[AgentEvaluationCaseResult],
) -> AgentEvaluationReport:
    """Aggregate deterministic case results into regression metrics."""

    if not results:
        raise ValueError("Agent evaluation requires at least one result.")

    total_cases = len(results)
    passed_cases = sum(result.passed for result in results)

    return AgentEvaluationReport(
        total_cases=total_cases,
        passed_cases=passed_cases,
        task_pass_rate=passed_cases / total_cases,
        run_completion_rate=(
            sum(result.run_completed for result in results) / total_cases
        ),
        run_outcome_accuracy=(
            sum(result.run_outcome_correct for result in results) / total_cases
        ),
        tool_selection_accuracy=(
            sum(result.tool_selection_correct for result in results)
            / total_cases
        ),
        tool_argument_accuracy=(
            sum(result.tool_arguments_correct for result in results)
            / total_cases
        ),
        tool_result_accuracy=(
            sum(result.tool_results_correct for result in results) / total_cases
        ),
        retry_behavior_accuracy=(
            sum(result.retry_behavior_correct for result in results)
            / total_cases
        ),
        data_citation_accuracy=(
            sum(result.data_citations_correct for result in results)
            / total_cases
        ),
        policy_citation_accuracy=(
            sum(result.policy_citations_correct for result in results)
            / total_cases
        ),
        answer_structure_accuracy=(
            sum(result.answer_structure_correct for result in results)
            / total_cases
        ),
        answer_content_accuracy=(
            sum(result.answer_content_correct for result in results)
            / total_cases
        ),
        cases=results,
    )


def run_agent_evaluation(
    runner: AgentRunner,
    cases: list[AgentEvaluationCase],
) -> AgentEvaluationReport:
    """Run all fixed cases and aggregate deterministic Trace scores."""

    if not cases:
        raise ValueError("Agent evaluation requires at least one case.")

    results = [
        evaluate_agent_run(
            case,
            runner.run(
                AgentRequest(
                    query=case.query,
                    **(
                        {"as_of_date": case.as_of_date}
                        if case.as_of_date is not None
                        else {}
                    ),
                )
            ),
        )
        for case in cases
    ]
    return build_agent_evaluation_report(results)


def run_repeated_agent_evaluation(
    runner: AgentRunner,
    cases: list[AgentEvaluationCase],
    *,
    runs_per_case: int,
) -> AgentEvaluationStabilityReport:
    """Repeat the complete fixed set and expose per-case instability."""

    if runs_per_case < 1:
        raise ValueError("runs_per_case must be at least one.")
    if not cases:
        raise ValueError("Agent evaluation requires at least one case.")

    reports = [
        run_agent_evaluation(runner, cases)
        for _ in range(runs_per_case)
    ]
    all_results = [result for report in reports for result in report.cases]
    passed_case_runs = sum(result.passed for result in all_results)
    durations = [
        result.duration_ms
        for result in all_results
        if result.duration_ms is not None
    ]
    case_pass_rates = {
        case.case_id: (
            sum(
                report.cases[index].passed
                for report in reports
            )
            / runs_per_case
        )
        for index, case in enumerate(cases)
    }

    return AgentEvaluationStabilityReport(
        runs_per_case=runs_per_case,
        total_case_runs=len(all_results),
        passed_case_runs=passed_case_runs,
        repeated_task_pass_rate=passed_case_runs / len(all_results),
        complete_run_pass_rate=(
            sum(report.passed_cases == report.total_cases for report in reports)
            / runs_per_case
        ),
        mean_case_duration_ms=(
            sum(durations) / len(durations) if durations else None
        ),
        case_pass_rates=case_pass_rates,
        run_reports=reports,
    )


def _arguments_match(
    expected: ExpectedToolCall,
    actual_arguments: dict[str, Any],
) -> bool:
    return all(
        actual_arguments.get(name) == value
        for name, value in expected.required_arguments.items()
    ) and all(
        name in actual_arguments
        for name in expected.required_argument_names
    )


def _tool_arguments_match(
    expected_calls: list[ExpectedToolCall],
    actual_steps: list[AgentTraceStep],
    *,
    order_matters: bool,
) -> bool:
    if len(expected_calls) != len(actual_steps):
        return False

    if order_matters:
        return all(
            step.tool_name == expected.tool_name
            and _arguments_match(expected, step.arguments)
            for expected, step in zip(
                expected_calls,
                actual_steps,
                strict=True,
            )
        )

    unmatched_steps = list(actual_steps)
    for expected in expected_calls:
        match_index = next(
            (
                index
                for index, step in enumerate(unmatched_steps)
                if step.tool_name == expected.tool_name
                and _arguments_match(expected, step.arguments)
            ),
            None,
        )
        if match_index is None:
            return False
        unmatched_steps.pop(match_index)
    return True


def _tool_results_match(
    expected_calls: list[ExpectedToolCall],
    actual_steps: list[AgentTraceStep],
    *,
    order_matters: bool,
) -> bool:
    if len(expected_calls) != len(actual_steps):
        return False

    if order_matters:
        return all(
            step.tool_name == expected.tool_name
            and _mapping_contains(step.result or {}, expected.required_result)
            for expected, step in zip(
                expected_calls,
                actual_steps,
                strict=True,
            )
        )

    unmatched_steps = list(actual_steps)
    for expected in expected_calls:
        match_index = next(
            (
                index
                for index, step in enumerate(unmatched_steps)
                if step.tool_name == expected.tool_name
                and _mapping_contains(
                    step.result or {},
                    expected.required_result,
                )
            ),
            None,
        )
        if match_index is None:
            return False
        unmatched_steps.pop(match_index)
    return True


def _tool_attempts_match(
    expected_calls: list[ExpectedToolCall],
    actual_steps: list[AgentTraceStep],
    *,
    order_matters: bool,
) -> bool:
    if len(expected_calls) != len(actual_steps):
        return False

    def attempts_match(
        expected: ExpectedToolCall,
        step: AgentTraceStep,
    ) -> bool:
        if (
            expected.expected_attempt_count is not None
            and len(step.attempts) != expected.expected_attempt_count
        ):
            return False
        if expected.expected_attempt_error_codes and [
            attempt.error_code for attempt in step.attempts
        ] != expected.expected_attempt_error_codes:
            return False
        return True

    if order_matters:
        return all(
            step.tool_name == expected.tool_name
            and attempts_match(expected, step)
            for expected, step in zip(
                expected_calls,
                actual_steps,
                strict=True,
            )
        )

    unmatched_steps = list(actual_steps)
    for expected in expected_calls:
        match_index = next(
            (
                index
                for index, step in enumerate(unmatched_steps)
                if step.tool_name == expected.tool_name
                and attempts_match(expected, step)
            ),
            None,
        )
        if match_index is None:
            return False
        unmatched_steps.pop(match_index)
    return True


def _mapping_contains(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _mapping_contains(actual[key], value)
            for key, value in expected.items()
        )
    if isinstance(expected, list):
        return isinstance(actual, list) and actual == expected
    return actual == expected


def _observed_data_evidence_ids(
    tool_steps: list[AgentTraceStep],
) -> set[str]:
    return {
        evidence_id
        for step in tool_steps
        for evidence_id in _extract_evidence_ids(step.result)
        if evidence_id.startswith("data:")
    }


def _extract_evidence_ids(result: dict[str, Any] | None) -> set[str]:
    if not isinstance(result, dict):
        return set()
    evidence = result.get("evidence")
    if not isinstance(evidence, list):
        return set()
    return {
        item["evidence_id"]
        for item in evidence
        if isinstance(item, dict)
        and isinstance(item.get("evidence_id"), str)
    }


def _observed_policy_evidence(
    tool_steps: list[AgentTraceStep],
) -> dict[str, dict[str, Any]]:
    observed: dict[str, dict[str, Any]] = {}
    for step in tool_steps:
        if step.tool_name != "search_policy" or not isinstance(step.result, dict):
            continue
        matches = step.result.get("matches")
        if not isinstance(matches, list):
            continue
        for match in matches:
            if isinstance(match, dict) and isinstance(match.get("chunk_id"), str):
                observed[match["chunk_id"]] = match
    return observed


def _cited_policies_effective(
    cited_chunk_ids: set[str],
    observed_policy: dict[str, dict[str, Any]],
    as_of_date: date | None,
) -> bool:
    if as_of_date is None:
        return True
    for chunk_id in cited_chunk_ids:
        match = observed_policy.get(chunk_id)
        if match is None:
            continue
        effective_from = match.get("effective_from")
        effective_to = match.get("effective_to")
        if not isinstance(effective_from, str):
            return False
        if effective_to is not None and not isinstance(effective_to, str):
            return False
        try:
            starts_on = date.fromisoformat(effective_from)
            ends_on = (
                date.fromisoformat(effective_to)
                if isinstance(effective_to, str)
                else None
            )
        except ValueError:
            return False
        if starts_on > as_of_date:
            return False
        if ends_on is not None and as_of_date > ends_on:
            return False
    return True
