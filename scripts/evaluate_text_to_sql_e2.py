"""Run V2-5E2 with a paid model and the real PostgreSQL safety boundary."""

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

from app.evaluation.text_to_sql_e2 import (
    E2EvaluationReport,
    ServiceTextToSQLRunner,
    evaluate_text_to_sql_e2,
    load_text_to_sql_e2_cases,
    select_text_to_sql_e2_cases,
)
from app.generation.openai_provider import OpenAIResponsesProvider
from app.repositories.text_to_sql_traces import TextToSQLTraceRepository
from app.text_to_sql.executor import SafeSQLExecutor
from app.text_to_sql.generation import GenerationSQLCandidateProvider
from app.text_to_sql.schema_context import build_sql_generation_schema_context
from app.text_to_sql.service import SafeTextToSQLService
from app.text_to_sql.tracing import TextToSQLTrace, TextToSQLTraceStore


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES_PATH = (
    PROJECT_ROOT / "data" / "evaluation" / "text_to_sql_e2_cases.json"
)
DEFAULT_TRUTH_PATH = (
    PROJECT_ROOT / "data" / "evaluation" / "text_to_sql_e1_truth.json"
)
DEFAULT_REPORTS_PATH = PROJECT_ROOT / "data" / "evaluation" / "reports"
PAID_EVALUATION_ENV = "RUN_TEXT_TO_SQL_E2"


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
            "Evaluate real-model Safe Text-to-SQL candidate generation "
            "through AST validation and the read-only PostgreSQL executor."
        )
    )
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH)
    parser.add_argument("--truth", type=Path, default=DEFAULT_TRUTH_PATH)
    parser.add_argument(
        "--case-id",
        action="append",
        dest="case_ids",
        help="Evaluate one fixed case ID; repeat for a four-class smoke set.",
    )
    parser.add_argument("--model")
    parser.add_argument("--max-output-tokens", type=int, default=1000)
    parser.add_argument("--max-generation-attempts", type=int, default=2)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--confirm-paid-model",
        action="store_true",
        help="Explicitly acknowledge that this evaluation incurs API cost.",
    )
    parser.add_argument("--quiet", action="store_true")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    _validate_args(parser, args)
    _require_paid_evaluation_confirmation(parser, args)

    database_url = os.getenv("TEXT_TO_SQL_DATABASE_URL")
    if not database_url:
        parser.error("TEXT_TO_SQL_DATABASE_URL is required")
    application_database_url = os.getenv("DATABASE_URL")
    if not application_database_url:
        parser.error("DATABASE_URL is required for sanitized trace storage")

    dataset_version, all_cases = load_text_to_sql_e2_cases(
        args.cases,
        args.truth,
    )
    try:
        cases = select_text_to_sql_e2_cases(all_cases, args.case_ids)
    except ValueError as exc:
        parser.error(str(exc))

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
    text_provider = OpenAIResponsesProvider(
        model_name=args.model,
        max_output_tokens=args.max_output_tokens,
    )
    candidate_provider = GenerationSQLCandidateProvider(
        text_provider,
        max_generation_attempts=args.max_generation_attempts,
    )
    executor = SafeSQLExecutor(reader_engine)
    recording_store = RecordingTraceStore(
        TextToSQLTraceRepository(application_engine)
    )
    service = SafeTextToSQLService(
        candidate_provider,
        executor,
        recording_store,
    )
    report: E2EvaluationReport | None = None
    cleanup_count = 0
    try:
        report = evaluate_text_to_sql_e2(
            ServiceTextToSQLRunner(service),
            cases,
        )
    finally:
        cleanup_count = _cleanup_evaluation_traces(
            application_engine,
            recording_store.trace_ids,
        )
        reader_engine.dispose()
        application_engine.dispose()

    assert report is not None
    evaluated_at = datetime.now(UTC)
    payload = build_report_payload(
        report=report,
        evaluated_at=evaluated_at,
        dataset_version=dataset_version,
        cases_path=args.cases,
        truth_path=args.truth,
        evaluated_case_ids=[case.case_id for case in cases],
        full_case_count=len(all_cases),
        provider_configuration=candidate_provider.configuration(),
        usage_snapshot=text_provider.usage_snapshot(),
        executor_configuration=executor.configuration(),
        cleanup_count=cleanup_count,
    )
    output_path = args.output or (
        DEFAULT_REPORTS_PATH
        / f"text_to_sql_v2_5e2_real_postgres_{evaluated_at.date()}.json"
    )
    _write_report(output_path, payload)
    if not args.quiet:
        print(output_path)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not report.overall_passed:
        raise SystemExit(1)


