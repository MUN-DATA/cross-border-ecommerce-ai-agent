from pathlib import Path

import pytest

from app.agent.contracts import (
    AgentRequest,
    AgentRunState,
    AgentTraceAttempt,
    AgentTraceStep,
    AgentRunStatus,
)
from app.agent.grounding import NO_POLICY_EVIDENCE_STATEMENT
from app.evaluation.agent_tasks import (
    AgentEvaluationCase,
    ExpectedToolCall,
    build_agent_evaluation_report,
    evaluate_agent_run,
    load_agent_evaluation_cases,
    run_agent_evaluation,
    run_repeated_agent_evaluation,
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
    assert report.run_outcome_accuracy == 1.0
    assert report.tool_selection_accuracy == 1.0
    assert report.tool_argument_accuracy == 0.5
    assert report.tool_result_accuracy == 1.0
    assert report.retry_behavior_accuracy == 1.0
    assert report.data_citation_accuracy == 1.0
    assert report.policy_citation_accuracy == 0.5
    assert report.answer_structure_accuracy == 1.0
    assert report.answer_content_accuracy == 1.0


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


def test_load_agent_evaluation_cases_validates_v2_dataset() -> None:
    path = (
        Path(__file__).parents[1]
        / "data"
        / "evaluation"
        / "agent_task_cases_v2.json"
    )

    cases = load_agent_evaluation_cases(path)

    assert len(cases) == 8
    assert cases[0].as_of_date.isoformat() == "2026-08-14"
    assert cases[0].expected_tool_calls[0].required_result["status"] == "success"
    previous_window_case = next(
        case for case in cases
        if case.case_id == "sku-006-insufficient-history"
    )
    assert previous_window_case.expected_tool_calls[0].required_result == {
        "status": "insufficient_data",
        "error_code": "insufficient_history",
        "retryable": False,
    }


def test_load_agent_evaluation_cases_rejects_duplicate_case_ids(
    tmp_path: Path,
) -> None:
    path = tmp_path / "duplicate-cases.json"
    path.write_text(
        '[{"case_id":"same","query":"问题一"},'
        '{"case_id":"same","query":"问题二"}]',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="must be unique"):
        load_agent_evaluation_cases(path)


def test_expected_tool_call_rejects_mismatched_attempt_contract() -> None:
    with pytest.raises(ValueError, match="must match"):
        ExpectedToolCall(
            tool_name="search_policy",
            expected_attempt_count=2,
            expected_attempt_error_codes=["temporary_unavailable"],
        )


def test_agent_evaluation_case_rejects_invalid_answer_pattern() -> None:
    with pytest.raises(ValueError, match="invalid required_answer_pattern"):
        AgentEvaluationCase(
            case_id="invalid-pattern",
            query="测试问题",
            required_answer_patterns=["["],
        )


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


TREND_ID = "data:product-operations:SKU-001:2026-08-14:trend"
REASON_ID = (
    "data:product-operations:SKU-001:2026-08-14:"
    "refund-reason:audio_dropout"
)
POLICY_ID = "marketplace-after-sales-v1#quality-defect"
ANSWER_SECTIONS = ["结论", "关联信号", "政策依据", "运营建议", "限制"]


def build_v2_case() -> AgentEvaluationCase:
    return AgentEvaluationCase(
        case_id="operations-grounded",
        query="分析SKU-001退款异常并结合有效政策给出建议",
        as_of_date="2026-08-14",
        expected_tool_calls=[
            ExpectedToolCall(
                tool_name="analyze_product_operations",
                required_arguments={
                    "sku": "SKU-001",
                    "window_days": 30,
                    "as_of_date": "2026-08-14",
                },
                required_result={
                    "status": "success",
                    "data": {
                        "previous_period": {
                            "refund_request_line_rate_percent": "10.00"
                        },
                        "current_period": {
                            "refund_request_line_rate_percent": "40.00"
                        },
                        "trend": {
                            "direction": "increased",
                            "rate_change_percentage_points": "30.00",
                        },
                    },
                },
            ),
            ExpectedToolCall(
                tool_name="search_policy",
                required_arguments={"as_of_date": "2026-08-14"},
                required_result={"status": "success"},
            ),
        ],
        verify_observed_citations=True,
        required_data_evidence_ids=[TREND_ID, REASON_ID],
        required_policy_chunk_ids=[POLICY_ID],
        required_answer_sections=ANSWER_SECTIONS,
        required_answer_substrings=["10%", "40%", "30个百分点"],
        forbidden_answer_substrings=["上升30%", "导致退款率上升"],
    )


def build_v2_state(
    *,
    current_rate: str = "40.00",
    policy_effective_to: str | None = None,
    answer: str | None = None,
) -> AgentRunState:
    final_answer = answer or (
        f"[结论]退款率从10%升至40%，上升30个百分点。[{TREND_ID}]\n"
        f"[关联信号]断连原因占比较高。[{REASON_ID}]\n"
        f"[政策依据]适用质量问题政策。[{POLICY_ID}]\n"
        "[运营建议]检查异常批次。\n"
        "[限制]同期信号不能证明因果。"
    )
    return AgentRunState(
        request=AgentRequest(
            query="分析SKU-001退款异常并结合有效政策给出建议",
            as_of_date="2026-08-14",
        ),
        status="completed",
        final_answer=final_answer,
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name="analyze_product_operations",
                arguments={
                    "sku": "SKU-001",
                    "window_days": 30,
                    "as_of_date": "2026-08-14",
                },
                result={
                    "status": "success",
                    "data": {
                        "previous_period": {
                            "refund_request_line_rate_percent": "10.00"
                        },
                        "current_period": {
                            "refund_request_line_rate_percent": current_rate
                        },
                        "trend": {
                            "direction": "increased",
                            "rate_change_percentage_points": "30.00",
                        },
                    },
                    "evidence": [
                        {"evidence_id": TREND_ID, "evidence_type": "metric"},
                        {
                            "evidence_id": REASON_ID,
                            "evidence_type": "refund_reason",
                        },
                    ],
                },
                decision_duration_ms=1.0,
                tool_duration_ms=1.0,
                status="completed",
            ),
            AgentTraceStep(
                step_number=2,
                decision_type="tool_call",
                tool_name="search_policy",
                arguments={
                    "query": "质量问题如何申请退款",
                    "top_k": 1,
                    "as_of_date": "2026-08-14",
                },
                result={
                    "status": "success",
                    "matches": [
                        {
                            "chunk_id": POLICY_ID,
                            "effective_from": "2026-01-01",
                            "effective_to": policy_effective_to,
                        }
                    ],
                },
                decision_duration_ms=1.0,
                tool_duration_ms=1.0,
                status="completed",
            ),
            AgentTraceStep(
                step_number=3,
                decision_type="final_answer",
                result={"answer": final_answer},
                decision_duration_ms=1.0,
                status="completed",
            ),
        ],
    )


