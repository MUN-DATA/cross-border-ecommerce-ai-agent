from pathlib import Path

import pytest

from app.agent.contracts import (
    AgentRequest,
    AgentRunState,
    AgentTraceAttempt,
    AgentTraceStep,
)
from app.evaluation.agent_tasks import (
    AgentEvaluationCase,
    ExpectedToolCall,
    build_agent_evaluation_report,
    evaluate_agent_run,
    load_agent_evaluation_cases,
    run_agent_evaluation,
)


def build_case() -> AgentEvaluationCase:
    return AgentEvaluationCase(
        case_id="combined",
        query="分析商品2并查询质量退款政策",
        expected_tool_calls=[
            ExpectedToolCall(
                tool_name="get_product_risk",
                required_arguments={"product_id": 2},
            ),
            ExpectedToolCall(
                tool_name="search_policy",
                required_argument_names=["query"],
            ),
        ],
        required_policy_chunk_ids=["policy#quality"],
    )


def build_state(
    *,
    product_id: int = 2,
    answer: str = "建议依据质量政策处理。[policy#quality]",
) -> AgentRunState:
    return AgentRunState(
        request=AgentRequest(query="分析商品2并查询质量退款政策"),
        status="completed",
        final_answer=answer,
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name="get_product_risk",
                arguments={"product_id": product_id},
                result={"status": "success"},
                decision_duration_ms=1.0,
                tool_duration_ms=1.0,
                attempts=[
                    AgentTraceAttempt(
                        attempt_number=1,
                        duration_ms=1.0,
                        status="completed",
                    )
                ],
                status="completed",
            ),
            AgentTraceStep(
                step_number=2,
                decision_type="tool_call",
                tool_name="search_policy",
                arguments={"query": "质量问题退款政策"},
                result={"status": "success"},
                decision_duration_ms=1.0,
                tool_duration_ms=1.0,
                attempts=[
                    AgentTraceAttempt(
                        attempt_number=1,
                        duration_ms=1.0,
                        status="completed",
                    )
                ],
                status="completed",
            ),
            AgentTraceStep(
                step_number=3,
                decision_type="final_answer",
                result={"answer": answer},
                decision_duration_ms=1.0,
                status="completed",
            ),
        ],
    )


def test_evaluate_agent_run_passes_matching_trace() -> None:
    result = evaluate_agent_run(build_case(), build_state())

    assert result.run_completed is True
    assert result.tool_selection_correct is True
    assert result.tool_arguments_correct is True
    assert result.policy_citations_correct is True
    assert result.passed is True
    assert result.actual_tool_names == [
        "get_product_risk",
        "search_policy",
    ]
    assert result.missing_policy_chunk_ids == []


def test_evaluate_agent_run_reports_argument_and_citation_failures() -> None:
    result = evaluate_agent_run(
        build_case(),
        build_state(product_id=3, answer="没有引用的建议。"),
    )

    assert result.run_completed is True
    assert result.tool_selection_correct is True
    assert result.tool_arguments_correct is False
    assert result.policy_citations_correct is False
    assert result.passed is False
    assert result.missing_policy_chunk_ids == ["policy#quality"]


def test_evaluate_agent_run_allows_independent_tools_in_either_order() -> None:
    state = build_state()
    state.trace_steps[0], state.trace_steps[1] = (
        state.trace_steps[1],
        state.trace_steps[0],
    )

    result = evaluate_agent_run(build_case(), state)

    assert result.tool_selection_correct is True
    assert result.tool_arguments_correct is True
    assert result.passed is True


def test_evaluate_agent_run_can_require_tool_order() -> None:
    case = build_case().model_copy(update={"tool_order_matters": True})
    state = build_state()
    state.trace_steps[0], state.trace_steps[1] = (
        state.trace_steps[1],
        state.trace_steps[0],
    )

    result = evaluate_agent_run(case, state)

    assert result.tool_selection_correct is False
    assert result.tool_arguments_correct is False
    assert result.passed is False


def test_build_agent_evaluation_report_aggregates_case_metrics() -> None:
    passed = evaluate_agent_run(build_case(), build_state())
    failed = evaluate_agent_run(
        build_case(),
        build_state(product_id=3, answer="没有引用的建议。"),
    )

    report = build_agent_evaluation_report([passed, failed])

    assert report.total_cases == 2
    assert report.passed_cases == 1
    assert report.task_pass_rate == 0.5
    assert report.run_completion_rate == 1.0
    assert report.tool_selection_accuracy == 1.0
    assert report.tool_argument_accuracy == 0.5
    assert report.policy_citation_accuracy == 0.5


def test_load_agent_evaluation_cases_validates_fixed_dataset() -> None:
    path = (
        Path(__file__).parents[1]
        / "data"
        / "evaluation"
        / "agent_task_cases.json"
    )

    cases = load_agent_evaluation_cases(path)

    assert len(cases) == 3
    assert cases[2].expected_tool_calls[0].tool_name == "get_product_risk"


def test_build_agent_evaluation_report_rejects_empty_results() -> None:
    with pytest.raises(ValueError, match="at least one result"):
        build_agent_evaluation_report([])


def test_run_agent_evaluation_executes_each_fixed_case() -> None:
    states = [build_state(), build_state()]

    class RecordingRunner:
        def __init__(self) -> None:
            self.queries: list[str] = []

        def run(self, request: AgentRequest) -> AgentRunState:
            self.queries.append(request.query)
            return states.pop(0)

    runner = RecordingRunner()
    cases = [build_case(), build_case().model_copy(update={"case_id": "two"})]

    report = run_agent_evaluation(runner, cases)

    assert runner.queries == [case.query for case in cases]
    assert report.total_cases == 2
    assert report.task_pass_rate == 1.0


def test_run_agent_evaluation_rejects_empty_cases() -> None:
    class UnusedRunner:
        def run(self, request: AgentRequest) -> AgentRunState:
            raise AssertionError("Runner must not be called.")

    with pytest.raises(ValueError, match="at least one case"):
        run_agent_evaluation(UnusedRunner(), [])
