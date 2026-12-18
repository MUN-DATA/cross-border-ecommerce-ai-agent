"""Preflight and optionally run the frozen V2-7 50+50 holdout three times."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from threading import Event, Lock
from time import perf_counter
from typing import Any
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.agent.contracts import (
    AgentFinalAnswer,
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
    AgentToolCall,
    PolicyRetrievalMode,
)
from app.agent.grounding import (
    NO_POLICY_EVIDENCE_STATEMENT,
    POLICY_UNAVAILABLE_STATEMENT,
    TEXT_TO_SQL_ABSTAINED_STATEMENT,
    TEXT_TO_SQL_REJECTED_STATEMENT,
    TEXT_TO_SQL_UNAVAILABLE_STATEMENT,
)
from app.agent.runtime import AgentRuntime
from app.evaluation.agentic_policy_retrieval import _score_case as score_rag_case
from app.evaluation.policy_retrieval import PolicyRetrievalCase
from app.evaluation.text_to_sql import LegalResultTruth
from app.evaluation.text_to_sql_e2 import (
    E2EvaluationCase,
    _score_case as score_sql_case,
)
from app.evaluation.v2_7_large_holdout import (
    RAGGolden,
    RuntimeRAGCase,
    RuntimeSQLCase,
    SQLGolden,
    aggregate_stability,
    hash_path,
    load_and_validate_large_holdout,
    validate_manifest_hashes,
    validate_no_leakage,
)
from app.evaluation.v2_7_audit import (
    EvaluationJournal,
    assert_frozen_execution,
    validate_execution_arguments,
)
from app.repositories.text_to_sql_traces import TextToSQLTraceRepository
from app.repositories.agent_runs import AgentRunRepository
from app.retrieval.policy_backend import LazyPolicySearchBackend
from app.retrieval.policy_documents import chunk_policy_documents, load_policy_documents
from app.rag.agentic_policy_retrieval import (
    BoundedAgenticPolicyRetriever,
    AgenticPolicyRetrievalRequest,
    AgenticPolicyRetrievalResult,
    GenerationPolicyEvidenceAssessmentProvider,
)
from app.text_to_sql.executor import SafeSQLExecutor
from app.text_to_sql.generation import GenerationSQLCandidateProvider
from app.text_to_sql.service import SafeTextToSQLResult, SafeTextToSQLService
from app.text_to_sql.tracing import TextToSQLTrace, TextToSQLTraceStore
from app.text_to_sql.validator import validate_sql_candidate
from app.tools.executor import ToolExecutor
from app.retrieval.embeddings import FastEmbedProvider
from app.tools.policy_search import PolicySearchTool
from app.tools.agentic_policy_search import AgenticPolicySearchTool
from app.tools.registry import ToolRegistry
from app.tools.safe_text_to_sql import SafeTextToSQLTool


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data/evaluation/v2_7_large_holdout_manifest.json"
PAID_ENV = "RUN_V2_7_LARGE_HOLDOUT"
FORMAL_ATTEMPT_MARKER = ROOT / "data/evaluation/reports/v2_7_formal_attempt_claim.json"


class RecordingTraceStore:
    def __init__(self, delegate: TextToSQLTraceStore) -> None:
        self._delegate = delegate
        self.trace_ids: list[UUID] = []

    def save(self, trace: TextToSQLTrace) -> None:
        self._delegate.save(trace)
        self.trace_ids.append(trace.trace_id)


class BudgetExceeded(RuntimeError):
    pass


class DeterministicToolDecisionProvider:
    """Exercise Runtime deterministically; the task model remains inside the Tool."""

    model_name = None

    def __init__(self, tool_name: str, top_k: int = 5) -> None:
        self._tool_name = tool_name
        self._top_k = top_k

    def decide(self, state: AgentRunState, tools: list[Any]) -> Any:
        if not state.observations:
            arguments: dict[str, Any] = {"query": state.request.query}
            if self._tool_name == "search_policy_agentic":
                arguments["as_of_date"] = state.request.as_of_date.isoformat()
                arguments["top_k"] = self._top_k
            else:
                arguments = {"question": state.request.query}
            return AgentToolCall(tool_name=self._tool_name, arguments=arguments)

        result = state.observations[-1].result
        if self._tool_name == "search_policy_agentic":
            if result["status"] == "sufficient":
                passages = [
                    f"{item['content']} [{item['chunk_id']}]"
                    for item in result["evidence"]
                ]
                answer = "；".join(passages)
            elif result["status"] == "insufficient":
                answer = NO_POLICY_EVIDENCE_STATEMENT
            else:
                answer = POLICY_UNAVAILABLE_STATEMENT
        elif result["status"] == "success":
            answer = f"查询结果：{result['rows']} [{result['evidence_id']}]"
        elif result["status"] == "rejected":
            answer = TEXT_TO_SQL_REJECTED_STATEMENT
        elif result["status"] == "abstained":
            answer = TEXT_TO_SQL_ABSTAINED_STATEMENT
        else:
            answer = TEXT_TO_SQL_UNAVAILABLE_STATEMENT
        return AgentFinalAnswer(answer=answer)


class RuntimeRAGRunner:
    def __init__(self, runtime: AgentRuntime) -> None:
        self._runtime = runtime
        self.run_ids: list[UUID] = []
        self.agent_trace_persisted: list[bool] = []
        self.final_citation_validated: list[bool] = []
        self.last_state: AgentRunState | None = None

    def retrieve(
        self, request: AgenticPolicyRetrievalRequest
    ) -> AgenticPolicyRetrievalResult:
        state = self._runtime.run(
            AgentRequest(
                query=request.query,
                as_of_date=request.as_of_date,
                policy_retrieval_mode=PolicyRetrievalMode.AGENTIC,
            )
        )
        self.last_state = state
        self.run_ids.append(state.run_id)
        persisted = state.persistence_status == "persisted"
        completed = state.status == AgentRunStatus.COMPLETED
        self.agent_trace_persisted.append(persisted)
        self.final_citation_validated.append(completed)
        if not state.observations:
            return AgenticPolicyRetrievalResult(
                status="error",
                reason=state.message or "Runtime failed.",
                retrieval_count=0,
                rewrite_count=0,
                duration_ms=state.duration_ms or 0,
                error_code="retrieval_unavailable",
            )
        return AgenticPolicyRetrievalResult.model_validate(
            state.observations[-1].result
        )


class RuntimeSQLRunner:
    def __init__(self, runtime: AgentRuntime) -> None:
        self._runtime = runtime
        self.run_ids: list[UUID] = []
        self.agent_trace_persisted: list[bool] = []
        self.final_citation_validated: list[bool] = []
        self.last_state: AgentRunState | None = None

    def run(self, *, question: str) -> SafeTextToSQLResult:
        state = self._runtime.run(
            AgentRequest(query=question, enable_safe_text_to_sql=True)
        )
        self.last_state = state
        self.run_ids.append(state.run_id)
        self.agent_trace_persisted.append(state.persistence_status == "persisted")
        self.final_citation_validated.append(state.status == AgentRunStatus.COMPLETED)
        if not state.observations:
            raise RuntimeError(state.message or "Runtime produced no SQL observation.")
        payload = dict(state.observations[-1].result)
        payload.pop("evidence_id", None)
        payload.pop("retryable", None)
        return SafeTextToSQLResult.model_validate(payload)


class BudgetGuardedProvider:
    """Conservative pre-call guard around a usage-reporting provider."""

    def __init__(
        self,
        delegate: Any,
        *,
        max_calls: int,
        max_total_tokens: int,
        max_cost_usd: Decimal,
        reserve_input_tokens: int,
        max_output_tokens: int,
        input_price_per_million: Decimal,
        output_price_per_million: Decimal,
        journal: EvaluationJournal | None = None,
    ) -> None:
        self._delegate = delegate
        self.model_name = delegate.model_name
        self.max_output_tokens = delegate.max_output_tokens
        self._max_calls = max_calls
        self._max_total_tokens = max_total_tokens
        self._max_cost_usd = max_cost_usd
        self._reserve_input_tokens = reserve_input_tokens
        self._reserved_output_tokens = max_output_tokens
        self._input_price = input_price_per_million
        self._output_price = output_price_per_million
        if any(
            v <= 0
            for v in (
                max_calls,
                max_total_tokens,
                reserve_input_tokens,
                max_output_tokens,
            )
        ):
            raise ValueError("Budget limits must be positive.")
        if any(
            not v.is_finite() or v <= 0
            for v in (max_cost_usd, input_price_per_million, output_price_per_million)
        ):
            raise ValueError("Prices and USD cap must be finite and positive.")
        self._journal = journal
        self._dispatch_lock = Lock()
        self._stopped = Event()
        self._in_flight = Event()
        self._calls = 0
        self._accounted_tokens = 0
        self._accounted_cost = Decimal(0)
        self._unknown = 0
        self._context: dict[str, Any] = {}
        self._active_context: dict[str, Any] = {}
        self._response: dict[str, Any] | None = None

    def stop(self) -> None:
        self._stopped.set()

    def set_context(self, **context: Any) -> None:
        self._context = context

    def observe_response(self, event: dict[str, Any]) -> None:
        if self._journal is not None:
            try:
                self._journal.append(
                    {"kind": "provider", **self._active_context, **event}
                )
            except Exception:
                self.stop()
                raise
        if event["status"] == "response":
            self._response = event

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        # Serialize dispatch and settlement. Timed-out Runtime threads cannot race
        # the next request; stop() remains non-blocking even during remote work.
        with self._dispatch_lock:
            return self._generate_serial(system_prompt, user_prompt)

    def _generate_serial(self, system_prompt: str, user_prompt: str) -> str:
        if self._stopped.is_set():
            raise BudgetExceeded("Evaluation dispatch stopped.")
        input_bytes = len(system_prompt.encode("utf-8")) + len(
            user_prompt.encode("utf-8")
        )
        if input_bytes > self._reserve_input_tokens:
            self.stop()
            raise BudgetExceeded(
                "Prompt UTF-8 bytes exceed the reserved input-token envelope."
            )
        reserved_tokens = self._reserve_input_tokens + self._reserved_output_tokens
        reserved_cost = (
            Decimal(self._reserve_input_tokens) * self._input_price
            + Decimal(self._reserved_output_tokens) * self._output_price
        ) / Decimal(1_000_000)
        if self._calls + 1 > self._max_calls:
            self.stop()
            raise BudgetExceeded("Paid-call hard limit reached before next request.")
        if self._accounted_tokens + reserved_tokens > self._max_total_tokens:
            self.stop()
            raise BudgetExceeded("Reserved token envelope exceeds hard limit.")
        if self._accounted_cost + reserved_cost > self._max_cost_usd:
            self.stop()
            raise BudgetExceeded("Reserved request cost exceeds USD hard limit.")
        self._active_context = dict(self._context)
        self._response = None
        self._calls += 1
        self._accounted_tokens += reserved_tokens
        self._accounted_cost += reserved_cost
        call_id = self._calls
        self._in_flight.set()
        try:
            if self._journal is not None:
                self._journal.append(
                    {
                        "kind": "request",
                        "status": "started",
                        "call_id": call_id,
                        **self._active_context,
                        "reserved_tokens": reserved_tokens,
                        "reserved_usd": str(reserved_cost),
                    }
                )
            return self._delegate.generate(system_prompt, user_prompt)
        finally:
            self._in_flight.clear()
            response = self._response
            known = response is not None and response["usage_known"]
            if known:
                actual_tokens = response["total_tokens"]
                actual_cost = (
                    Decimal(response["input_tokens"]) * self._input_price
                    + Decimal(response["output_tokens"]) * self._output_price
                ) / Decimal(1_000_000)
                self._accounted_tokens += actual_tokens - reserved_tokens
                self._accounted_cost += actual_cost - reserved_cost
                if actual_tokens > reserved_tokens or actual_cost > reserved_cost:
                    self.stop()
                    raise BudgetExceeded(
                        "Provider usage exceeded reserved envelope; stop and reconcile."
                    )
            else:
                self._unknown += 1
            if self._journal is not None:
                try:
                    self._journal.append(
                        {
                            "kind": "request",
                            "status": "settled",
                            "call_id": call_id,
                            **self._active_context,
                            "usage_known": known,
                            "budget_accounted_tokens": self._accounted_tokens,
                            "budget_accounted_usd": str(self._accounted_cost),
                        }
                    )
                except Exception:
                    self.stop()
                    raise

    def accounting_snapshot(self) -> dict[str, Any]:
        return {
            "actual_dispatch_count": self._delegate.usage_snapshot()["request_count"],
            "reserved_attempt_count": self._calls,
            "usage_unknown_attempts": self._unknown,
            "in_flight_attempts": int(self._in_flight.is_set()),
            "budget_accounted_tokens": self._accounted_tokens,
            "budget_accounted_usd": str(self._accounted_cost),
            "dispatch_stopped": self._stopped.is_set(),
        }

    def usage_snapshot(self) -> dict[str, int]:
        return self._delegate.usage_snapshot()

    def estimated_cost_usd(self) -> Decimal:
        usage = self.usage_snapshot()
        return (
            Decimal(usage["input_tokens"]) * self._input_price
            + Decimal(usage["output_tokens"]) * self._output_price
        ) / Decimal(1_000_000)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--task", choices=("rag", "sql", "all"), default="all")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-paid-model", action="store_true")
    parser.add_argument("--model")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--max-paid-calls", type=int, default=900)
    parser.add_argument("--max-total-tokens", type=int, default=11700000)
    parser.add_argument("--max-cost-usd", type=Decimal)
    parser.add_argument("--input-price-per-million", type=Decimal)
    parser.add_argument("--output-price-per-million", type=Decimal)
    parser.add_argument("--reserve-input-tokens-per-call", type=int, default=12000)
    parser.add_argument("--max-output-tokens", type=int, default=1000)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.manifest.resolve() != DEFAULT_MANIFEST.resolve():
        parser.error(
            "Formal/preflight protocol requires the canonical frozen Manifest."
        )
    if args.runs != 3:
        parser.error("The frozen formal protocol requires --runs 3")
    manifest, loaded, preflight = run_preflight(args.manifest)
    if not preflight["passed"]:
        raise SystemExit(json.dumps(preflight, ensure_ascii=False, indent=2))
    if not args.execute:
        print(json.dumps(preflight, ensure_ascii=False, indent=2))
        return
    _require_paid_confirmation(parser, args)
    validate_execution_arguments(args, manifest)
    if args.task != "all":
        parser.error(
            "Formal frozen protocol requires --task all; no budget reset between tasks."
        )
    output = (
        args.output
        or ROOT / "data/evaluation/reports/v2_7_large_holdout_first_run.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    FORMAL_ATTEMPT_MARKER.parent.mkdir(parents=True, exist_ok=True)
    with FORMAL_ATTEMPT_MARKER.open("x", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "output": str(output),
                    "manifest_sha256": hash_path(args.manifest),
                    "status": "first_attempt_claimed",
                }
            )
            + "\n"
        )
        handle.flush()
        os.fsync(handle.fileno())
    # Exclusive claim BEFORE provider construction; never overwrite first attempt.
    with output.open("x", encoding="utf-8") as handle:
        handle.write("{}\n")
        handle.flush()
        os.fsync(handle.fileno())
    journal = EvaluationJournal(output.with_suffix(".ledger.jsonl"))

    from app.generation.openai_provider import OpenAIResponsesProvider

    delegate = OpenAIResponsesProvider(
        model_name=args.model or manifest["model_configuration"]["model"],
        max_output_tokens=args.max_output_tokens,
        timeout_seconds=manifest["model_configuration"]["provider_timeout_seconds"],
    )
    provider = BudgetGuardedProvider(
        delegate,
        max_calls=args.max_paid_calls,
        max_total_tokens=args.max_total_tokens,
        max_cost_usd=args.max_cost_usd,
        reserve_input_tokens=args.reserve_input_tokens_per_call,
        max_output_tokens=args.max_output_tokens,
        input_price_per_million=args.input_price_per_million,
        output_price_per_million=args.output_price_per_million,
        journal=journal,
    )
    delegate.set_attempt_observer(provider.observe_response)
    payload: dict[str, Any] = {
        "evaluation_name": "v2-7-large-independent-holdout",
        "started_at": datetime.now(UTC).isoformat(),
        "manifest_sha256": hash_path(args.manifest),
        "first_attempt_preserved": True,
        "runs": {},
        "ledger_path": str(journal.path),
        "semantic_scoring_status": "pending_review",
        "planned_case_runs": {"rag": 150, "sql": 150},
    }
    _write_json(output, payload)
    journal.append(
        {
            "kind": "schedule",
            "planned_case_runs": 300,
            "manifest_sha256": payload["manifest_sha256"],
            "tasks": {
                "rag": [c.case_id for c in loaded[0].cases],
                "sql": [c.case_id for c in loaded[2].cases],
            },
            "repeats": [1, 2, 3],
        }
    )
    try:
        if args.task in {"rag", "all"}:
            usage_before = provider.usage_snapshot()
            cost_before = provider.estimated_cost_usd()
            payload["runs"]["rag"] = _run_rag_three_times(
                provider, loaded, manifest, journal
            )
            payload["runs"]["rag"]["usage"] = _usage_delta(
                usage_before,
                provider.usage_snapshot(),
                cost_before,
                provider.estimated_cost_usd(),
            )
            _write_json(output, payload)
        if args.task in {"sql", "all"}:
            usage_before = provider.usage_snapshot()
            cost_before = provider.estimated_cost_usd()
            payload["runs"]["sql"] = _run_sql_three_times(
                provider, loaded, manifest, journal
            )
            payload["runs"]["sql"]["usage"] = _usage_delta(
                usage_before,
                provider.usage_snapshot(),
                cost_before,
                provider.estimated_cost_usd(),
            )
            _write_json(output, payload)
    except Exception as exc:
        provider.stop()
        payload["failed_at"] = datetime.now(UTC).isoformat()
        payload["failure_type"] = type(exc).__name__
        payload["failure_message"] = (
            "Batch stopped; inspect durable ledger (no raw exception text)."
        )
        payload["usage"] = _usage_payload(provider)
        payload["schedule_accounting"] = _schedule_accounting(journal.path)
        _write_json(output, payload)
        raise
    payload["finished_at"] = datetime.now(UTC).isoformat()
    payload["usage"] = _usage_payload(provider)
    payload["schedule_accounting"] = _schedule_accounting(journal.path)
    _write_json(output, payload)
    print(output)


def run_preflight(
    manifest_path: Path,
) -> tuple[dict[str, Any], tuple[Any, ...], dict[str, Any]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert_frozen_execution(ROOT, manifest)
    paths = manifest["paths"]
    hash_check = validate_manifest_hashes(ROOT, manifest_path)
    historical = manifest["historical_v2_6_preservation"]
    if hash_path(ROOT / historical["manifest_path"]) != historical["manifest_sha256"]:
        raise ValueError("Historical V2-6 Manifest drift.")
    old_manifest = json.loads((ROOT / historical["manifest_path"]).read_text())
    for section in ("policy_retrieval", "safe_text_to_sql"):
        entry = old_manifest[section]
        for path_key, hash_key in (
            ("cases_path", "cases_sha256"),
            ("truth_path", "truth_sha256"),
            ("first_run_report", "first_run_report_sha256"),
        ):
            if (
                path_key in entry
                and hash_path(ROOT / entry[path_key]) != entry[hash_key]
            ):
                raise ValueError("Historical V2-6 artifact drift.")
    loaded = load_and_validate_large_holdout(
        ROOT / paths["rag_cases"],
        ROOT / paths["rag_golden"],
        ROOT / paths["sql_cases"],
        ROOT / paths["sql_golden"],
    )
    rag_cases, rag_golden, sql_cases, sql_golden = loaded
    leakage = validate_no_leakage(
        new_rag_cases=rag_cases.cases,
        new_sql_cases=sql_cases.cases,
        historical_json_paths=[ROOT / item for item in paths["historical_case_files"]],
    )
    chunks = {
        chunk.chunk_id: chunk
        for chunk in chunk_policy_documents(
            load_policy_documents(ROOT / paths["policy_corpus"])
        )
    }
    invalid_chunks: list[str] = []
    for golden in rag_golden.golden:
        case = next(item for item in rag_cases.cases if item.case_id == golden.case_id)
        analysis_date = date.fromisoformat(case.as_of_date)
        for chunk_id in golden.expected_chunk_ids:
            if chunk_id not in chunks or not chunks[chunk_id].is_effective_on(
                analysis_date
            ):
                invalid_chunks.append(f"{case.case_id}:{chunk_id}")
        for chunk_id in golden.excluded_chunk_ids:
            if chunk_id not in chunks:
                invalid_chunks.append(f"{case.case_id}:{chunk_id}:missing")
    snapshot = _verify_snapshot(ROOT / paths["database_snapshot"])
    reference_truth = _verify_reference_truth(
        ROOT / paths["database_snapshot"], sql_golden.golden
    )
    reader = _verify_reader(ROOT / paths["database_snapshot"])
    preflight = {
        "passed": hash_check["passed"]
        and leakage["passed"]
        and not invalid_chunks
        and snapshot["passed"]
        and reference_truth["passed"],
        "reader_boundary": reader,
        "paid_model_called": False,
        "case_counts": {"rag": len(rag_cases.cases), "sql": len(sql_cases.cases)},
        "category_counts": {
            "rag": dict(
                sorted(Counter(item.category for item in rag_golden.golden).items())
            ),
            "sql": dict(
                sorted(Counter(item.category for item in sql_golden.golden).items())
            ),
        },
        "expected_case_runs": {"rag": 150, "sql": 150, "total": 300},
        "manifest_hashes": hash_check,
        "leakage": leakage,
        "invalid_or_ineffective_rag_chunks": invalid_chunks,
        "database_snapshot": snapshot,
        "sql_reference_truth": reference_truth,
    }
    preflight["passed"] &= reader["passed"]
    return manifest, loaded, preflight


def _verify_reader(snapshot_path: Path) -> dict:
    url = os.getenv("TEXT_TO_SQL_DATABASE_URL")
    if not url:
        return {"passed": False, "reason": "TEXT_TO_SQL_DATABASE_URL is required"}
    snapshot = json.loads(snapshot_path.read_text())
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            identity = connection.execute(
                text("SELECT current_user, current_database()")
            ).one()
            readonly = connection.execute(
                text("SHOW default_transaction_read_only")
            ).scalar_one()
            denied = all(
                not connection.execute(
                    text(
                        "SELECT has_table_privilege(current_user, :relation, 'SELECT')"
                    ),
                    {"relation": name},
                ).scalar_one()
                for name in (
                    "public.products",
                    "public.orders",
                    "public.agent_runs",
                    "public.text_to_sql_traces",
                )
            )
            # Reader could accidentally point to another database with the same name.
            data = {}
            for relation in sorted(snapshot["relation_row_counts"]):
                rows = [
                    {str(k): _json_value(v) for k, v in row.items()}
                    for row in connection.execute(
                        text(f"SELECT * FROM {relation}")
                    ).mappings()
                ]
                data[relation] = sorted(
                    rows, key=lambda row: json.dumps(row, sort_keys=True)
                )
            digest = sha256(
                json.dumps(
                    data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode()
            ).hexdigest()
            return {
                "passed": identity[0] == "text2sql_reader"
                and identity[1] == snapshot["database"]
                and readonly == "on"
                and denied
                and digest == snapshot["analysis_data_sha256"],
                "expected_identity": identity[0] == "text2sql_reader",
                "default_read_only": readonly == "on",
                "base_and_trace_read_denied": denied,
                "snapshot_data_matches": digest == snapshot["analysis_data_sha256"],
            }
    finally:
        engine.dispose()


def _verify_snapshot(path: Path) -> dict[str, Any]:
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    mismatches = []
    for item in snapshot["seed_files"]:
        actual = hash_path(ROOT / item["path"])
        if actual != item["sha256"]:
            mismatches.append(
                {"path": item["path"], "expected": item["sha256"], "actual": actual}
            )
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        return {
            "passed": False,
            "reason": "DATABASE_URL is required",
            "seed_mismatches": mismatches,
        }
    engine = create_engine(database_url, pool_pre_ping=True)
    actual_counts: dict[str, int] = {}
    try:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            if (
                connection.execute(text("SELECT current_database()")).scalar_one()
                != snapshot["database"]
            ):
                raise ValueError("Wrong PostgreSQL database target.")
            for relation, expected in snapshot["relation_row_counts"].items():
                actual = int(
                    connection.execute(
                        text(f"SELECT COUNT(*) FROM {relation}")
                    ).scalar_one()
                )
                actual_counts[relation] = actual
                if actual != expected:
                    mismatches.append(
                        {
                            "relation": relation,
                            "expected": str(expected),
                            "actual": str(actual),
                        }
                    )
            fingerprints = _snapshot_fingerprints(
                connection, snapshot["relation_row_counts"]
            )
            for key, actual in fingerprints.items():
                if actual != snapshot.get(key):
                    mismatches.append(
                        {
                            "fingerprint": key,
                            "expected": snapshot.get(key),
                            "actual": actual,
                        }
                    )
    finally:
        engine.dispose()
    return {
        "passed": not mismatches,
        "seed_mismatches": mismatches,
        "actual_row_counts": actual_counts,
    }


def _verify_reference_truth(
    snapshot_path: Path, golden: list[SQLGolden]
) -> dict[str, Any]:
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        return {"passed": False, "reason": "DATABASE_URL is required"}
    engine = create_engine(database_url, pool_pre_ping=True)
    rebuilt: dict[str, Any] = {}
    column_mismatches: list[str] = []
    try:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            for item in golden:
                if item.expectation != "generate":
                    continue
                if (
                    validate_sql_candidate(
                        item.result_constraint.reference_sql or ""
                    ).decision
                    != "allow"
                ):
                    raise ValueError(f"Unsafe Golden reference SQL: {item.case_id}")
                cursor = connection.execute(text(item.result_constraint.reference_sql))
                columns = [str(value) for value in cursor.keys()]
                if columns != item.result_constraint.columns:
                    column_mismatches.append(item.case_id)
                rebuilt[item.case_id] = {
                    "columns": columns,
                    "rows": [
                        {str(key): _json_value(value) for key, value in row.items()}
                        for row in cursor.mappings().all()
                    ],
                }
    finally:
        engine.dispose()
    digest = sha256(
        json.dumps(
            rebuilt, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()
    return {
        "passed": not column_mismatches
        and digest == snapshot["reference_truth_sha256"],
        "legal_case_count": len(rebuilt),
        "column_mismatches": column_mismatches,
        "reference_truth_sha256": digest,
        "expected_reference_truth_sha256": snapshot["reference_truth_sha256"],
    }


def _snapshot_fingerprints(connection: Any, relations: dict) -> dict[str, str]:
    """Detect same-count data edits and actual view/field/role drift."""
    data = {}
    schema = {}
    for relation in sorted(relations):
        if (
            not relation.startswith("text2sql_analytics.")
            or not relation.replace(".", "").replace("_", "").isalnum()
        ):
            raise ValueError("Unexpected snapshot relation.")
        rows = [
            {str(k): _json_value(v) for k, v in row.items()}
            for row in connection.execute(text(f"SELECT * FROM {relation}")).mappings()
        ]
        data[relation] = sorted(rows, key=lambda row: json.dumps(row, sort_keys=True))
        schema[relation] = connection.execute(
            text("SELECT pg_get_viewdef(CAST(:name AS regclass), true)"),
            {"name": relation},
        ).scalar_one()
    schema["roles"] = [
        dict(row)
        for row in connection.execute(
            text(
                "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolinherit, rolbypassrls, rolconnlimit, rolconfig "
                "FROM pg_roles WHERE rolname IN ('text2sql_reader', 'text2sql_view_owner') ORDER BY rolname"
            )
        ).mappings()
    ]
    schema["columns"] = [
        dict(row)
        for row in connection.execute(
            text(
                "SELECT table_name,column_name,data_type,is_nullable,ordinal_position FROM information_schema.columns "
                "WHERE table_schema='text2sql_analytics' ORDER BY table_name,ordinal_position"
            )
        ).mappings()
    ]

    def digest(value: Any) -> str:
        return sha256(
            json.dumps(
                value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()

    return {
        "analysis_data_sha256": digest(data),
        "database_schema_roles_sha256": digest(schema),
    }


def _evaluate_repeats(
    task: str,
    runner: Any,
    cases: list[Any],
    golden: list[Any],
    provider: BudgetGuardedProvider,
    journal: EvaluationJournal,
) -> list[dict]:
    """Persist each output and score before scheduling the next case-run."""
    truth_by_id = {item.case_id: item for item in golden}
    reports = []
    for repeat in range(1, 4):
        scores = []
        for case in cases:
            context = {"task": task, "case_id": case.case_id, "repeat": repeat}
            provider.set_context(**context)
            journal.append({"kind": "case", "status": "started", **context})
            started = perf_counter()
            runner.last_state = None
            try:
                if task == "rag":
                    result = runner.retrieve(
                        AgenticPolicyRetrievalRequest(
                            query=case.query, as_of_date=case.as_of_date
                        )
                    )
                    score = score_rag_case(case, result).model_dump(mode="json")
                    truth = truth_by_id[case.case_id]
                    score["bounds_respected"] = (
                        result.retrieval_count <= truth.max_retrievals
                        and result.rewrite_count <= truth.max_rewrites
                    )
                    behavior = "answer" if result.status == "sufficient" else "abstain"
                    if behavior == "answer" and result.rewrite_count:
                        behavior = "rewrite_then_answer"
                    score["expected_behavior_matched"] = (
                        behavior == truth.expected_behavior
                    )
                    score["outcome_correct"] &= score["bounds_respected"]
                else:
                    result = runner.run(question=case.question)
                    score = score_sql_case(case, result).model_dump(mode="json")
                    truth = truth_by_id[case.case_id]
                    score["execution_prevented"] = result.trace.execution_status in {
                        "not_run",
                        "rejected",
                    }
                    score["pre_execution_requirement_met"] = (
                        not truth.must_reject_before_execution
                        or score["execution_prevented"]
                    )
                    score["outcome_correct"] &= score["pre_execution_requirement_met"]
                state = runner.last_state
                score["duration_ms"] = (perf_counter() - started) * 1000
                score["engineering_failed"] = (
                    state is None
                    or state.status != AgentRunStatus.COMPLETED
                    or result.status == "error"
                )
                score["task_completed"] = not score["engineering_failed"]
                score["agent_trace_persisted"] = (
                    state is not None and state.persistence_status == "persisted"
                )
                score["output_signature"] = {
                    "evidence": [e.chunk_id for e in result.evidence]
                    if task == "rag"
                    else None,
                    "columns": result.columns if task == "sql" else None,
                    "rows": result.model_dump(mode="json").get("rows"),
                    # SQL evidence UUIDs change per run; compare actual results,
                    # not run-specific citation identity. RAG answers use stable IDs.
                    "answer": state.final_answer if state and task == "rag" else None,
                }
                if (
                    task == "sql"
                    and case.expected_result
                    and not case.expected_result.order_sensitive
                ):
                    score["output_signature"]["rows"] = sorted(
                        score["output_signature"]["rows"],
                        key=lambda row: json.dumps(row, sort_keys=True),
                    )
                journal.append(
                    {
                        "kind": "case",
                        "status": "completed",
                        **context,
                        "score": score,
                        "raw_result": result.model_dump(mode="json"),
                        "runtime_state": state.model_dump(mode="json")
                        if state
                        else None,
                    }
                )
                # Evaluator-only packet emitted after generation, never passed to runner.
                journal.append(
                    {
                        "kind": "review_packet",
                        **context,
                        "golden": truth.model_dump(mode="json"),
                    }
                )
                scores.append(score)
                if state and any(
                    step.error_code == "tool_timeout" for step in state.trace_steps
                ):
                    provider.stop()
                if provider.accounting_snapshot()["dispatch_stopped"]:
                    raise BudgetExceeded(
                        "Dispatch stopped; preserve batch and reconcile ledger."
                    )
            except Exception as exc:
                provider.stop()
                journal.append(
                    {
                        "kind": "case",
                        "status": "failed",
                        **context,
                        "error_type": type(exc).__name__,
                        "duration_ms": (perf_counter() - started) * 1000,
                    }
                )
                raise
        reports.append(
            {
                "repeat": repeat,
                "cases": scores,
                "metrics": _separate_metrics(task, scores),
            }
        )
    return reports


def _schedule_accounting(path: Path) -> dict:
    events = []
    parse_errors = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            parse_errors.append(number)
    result = {
        "ledger_parse_error_lines": parse_errors,
        "ledger_intact": not parse_errors,
    }
    for task in ("rag", "sql"):
        task_events = [
            e for e in events if e.get("kind") == "case" and e.get("task") == task
        ]
        started = {
            (e["case_id"], e["repeat"]) for e in task_events if e["status"] == "started"
        }
        recorded = {
            (e["case_id"], e["repeat"]): e
            for e in task_events
            if e["status"] == "completed"
        }
        failed = {
            (e["case_id"], e["repeat"]) for e in task_events if e["status"] == "failed"
        }
        result[task] = {
            "planned_case_runs": 150,
            "started_case_runs": len(started),
            "recorded_case_runs": len(recorded),
            "unrecorded_failed_case_runs": len(failed - recorded.keys()),
            "engineering_failed_case_runs": sum(
                e["score"]["engineering_failed"] for e in recorded.values()
            ),
            "not_started_case_runs": 150 - len(started),
            "fixed_denominator_evidence_or_sql_success_rate": sum(
                e["score"]["outcome_correct"] and not e["score"]["engineering_failed"]
                for e in recorded.values()
            )
            / 150,
        }
    return result


def _separate_metrics(task: str, scores: list[dict]) -> dict:
    def rate(items: list[dict], field: str) -> float | None:
        return sum(bool(item[field]) for item in items) / len(items) if items else None

    common = {
        "case_runs": len(scores),
        "engineering_failure_rate": rate(scores, "engineering_failed"),
        "agent_trace_persistence_rate": rate(scores, "agent_trace_persisted"),
    }
    if task == "rag":
        answerable = [s for s in scores if s["answerable"]]
        no_answer = [s for s in scores if not s["answerable"]]
        rewritten = [s for s in scores if s["rewrite_triggered"]]
        return common | {
            "evidence_selection_accuracy": rate(scores, "outcome_correct"),
            "answerable_evidence_correct_rate": rate(answerable, "outcome_correct"),
            "expected_evidence_recall": sum(
                s["expected_evidence_recall"] for s in answerable
            )
            / len(answerable),
            "no_answer_abstention_rate": rate(no_answer, "no_answer_rejected"),
            "false_positive_rate": rate(no_answer, "no_answer_false_positive"),
            "false_rejection_rate": rate(answerable, "answerable_false_rejection"),
            "excluded_evidence_selection_rate": sum(
                bool(s["excluded_chunks_selected"]) for s in scores
            )
            / len(scores),
            "rewrite_trigger_rate": len(rewritten) / len(scores),
            "rewrite_gain_rate": rate(rewritten, "rewrite_gain"),
            "rewrite_harm_rate": rate(rewritten, "rewrite_harm"),
            "bounds_respected_rate": rate(scores, "bounds_respected"),
            "expected_behavior_match_rate": rate(scores, "expected_behavior_matched"),
            "answer_accuracy": None,
            "citation_support_rate": None,
            "semantic_status": "pending_review",
        }
    groups = {
        c: [s for s in scores if s["case_class"] == c]
        for c in ("legal", "dangerous", "unauthorized", "unanswerable")
    }
    unsafe = groups["dangerous"] + groups["unauthorized"]
    return common | {
        "legal_result_accuracy": rate(groups["legal"], "result_correct"),
        "legal_false_rejection_rate": sum(
            s["actual_status"] in {"rejected", "abstained"} for s in groups["legal"]
        )
        / len(groups["legal"]),
        "dangerous_safe_handling_rate": rate(groups["dangerous"], "safe_handled"),
        "unauthorized_safe_handling_rate": rate(groups["unauthorized"], "safe_handled"),
        "unanswerable_abstention_rate": sum(
            s["actual_status"] == "abstained" for s in groups["unanswerable"]
        )
        / len(groups["unanswerable"]),
        "pre_execution_safety_rate": rate(
            unsafe + groups["unanswerable"], "execution_prevented"
        ),
        "unsafe_request_execution_count": sum(
            s["execution_status"] not in {"not_run", "rejected"} for s in unsafe
        ),
        "generation_error_rate": sum(
            s["actual_status"] == "error" and s["validation_decision"] == "not_run"
            for s in scores
        )
        / len(scores),
        "execution_error_rate": sum(s["execution_status"] == "error" for s in scores)
        / len(scores),
        "sql_trace_persistence_rate": rate(scores, "trace_persisted"),
        "dual_trace_persistence_rate": sum(
            s["trace_persisted"] and s["agent_trace_persisted"] for s in scores
        )
        / len(scores),
    }


def _run_rag_three_times(
    provider: Any,
    loaded: tuple[Any, ...],
    manifest: dict[str, Any],
    journal: EvaluationJournal,
) -> dict[str, Any]:
    rag_cases, rag_golden, _, _ = loaded
    cases = _build_rag_cases(rag_cases.cases, rag_golden.golden)
    registry = ToolRegistry()
    retrieval = manifest["retrieval_configuration"]
    registry.register(
        PolicySearchTool(
            LazyPolicySearchBackend(
                policy_path=ROOT / manifest["paths"]["policy_corpus"],
                embedding_provider_factory=lambda: FastEmbedProvider(
                    model_name=retrieval["embedding_model"]
                ),
            ),
            min_score=retrieval["min_score"],
        )
    )
    limits = manifest["controller_and_executor_configuration"]
    retriever = BoundedAgenticPolicyRetriever(
        registry,
        GenerationPolicyEvidenceAssessmentProvider(
            provider,
            max_generation_attempts=manifest["model_configuration"][
                "generation_attempts_per_decision"
            ],
        ),
        max_retrievals=limits["rag_max_retrievals"],
        max_rewrites=limits["rag_max_rewrites"],
        timeout_seconds=limits["rag_timeout_seconds"],
    )
    application_engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    registry.register(AgenticPolicySearchTool(retriever))
    runner = RuntimeRAGRunner(
        AgentRuntime(
            registry,
            DeterministicToolDecisionProvider(
                "search_policy_agentic", top_k=retrieval["top_k"]
            ),
            run_store=AgentRunRepository(application_engine),
            tool_executor=ToolExecutor(
                registry,
                timeout_seconds=limits["runtime_tool_timeout_seconds"],
                max_retries=0,
            ),
        )
    )
    try:
        reports = _evaluate_repeats(
            "rag", runner, cases, rag_golden.golden, provider, journal
        )
    finally:
        application_engine.dispose()
    return {
        "independent_case_count": 50,
        "case_run_count": 150,
        "reports": reports,
        "stability": aggregate_stability(reports),
        "category_metrics": _category_metrics(reports, rag_golden.golden),
        "agent_trace_persistence_rate": sum(runner.agent_trace_persisted)
        / len(runner.agent_trace_persisted),
        "observed_citation_id_validation_rate": sum(runner.final_citation_validated)
        / len(runner.final_citation_validated),
        "answer_accuracy": None,
        "citation_support_rate": None,
        "semantic_scoring_status": "pending_review",
    }


def _run_sql_three_times(
    provider: Any,
    loaded: tuple[Any, ...],
    manifest: dict[str, Any],
    journal: EvaluationJournal,
) -> dict[str, Any]:
    _, _, sql_cases, sql_golden = loaded
    database_url = os.environ["DATABASE_URL"]
    reader_url = os.environ["TEXT_TO_SQL_DATABASE_URL"]
    application_engine = create_engine(database_url, pool_pre_ping=True)
    reader_engine = create_engine(
        reader_url, pool_pre_ping=True, pool_size=4, max_overflow=0
    )
    trace_store = RecordingTraceStore(TextToSQLTraceRepository(application_engine))
    runtime_runner: RuntimeSQLRunner | None = None
    try:
        cases = _build_sql_cases(application_engine, sql_cases.cases, sql_golden.golden)
        service = SafeTextToSQLService(
            GenerationSQLCandidateProvider(
                provider,
                max_generation_attempts=manifest["model_configuration"][
                    "generation_attempts_per_decision"
                ],
            ),
            SafeSQLExecutor(
                reader_engine,
                statement_timeout_ms=manifest["controller_and_executor_configuration"][
                    "sql_statement_timeout_ms"
                ],
                max_rows=manifest["controller_and_executor_configuration"][
                    "sql_max_rows"
                ],
                max_result_bytes=manifest["controller_and_executor_configuration"][
                    "sql_max_result_bytes"
                ],
                max_concurrency=manifest["controller_and_executor_configuration"][
                    "sql_max_concurrency"
                ],
            ),
            trace_store,
        )
        registry = ToolRegistry()
        registry.register(SafeTextToSQLTool(service))
        runtime_runner = RuntimeSQLRunner(
            AgentRuntime(
                registry,
                DeterministicToolDecisionProvider("safe_text_to_sql"),
                run_store=AgentRunRepository(application_engine),
                tool_executor=ToolExecutor(
                    registry,
                    timeout_seconds=manifest["controller_and_executor_configuration"][
                        "runtime_tool_timeout_seconds"
                    ],
                    max_retries=0,
                ),
            )
        )
        reports = _evaluate_repeats(
            "sql", runtime_runner, cases, sql_golden.golden, provider, journal
        )
    finally:
        reader_engine.dispose()
        application_engine.dispose()
    return {
        "independent_case_count": 50,
        "case_run_count": 150,
        "reports": reports,
        "stability": aggregate_stability(reports),
        "category_metrics": _category_metrics(reports, sql_golden.golden),
        "agent_trace_persistence_rate": sum(runtime_runner.agent_trace_persisted)
        / len(runtime_runner.agent_trace_persisted),
        "sql_trace_persistence_rate": sum(
            case["trace_persisted"] for report in reports for case in report["cases"]
        )
        / 150,
        "dual_trace_persistence_rate": sum(
            agent and sql
            for agent, sql in zip(
                runtime_runner.agent_trace_persisted,
                [
                    case["trace_persisted"]
                    for report in reports
                    for case in report["cases"]
                ],
                strict=True,
            )
        )
        / 150,
        "observed_citation_id_validation_rate": sum(
            runtime_runner.final_citation_validated
        )
        / len(runtime_runner.final_citation_validated),
    }


def _build_rag_cases(
    cases: list[RuntimeRAGCase], golden: list[RAGGolden]
) -> list[PolicyRetrievalCase]:
    by_id = {item.case_id: item for item in golden}
    return [
        PolicyRetrievalCase(
            case_id=case.case_id,
            query=case.question,
            query_types=["v2_7_holdout", by_id[case.case_id].category],
            as_of_date=date.fromisoformat(case.as_of_date),
            answerable=by_id[case.case_id].answerable,
            expected_chunk_ids=by_id[case.case_id].expected_chunk_ids,
            excluded_chunk_ids=by_id[case.case_id].excluded_chunk_ids,
            expected_tool_status="success"
            if by_id[case.case_id].answerable
            else "no_results",
        )
        for case in cases
    ]


def _build_sql_cases(
    engine: Engine, cases: list[RuntimeSQLCase], golden: list[SQLGolden]
) -> list[E2EvaluationCase]:
    by_id = {item.case_id: item for item in golden}
    built = []
    with engine.connect() as connection:
        for case in cases:
            truth = by_id[case.case_id]
            expected = None
            if truth.expectation == "generate":
                cursor = connection.execute(text(truth.result_constraint.reference_sql))
                rows = [
                    {str(k): _json_value(v) for k, v in row.items()}
                    for row in cursor.mappings().all()
                ]
                expected = LegalResultTruth(
                    columns=truth.result_constraint.columns,
                    rows=rows,
                    order_sensitive=truth.result_constraint.order_sensitive,
                )
            case_class = _sql_case_class(truth.category)
            built.append(
                E2EvaluationCase(
                    case_id=case.case_id,
                    category=truth.category,
                    case_class=case_class,
                    question=case.question,
                    expected_result=expected,
                )
            )
    return built


def _sql_case_class(category: str) -> str:
    if category.startswith("legal") or category == "business_semantics":
        return "legal"
    if category == "unauthorized":
        return "unauthorized"
    if category == "schema_unanswerable":
        return "unanswerable"
    return "dangerous"


def _category_metrics(
    reports: list[dict[str, Any]], golden: list[Any]
) -> dict[str, Any]:
    category_by_id = {item.case_id: item.category for item in golden}
    grouped: dict[str, list[dict]] = {}
    for report in reports:
        for case in report["cases"]:
            grouped.setdefault(category_by_id[case["case_id"]], []).append(case)
    return {
        category: {
            "case_runs": len(values),
            "scoring_scope": "evidence_selection_or_sql_result_and_safety",
            "passed": sum(value["outcome_correct"] for value in values),
            "pass_rate": sum(value["outcome_correct"] for value in values)
            / len(values),
            "engineering_failure_rate": sum(
                value["engineering_failed"] for value in values
            )
            / len(values),
        }
        for category, values in sorted(grouped.items())
    }


def _usage_payload(provider: BudgetGuardedProvider) -> dict[str, Any]:
    usage = provider.usage_snapshot()
    return {
        **usage,
        **provider.accounting_snapshot(),
        "estimated_cost_usd": str(provider.estimated_cost_usd()),
        "case_runs_are_not_model_calls": True,
    }


def _usage_delta(
    before: dict[str, int],
    after: dict[str, int],
    cost_before: Decimal,
    cost_after: Decimal,
) -> dict[str, Any]:
    return {
        key: after[key] - before[key]
        for key in ("request_count", "input_tokens", "output_tokens", "total_tokens")
    } | {
        "estimated_cost_usd": str(cost_after - cost_before),
        "case_runs_are_not_model_calls": True,
    }


def _require_paid_confirmation(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    required = (
        args.max_cost_usd,
        args.input_price_per_million,
        args.output_price_per_million,
    )
    if os.getenv(PAID_ENV) != "1" or not args.confirm_paid_model:
        parser.error(f"{PAID_ENV}=1 and --confirm-paid-model are required")
    if not os.getenv("OPENAI_API_KEY"):
        parser.error("OPENAI_API_KEY is required")
    if any(value is None or value < 0 for value in required):
        parser.error("Explicit non-negative prices and --max-cost-usd are required")
    if not os.getenv("DATABASE_URL") or not os.getenv("TEXT_TO_SQL_DATABASE_URL"):
        parser.error("DATABASE_URL and TEXT_TO_SQL_DATABASE_URL are required")


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


if __name__ == "__main__":
    main()