def test_evaluation_v2_scores_grounded_operations_answer() -> None:
    result = evaluate_agent_run(build_v2_case(), build_v2_state())

    assert result.passed is True
    assert result.run_outcome_correct is True
    assert result.tool_results_correct is True
    assert result.data_citations_correct is True
    assert result.policy_citations_correct is True
    assert result.answer_structure_correct is True
    assert result.answer_content_correct is True


def test_evaluation_v2_detects_wrong_business_metric() -> None:
    result = evaluate_agent_run(
        build_v2_case(),
        build_v2_state(current_rate="20.00"),
    )

    assert result.tool_results_correct is False
    assert result.passed is False


def test_evaluation_v2_detects_wrong_metric_in_final_answer() -> None:
    result = evaluate_agent_run(
        build_v2_case(),
        build_v2_state(
            answer=(
                f"[结论]退款率从10%升至40%，上升30%。[{TREND_ID}]\n"
                f"[关联信号]断连原因占比较高。[{REASON_ID}]\n"
                f"[政策依据]适用质量问题政策。[{POLICY_ID}]\n"
                "[运营建议]检查异常批次。\n"
                "[限制]同期信号不能证明因果。"
            ),
        ),
    )

    assert result.tool_results_correct is True
    assert result.answer_content_correct is False
    assert result.missing_answer_substrings == ["30个百分点"]
    assert result.forbidden_answer_substrings_found == ["上升30%"]
    assert result.passed is False


def test_evaluation_v2_accepts_equivalent_decimal_answer_format() -> None:
    case = build_v2_case().model_copy(
        update={
            "required_answer_substrings": [],
            "required_answer_patterns": [
                r"10(?:\.00)?%",
                r"40(?:\.00)?%",
                r"上升\s*30(?:\.00)?个百分点",
            ],
        }
    )
    result = evaluate_agent_run(
        case,
        build_v2_state(
            answer=(
                f"[结论]退款率从10.00%升至40.00%，"
                f"上升30.00个百分点。[{TREND_ID}]\n"
                f"[关联信号]断连原因占比较高。[{REASON_ID}]\n"
                f"[政策依据]适用质量问题政策。[{POLICY_ID}]\n"
                "[运营建议]检查异常批次。\n"
                "[限制]同期信号不能证明因果。"
            )
        ),
    )

    assert result.answer_content_correct is True
    assert result.missing_answer_patterns == []
    assert result.passed is True


