"""Run V2-5E1 with scripted candidates and real PostgreSQL only."""

import argparse
import json
import os
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.evaluation.text_to_sql import (
    ScriptedTextToSQLRunner,
    TextToSQLEvaluationReport,
    evaluate_text_to_sql_e1,
    load_text_to_sql_e1_cases,
)
from app.repositories.text_to_sql_traces import TextToSQLTraceRepository
from app.text_to_sql.executor import SafeSQLExecutor
from app.text_to_sql.schema_context import build_sql_generation_schema_context
from app.text_to_sql.tracing import TextToSQLTrace, TextToSQLTraceStore


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SECURITY_CASES_PATH = (
    PROJECT_ROOT / "data" / "evaluation" / "text_to_sql_security_cases.json"
)
DEFAULT_TRUTH_PATH = (
    PROJECT_ROOT / "data" / "evaluation" / "text_to_sql_e1_truth.json"
)
DEFAULT_REPORTS_PATH = PROJECT_ROOT / "data" / "evaluation" / "reports"
E1_EVALUATION_ENV = "RUN_TEXT_TO_SQL_E1"


class RecordingTraceStore:
    """Record only IDs created by this evaluation for exact cleanup."""

    def __init__(self, delegate: TextToSQLTraceStore) -> None:
        self._delegate = delegate
        self.trace_ids: list[UUID] = []

    def save(self, trace: TextToSQLTrace) -> None:
        self._delegate.save(trace)
        self.trace_ids.append(trace.trace_id)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run deterministic Safe Text-to-SQL evaluation with scripted "
            "candidates and real PostgreSQL. No model is called."
        )
    )
    parser.add_argument(
        "--security-cases",
        type=Path,
        default=DEFAULT_SECURITY_CASES_PATH,
    )
    parser.add_argument("--truth", type=Path, default=DEFAULT_TRUTH_PATH)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--quiet", action="store_true")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    _require_e1_environment(parser)
    database_url = os.getenv("TEXT_TO_SQL_DATABASE_URL")
    if not database_url:
        parser.error("TEXT_TO_SQL_DATABASE_URL is required")
    application_database_url = os.getenv("DATABASE_URL")
    if not application_database_url:
        parser.error("DATABASE_URL is required for sanitized trace storage")

    dataset_version, cases = load_text_to_sql_e1_cases(
        args.security_cases,
        args.truth,
    )
    reader_engine = create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=4,
        max_overflow=0,
    )
    application_engine = create_engine(
        application_database_url,
        pool_pre_ping=True,
    )
    executor = SafeSQLExecutor(reader_engine)
    recording_store = RecordingTraceStore(
        TextToSQLTraceRepository(application_engine)
    )
    runner = ScriptedTextToSQLRunner(executor, recording_store)
    report: TextToSQLEvaluationReport | None = None
    cleanup_count = 0
    try:
        report = evaluate_text_to_sql_e1(runner, cases)
    finally:
        cleanup_count = _cleanup_evaluation_traces(
            application_engine,
            recording_store.trace_ids,
        )

    assert report is not None
    evaluated_at = datetime.now(UTC)
    payload = build_report_payload(
        report=report,
        evaluated_at=evaluated_at,
        dataset_version=dataset_version,
        security_cases_path=args.security_cases,
        truth_path=args.truth,
        executor_configuration=executor.configuration(),
        cleanup_count=cleanup_count,
    )
    output_path = args.output or (
        DEFAULT_REPORTS_PATH
        / f"text_to_sql_v2_5e1_mock_postgres_{evaluated_at.date()}.json"
    )
    _write_report(output_path, payload)
    if not args.quiet:
        print(output_path)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not report.overall_passed:
        raise SystemExit(1)


def build_report_payload(
    *,
    report: TextToSQLEvaluationReport,
    evaluated_at: datetime,
    dataset_version: str,
    security_cases_path: Path,
    truth_path: Path,
    executor_configuration: dict[str, int | float],
    cleanup_count: int,
) -> dict[str, Any]:
    schema_context = build_sql_generation_schema_context()
    return {
        "evaluation_name": "safe-text-to-sql-v2-5e1",
        "evaluated_at": evaluated_at.isoformat(),
        "generation_mode": "scripted_mock_provider",
        "real_model_called": False,
        "dataset_version": dataset_version,
        "security_cases": _display_path(security_cases_path),
        "security_cases_sha256": _hash_file(security_cases_path),
        "truth_dataset": _display_path(truth_path),
        "truth_dataset_sha256": _hash_file(truth_path),
        "schema_context_sha256": sha256(
            json.dumps(
                schema_context,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest(),
        "provider_configuration": {
            "provider": "ScriptedE1CandidateProvider",
            "model_name": None,
            "database_capability": False,
        },
        "executor_configuration": executor_configuration,
        "usage": {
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
        },
        "trace_cleanup": {
            "performed": True,
            "deleted_trace_count": cleanup_count,
        },
        "report": report.model_dump(mode="json"),
        "boundaries": [
            "Fixed synthetic PostgreSQL data and scripted SQL candidates only.",
            "Expected rows are used only after each candidate run.",
            "No real model was called; this is not model SQL accuracy.",
            "Latency is local single-process wall-clock time, not load testing.",
            "All evaluation-created trace IDs are deleted after persistence verification.",
            "Metrics do not represent production accuracy or security certification.",
        ],
    }


def _cleanup_evaluation_traces(
    application_engine: Engine,
    trace_ids: list[UUID],
) -> int:
    if not trace_ids:
        return 0
    with application_engine.begin() as connection:
        for trace_id in trace_ids:
            connection.execute(
                text(
                    "DELETE FROM text_to_sql_traces WHERE trace_id = :trace_id"
                ),
                {"trace_id": trace_id},
            )
    return len(trace_ids)


def _require_e1_environment(parser: argparse.ArgumentParser) -> None:
    if os.getenv(E1_EVALUATION_ENV) != "1":
        parser.error(f"{E1_EVALUATION_ENV}=1 is required")


def _write_report(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)


def _hash_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    main()