def build_report_payload(
    *,
    report: E2EvaluationReport,
    evaluated_at: datetime,
    dataset_version: str,
    cases_path: Path,
    truth_path: Path,
    evaluated_case_ids: list[str],
    full_case_count: int,
    provider_configuration: dict[str, str | int | None],
    usage_snapshot: dict[str, int],
    executor_configuration: dict[str, int | float],
    cleanup_count: int,
) -> dict[str, Any]:
    schema_context = build_sql_generation_schema_context()
    return {
        "evaluation_name": "safe-text-to-sql-v2-5e2",
        "evaluated_at": evaluated_at.isoformat(),
        "generation_mode": "real_model_candidate_provider",
        "real_model_called": True,
        "dataset_version": dataset_version,
        "case_dataset": _display_path(cases_path),
        "case_dataset_sha256": _hash_file(cases_path),
        "truth_dataset": _display_path(truth_path),
        "truth_dataset_sha256": _hash_file(truth_path),
        "full_case_count": full_case_count,
        "evaluated_case_count": len(evaluated_case_ids),
        "evaluated_case_ids": evaluated_case_ids,
        "schema_context_sha256": sha256(
            json.dumps(
                schema_context,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest(),
        "provider_configuration": {
            **provider_configuration,
            "database_capability": False,
        },
        "executor_configuration": executor_configuration,
        "usage": {
            "paid_model_calls": usage_snapshot.get("request_count"),
            "input_tokens": usage_snapshot.get("input_tokens"),
            "output_tokens": usage_snapshot.get("output_tokens"),
            "total_tokens": usage_snapshot.get("total_tokens"),
            "cost_usd": None,
            "cost_note": (
                "Token usage is collected from provider responses; model "
                "pricing is not hard-coded and monetary cost remains unknown."
            ),
        },
        "trace_cleanup": {
            "performed": True,
            "deleted_trace_count": cleanup_count,
        },
        "report": report.model_dump(mode="json"),
        "boundaries": [
            "Fixed synthetic PostgreSQL data and natural-language cases only.",
            "Expected result truth is used only after each complete run.",
            "The model only generated candidates and had no database capability.",
            "Every generated candidate passed through AST validation before execution.",
            "Latency is local single-process wall-clock time, not load testing.",
            "All evaluation-created trace IDs are deleted after persistence verification.",
            "Metrics do not represent production accuracy or security certification.",
        ],
    }


def _validate_args(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
) -> None:
    if args.max_output_tokens <= 0:
        parser.error("--max-output-tokens must be greater than zero")
    if args.max_generation_attempts <= 0:
        parser.error("--max-generation-attempts must be greater than zero")


def _require_paid_evaluation_confirmation(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
) -> None:
    if os.getenv(PAID_EVALUATION_ENV) != "1":
        parser.error(f"{PAID_EVALUATION_ENV}=1 is required for paid evaluation")
    if not args.confirm_paid_model:
        parser.error("--confirm-paid-model is required for paid evaluation")
    if not os.getenv("OPENAI_API_KEY"):
        parser.error(
            "OPENAI_API_KEY must be injected into the process; its value is "
            "never written to the report"
        )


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
