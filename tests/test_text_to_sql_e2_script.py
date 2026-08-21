import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.evaluate_text_to_sql_e2 import (
    _require_paid_evaluation_confirmation,
    build_parser,
    build_report_payload,
)


class DummyPassingReport:
    def model_dump(self, *, mode: str) -> dict[str, bool]:
        assert mode == "json"
        return {"overall_passed": True}


@pytest.mark.parametrize(
    ("enabled", "confirmed", "has_key"),
    [
        (False, True, True),
        (True, False, True),
        (True, True, False),
    ],
)
def test_e2_script_requires_all_paid_safety_gates(
    monkeypatch,
    enabled: bool,
    confirmed: bool,
    has_key: bool,
) -> None:
    monkeypatch.setenv("RUN_TEXT_TO_SQL_E2", "1" if enabled else "0")
    if has_key:
        monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    else:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    args = build_parser().parse_args(
        ["--confirm-paid-model"] if confirmed else []
    )

    with pytest.raises(SystemExit):
        _require_paid_evaluation_confirmation(build_parser(), args)


def test_e2_report_records_usage_hashes_and_no_database_capability(
    tmp_path: Path,
) -> None:
    cases_path = Path("data/evaluation/text_to_sql_e2_cases.json")
    truth_path = Path("data/evaluation/text_to_sql_e1_truth.json")
    payload = build_report_payload(
        report=DummyPassingReport(),
        evaluated_at=datetime(2026, 8, 20, tzinfo=UTC),
        dataset_version="v2-5e2",
        cases_path=cases_path,
        truth_path=truth_path,
        evaluated_case_ids=[f"case-{index}" for index in range(16)],
        full_case_count=16,
        provider_configuration={
            "provider": "GenerationSQLCandidateProvider",
            "generation_provider": "OpenAIResponsesProvider",
            "model_name": "test-model",
            "max_output_tokens": 1000,
            "max_generation_attempts": 2,
            "prompt_sha256": "a" * 64,
        },
        usage_snapshot={
            "request_count": 16,
            "input_tokens": 1600,
            "output_tokens": 400,
            "total_tokens": 2000,
        },
        executor_configuration={
            "statement_timeout_ms": 1000,
            "max_rows": 100,
            "max_result_bytes": 65536,
            "max_concurrency": 4,
            "acquire_timeout_seconds": 0.1,
        },
        cleanup_count=16,
    )

    assert payload["real_model_called"] is True
    assert payload["provider_configuration"]["database_capability"] is False
    assert payload["usage"]["paid_model_calls"] == 16
    assert payload["usage"]["total_tokens"] == 2000
    assert payload["usage"]["cost_usd"] is None
    assert payload["trace_cleanup"]["deleted_trace_count"] == 16
    assert payload["report"]["overall_passed"] is True
    assert len(payload["case_dataset_sha256"]) == 64
    assert len(payload["truth_dataset_sha256"]) == 64
    serialized = json.dumps(payload)
    assert "OPENAI_API_KEY" not in serialized
    assert "postgresql://" not in serialized