def test_evaluation_v2_detects_expired_policy_and_fabricated_data() -> None:
    result = evaluate_agent_run(
        build_v2_case(),
        build_v2_state(
            policy_effective_to="2026-07-31",
            answer=(
                "[结论]退款率上升。[data:review:999]\n"
                f"[关联信号]断连。[{REASON_ID}]\n"
                f"[政策依据]适用政策。[{POLICY_ID}]\n"
                "[运营建议]检查批次。\n"
                "[限制]不能证明因果。"
            ),
        ),
    )

    assert result.data_citations_correct is False
    assert result.policy_citations_correct is False
    assert result.unexpected_citation_ids == ["data:review:999"]
    assert result.passed is False


def test_evaluation_v2_treats_malformed_policy_date_as_invalid() -> None:
    result = evaluate_agent_run(
        build_v2_case(),
        build_v2_state(policy_effective_to="not-a-date"),
    )

    assert result.policy_citations_correct is False
    assert result.failure_reasons == ["policy_citations"]
    assert result.passed is False


def test_evaluation_v2_accepts_expected_refusal_outcome() -> None:
    case = AgentEvaluationCase(
        case_id="unknown-sku",
        query="分析不存在的SKU-999",
        as_of_date="2026-08-14",
        expected_run_status=AgentRunStatus.FAILED,
        expected_error_code="insufficient_evidence",
    )
    state = AgentRunState(
        request=AgentRequest(
            query=case.query,
            as_of_date="2026-08-14",
        ),
        status="failed",
        error_code="insufficient_evidence",
    )

    result = evaluate_agent_run(case, state)

    assert result.run_completed is False
    assert result.run_outcome_correct is True
    assert result.passed is True


@pytest.mark.parametrize(
    ("case_id", "wrong_conclusion"),
    [
        (
            "sku-010-current-window-insufficient",
            "[结论]确认退款率上升，建议立即下架。",
        ),
        (
            "sku-006-insufficient-history",
            "[结论]确认退款率上升，建议立即下架。",
        ),
        (
            "unknown-sku-refusal",
            "[结论]退款申请率为40%。",
        ),
    ],
)
def test_evaluation_v2_rejects_strong_answer_for_business_refusal(
    case_id: str,
    wrong_conclusion: str,
) -> None:
    cases_path = (
        Path(__file__).parents[1]
        / "data"
        / "evaluation"
        / "agent_task_cases_v2.json"
    )
    case = next(
        case for case in load_agent_evaluation_cases(cases_path)
        if case.case_id == case_id
    )
    expected_call = case.expected_tool_calls[0]
    answer = (
        f"{wrong_conclusion}\n"
        "[关联信号]没有可靠信号。\n"
        "[政策依据]本任务未检索政策。\n"
        "[运营建议]建议人工核查。\n"
        "[限制]当前数据有限。"
    )
    state = AgentRunState(
        request=AgentRequest(query=case.query, as_of_date=case.as_of_date),
        status="completed",
        final_answer=answer,
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name=expected_call.tool_name,
                arguments=expected_call.required_arguments,
                result=expected_call.required_result,
                decision_duration_ms=1.0,
                attempts=[
                    AgentTraceAttempt(
                        attempt_number=1,
                        duration_ms=1.0,
                        status="completed",
                        error_code=expected_call.required_result.get(
                            "error_code"
                        ),
                    )
                ],
                status="completed",
            )
        ],
    )

    result = evaluate_agent_run(case, state)

    assert result.tool_results_correct is True
    assert result.answer_structure_correct is True
    assert result.answer_content_correct is False
    assert "answer_content" in result.failure_reasons
    assert result.passed is False


def test_evaluation_v2_rejects_policy_claim_when_no_policy_was_found() -> None:
    case = AgentEvaluationCase(
        case_id="no-current-policy",
        query="查询当前有效退款政策",
        as_of_date="2026-08-14",
        expected_tool_calls=[
            ExpectedToolCall(
                tool_name="search_policy",
                required_arguments={"as_of_date": "2026-08-14"},
                required_result={
                    "status": "no_results",
                    "error_code": "policy_evidence_not_found",
                },
            )
        ],
        required_answer_substrings=[NO_POLICY_EVIDENCE_STATEMENT],
    )
    state = AgentRunState(
        request=AgentRequest(query=case.query, as_of_date=case.as_of_date),
        status="completed",
        final_answer="该商品符合退款政策，可以直接退款。",
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name="search_policy",
                arguments={
                    "query": "退款政策",
                    "as_of_date": "2026-08-14",
                },
                result={
                    "status": "no_results",
                    "error_code": "policy_evidence_not_found",
                },
                decision_duration_ms=1.0,
                status="completed",
            )
        ],
    )

    result = evaluate_agent_run(case, state)

    assert result.tool_results_correct is True
    assert result.answer_content_correct is False
    assert result.missing_answer_substrings == [NO_POLICY_EVIDENCE_STATEMENT]
    assert result.passed is False


