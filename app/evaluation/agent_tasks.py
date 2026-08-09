from collections import Counter
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.agent.contracts import (
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentTraceStep,
)
from app.agent.grounding import POLICY_CITATION_PATTERN


class ExpectedToolCall(BaseModel):
    """One expected Tool decision with deterministic argument checks."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1)
    required_arguments: dict[str, Any] = Field(default_factory=dict)
    required_argument_names: list[str] = Field(default_factory=list)


class AgentRunner(Protocol):
    """Minimal Agent execution capability required by offline evaluation."""

    def run(self, request: AgentRequest) -> AgentRunState:
        """Execute one fixed task and return its complete State and Trace."""


class AgentEvaluationCase(BaseModel):
    """One fixed Agent task and its deterministic expectations."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    query: str = Field(min_length=2)
    expected_tool_calls: list[ExpectedToolCall] = Field(default_factory=list)
    tool_order_matters: bool = False
    required_policy_chunk_ids: list[str] = Field(default_factory=list)


class AgentEvaluationCaseResult(BaseModel):
    """Deterministic scores for one completed Agent Run."""

    case_id: str
    run_completed: bool
    tool_selection_correct: bool
    tool_arguments_correct: bool
    policy_citations_correct: bool
    passed: bool
    actual_tool_names: list[str]
    missing_policy_chunk_ids: list[str]


class AgentEvaluationReport(BaseModel):
    """Aggregate task, Tool, argument, and citation accuracy."""

    total_cases: int = Field(ge=1)
    passed_cases: int = Field(ge=0)
    task_pass_rate: float = Field(ge=0.0, le=1.0)
    run_completion_rate: float = Field(ge=0.0, le=1.0)
    tool_selection_accuracy: float = Field(ge=0.0, le=1.0)
    tool_argument_accuracy: float = Field(ge=0.0, le=1.0)
    policy_citation_accuracy: float = Field(ge=0.0, le=1.0)
    cases: list[AgentEvaluationCaseResult]


def load_agent_evaluation_cases(path: Path) -> list[AgentEvaluationCase]:
    """Load and validate a fixed JSON Agent task dataset."""

    adapter = TypeAdapter(list[AgentEvaluationCase])
    cases = adapter.validate_json(path.read_text(encoding="utf-8"))
    if not cases:
        raise ValueError("Agent evaluation requires at least one case.")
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

    cited_chunk_ids = set(
        POLICY_CITATION_PATTERN.findall(state.final_answer or "")
    )
    missing_policy_chunk_ids = sorted(
        set(case.required_policy_chunk_ids) - cited_chunk_ids
    )
    policy_citations_correct = not missing_policy_chunk_ids
    run_completed = state.status == AgentRunStatus.COMPLETED
    passed = all(
        (
            run_completed,
            tool_selection_correct,
            tool_arguments_correct,
            policy_citations_correct,
        )
    )

    return AgentEvaluationCaseResult(
        case_id=case.case_id,
        run_completed=run_completed,
        tool_selection_correct=tool_selection_correct,
        tool_arguments_correct=tool_arguments_correct,
        policy_citations_correct=policy_citations_correct,
        passed=passed,
        actual_tool_names=actual_tool_names,
        missing_policy_chunk_ids=missing_policy_chunk_ids,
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
        tool_selection_accuracy=(
            sum(result.tool_selection_correct for result in results)
            / total_cases
        ),
        tool_argument_accuracy=(
            sum(result.tool_arguments_correct for result in results)
            / total_cases
        ),
        policy_citation_accuracy=(
            sum(result.policy_citations_correct for result in results)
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
            runner.run(AgentRequest(query=case.query)),
        )
        for case in cases
    ]
    return build_agent_evaluation_report(results)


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
