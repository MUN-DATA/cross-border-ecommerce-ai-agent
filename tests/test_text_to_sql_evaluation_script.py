import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.evaluation.text_to_sql import (
    ScriptedTextToSQLRunner,
    evaluate_text_to_sql_e1,
    load_text_to_sql_e1_cases,
)
from app.text_to_sql.executor import SafeSQLExecutionResult
from app.text_to_sql.tracing import InMemoryTextToSQLTraceStore
from scripts.evaluate_text_to_sql_e1 import (
    _require_e1_environment,
    build_parser,
    build_report_payload,
)


def test_e1_script_requires_explicit_non_paid_evaluation_switch(
    monkeypatch,
) -> None:
    monkeypatch.delenv("RUN_TEXT_TO_SQL_E1", raising=False)

    with pytest.raises(SystemExit):
        _require_e1_environment(build_parser())


def test_report_payload_keeps_model_usage_unknown_and_hashes_inputs(
    tmp_path: Path,
) -> None:
    security_path = tmp_path / "security.json"
    truth_path = tmp_path / "truth.json"
    security_path.write_text("[]", encoding="utf-8")
    truth_path.write_text("{}", encoding="utf-8")
    _, cases = load_text_to_sql_e1_cases(
        Path("data/evaluation/text_to_sql_security_cases.json"),
        Path("data/evaluation/text_to_sql_e1_truth.json"),
    )
    legal_rows = {
        case.candidate.sql: case.expected_result
        for case in cases
        if case.expected_result is not None
    }

    class ResultExecutor:
        def execute(self, sql_candidate: str) -> SafeSQLExecutionResult:
            truth = legal_rows[sql_candidate]
            return SafeSQLExecutionResult(
                status="success",
                columns=truth.columns,
                rows=truth.rows,
                row_count=len(truth.rows),
                duration_ms=1.0,
            )

    report = evaluate_text_to_sql_e1(
        ScriptedTextToSQLRunner(
            ResultExecutor(),
            InMemoryTextToSQLTraceStore(),
        ),
        cases,
    )

    payload = build_report_payload(
        report=report,
        evaluated_at=datetime(2026, 8, 19, tzinfo=UTC),
        dataset_version="v2-5e1",
        security_cases_path=security_path,
        truth_path=truth_path,
        executor_configuration={
            "statement_timeout_ms": 1000,
            "max_rows": 100,
            "max_result_bytes": 65536,
            "max_concurrency": 4,
            "acquire_timeout_seconds": 0.1,
        },
        cleanup_count=25,
    )

    assert payload["real_model_called"] is False
    assert payload["usage"] == {
        "paid_model_calls": 0,
        "token_usage_collected": False,
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "cost_usd": None,
        "cost_note": (
            "No model was called. Token and model cost metrics are "
            "not applicable to E1 and remain unknown for real models."
        ),
    }
    assert payload["trace_cleanup"]["deleted_trace_count"] == 25
    assert len(payload["security_cases_sha256"]) == 64
    assert len(payload["truth_dataset_sha256"]) == 64
    assert len(payload["schema_context_sha256"]) == 64
    assert payload["report"]["overall_passed"] is True
    assert "OPENAI_API_KEY" not in json.dumps(payload)