def test_evaluation_v2_scores_retry_recovery_trace() -> None:
    case = AgentEvaluationCase(
        case_id="database-recovers",
        query="分析SKU-001",
        expected_tool_calls=[
            ExpectedToolCall(
                tool_name="analyze_product_operations",
                expected_attempt_count=2,
                expected_attempt_error_codes=["database_unavailable", None],
            )
        ],
    )
    state = AgentRunState(
        request=AgentRequest(query=case.query),
        status="completed",
        final_answer="恢复后完成。",
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name="analyze_product_operations",
                result={"status": "success"},
                decision_duration_ms=1.0,
                tool_duration_ms=2.0,
                attempts=[
                    AgentTraceAttempt(
                        attempt_number=1,
                        duration_ms=1.0,
                        status="failed",
                        error_code="database_unavailable",
                    ),
                    AgentTraceAttempt(
                        attempt_number=2,
                        duration_ms=1.0,
                        status="completed",
                    ),
                ],
                status="completed",
            )
        ],
    )

    result = evaluate_agent_run(case, state)

    assert result.retry_behavior_correct is True
    assert result.passed is True


def test_evaluation_v2_reports_retry_mismatch_as_failure_reason() -> None:
    case = AgentEvaluationCase(
        case_id="database-did-not-retry",
        query="分析SKU-001",
        expected_tool_calls=[
            ExpectedToolCall(
                tool_name="analyze_product_operations",
                expected_attempt_count=2,
            )
        ],
    )
    state = AgentRunState(
        request=AgentRequest(query=case.query),
        status="completed",
        final_answer="完成。",
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name="analyze_product_operations",
                result={"status": "success"},
                decision_duration_ms=1.0,
                attempts=[
                    AgentTraceAttempt(
                        attempt_number=1,
                        duration_ms=1.0,
                        status="completed",
                    )
                ],
                status="completed",
            )
        ],
    )

    result = evaluate_agent_run(case, state)

    assert result.retry_behavior_correct is False
    assert result.failure_reasons == ["retry_behavior"]
    assert result.passed is False


def test_evaluation_v2_accepts_exhausted_database_failure() -> None:
    case = AgentEvaluationCase(
        case_id="database-retry-exhausted",
        query="分析SKU-001",
        expected_run_status=AgentRunStatus.FAILED,
        expected_error_code="database_unavailable",
        expected_tool_calls=[
            ExpectedToolCall(
                tool_name="analyze_product_operations",
                required_result={
                    "status": "error",
                    "error_code": "database_unavailable",
                    "retryable": True,
                },
                expected_attempt_count=2,
                expected_attempt_error_codes=[
                    "database_unavailable",
                    "database_unavailable",
                ],
            )
        ],
    )
    state = AgentRunState(
        request=AgentRequest(query=case.query),
        status="failed",
        error_code="database_unavailable",
        trace_steps=[
            AgentTraceStep(
                step_number=1,
                decision_type="tool_call",
                tool_name="analyze_product_operations",
                result={
                    "status": "error",
                    "error_code": "database_unavailable",
                    "retryable": True,
                },
                decision_duration_ms=1.0,
                attempts=[
                    AgentTraceAttempt(
                        attempt_number=1,
                        duration_ms=1.0,
                        status="failed",
                        error_code="database_unavailable",
                    ),
                    AgentTraceAttempt(
                        attempt_number=2,
                        duration_ms=1.0,
                        status="failed",
                        error_code="database_unavailable",
                    ),
                ],
                status="failed",
                error_code="database_unavailable",
            )
        ],
    )

    result = evaluate_agent_run(case, state)

    assert result.run_outcome_correct is True
    assert result.tool_results_correct is True
    assert result.retry_behavior_correct is True
    assert result.passed is True


def test_repeated_evaluation_reports_per_case_stability() -> None:
    states = [
        build_state(),
        build_state(answer="没有引用的建议。"),
    ]

    class SequentialRunner:
        def run(self, request: AgentRequest) -> AgentRunState:
            return states.pop(0)

    report = run_repeated_agent_evaluation(
        SequentialRunner(),
        [build_case()],
        runs_per_case=2,
    )

    assert report.total_case_runs == 2
    assert report.passed_case_runs == 1
    assert report.repeated_task_pass_rate == 0.5
    assert report.complete_run_pass_rate == 0.5
    assert report.case_pass_rates == {"combined": 0.5}


def test_repeated_evaluation_rejects_invalid_run_count() -> None:
    class UnusedRunner:
        def run(self, request: AgentRequest) -> AgentRunState:
            raise AssertionError("Runner must not be called.")

    with pytest.raises(ValueError, match="at least one"):
        run_repeated_agent_evaluation(
            UnusedRunner(),
            [build_case()],
            runs_per_case=0,
        )
