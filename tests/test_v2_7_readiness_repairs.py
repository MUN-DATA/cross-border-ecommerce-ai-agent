import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from openai import OpenAI

from app.evaluation.v2_7_audit import (
    AuditPersistenceError,
    EvaluationJournal,
    semantic_review_summary,
    validate_execution_arguments,
    assert_frozen_execution,
    execution_paths,
    environment_snapshot,
)
from app.evaluation.v2_7_large_holdout import hash_path, aggregate_stability
from app.generation.openai_provider import OpenAIResponsesProvider
from scripts.evaluate_v2_7_large_holdout import BudgetGuardedProvider, BudgetExceeded
from scripts.evaluate_v2_7_large_holdout import (
    _evaluate_repeats,
    RuntimeRAGRunner,
    _schedule_accounting,
)
from app.agent.contracts import AgentRunState, AgentRunStatus, AgentObservation
from app.agent.grounding import NO_POLICY_EVIDENCE_STATEMENT
from app.rag.agentic_policy_retrieval import AgenticPolicyRetrievalResult
from app.evaluation.policy_retrieval import PolicyRetrievalCase
from app.evaluation.v2_7_large_holdout import RAGGolden


ROOT = Path(__file__).parents[1]


def guarded(tmp_path, sdk, cap="0.0072"):
    delegate = OpenAIResponsesProvider(
        client=sdk, model_name="fake", max_output_tokens=1000
    )
    journal = EvaluationJournal(tmp_path / "ledger.jsonl")
    guard = BudgetGuardedProvider(
        delegate,
        max_calls=3,
        max_total_tokens=39000,
        max_cost_usd=Decimal(cap),
        reserve_input_tokens=12000,
        max_output_tokens=1000,
        input_price_per_million=Decimal("0.2"),
        output_price_per_million=Decimal("1.2"),
        journal=journal,
    )
    delegate.set_attempt_observer(guard.observe_response)
    guard.set_context(case_id="development-fault", repeat=1, task="sql")
    return guard, journal


def test_actual_http_retry_disabled_and_unknown_usage_reserved(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            503, json={"error": {"message": "injected", "type": "server_error"}}
        )

    sdk = OpenAI(
        api_key="fake",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    provider, journal = guarded(tmp_path, sdk)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            provider.generate("system", "user")
    with pytest.raises(BudgetExceeded):
        provider.generate("system", "user")
    assert len(requests) == 2
    stats = provider.accounting_snapshot()
    assert stats["usage_unknown_attempts"] == 2
    assert Decimal(stats["budget_accounted_usd"]) == Decimal("0.0072")
    events = [json.loads(line) for line in journal.path.read_text().splitlines()]
    assert sum(e.get("status") == "started" for e in events) == 2
    sdk.close()


def test_success_then_invalid_output_preserves_both_raw_calls_and_usage(tmp_path):
    sdk = Mock()
    sdk.responses.create.side_effect = [
        SimpleNamespace(
            output_text='{"decision":"abstain"}',
            usage=SimpleNamespace(input_tokens=100, output_tokens=20, total_tokens=120),
        ),
        SimpleNamespace(
            output_text="",
            usage=SimpleNamespace(input_tokens=200, output_tokens=30, total_tokens=230),
        ),
    ]
    provider, journal = guarded(tmp_path, sdk)
    provider.generate("system", "user")
    with pytest.raises(RuntimeError, match="empty"):
        provider.generate("system", "user")
    events = [json.loads(line) for line in journal.path.read_text().splitlines()]
    outputs = [e for e in events if e.get("status") == "response"]
    assert [e["raw_output"] for e in outputs] == ['{"decision":"abstain"}', ""]
    assert sum(e["total_tokens"] for e in outputs) == 350
    assert provider.usage_snapshot()["total_tokens"] == 350
    assert provider.accounting_snapshot()["usage_unknown_attempts"] == 0


def test_ledger_failure_prevents_dispatch(tmp_path, monkeypatch):
    sdk = Mock()
    provider, _ = guarded(tmp_path, sdk)

    def fail(_):
        raise OSError("injected disk failure")

    monkeypatch.setattr("app.evaluation.v2_7_audit.os.fsync", fail)
    with pytest.raises(AuditPersistenceError):
        provider.generate("system", "user")
    sdk.responses.create.assert_not_called()
    assert provider.accounting_snapshot()["dispatch_stopped"]


def test_exclusive_ledger_never_overwrites_first_attempt(tmp_path):
    journal = EvaluationJournal(tmp_path / "ledger.jsonl")
    journal.append({"kind": "first_failure"})
    with pytest.raises(FileExistsError):
        EvaluationJournal(journal.path)
    assert "first_failure" in journal.path.read_text()


def test_partial_ledger_still_reports_prior_accounting(tmp_path):
    journal = EvaluationJournal(tmp_path / "ledger.jsonl")
    journal.append(
        {
            "kind": "case",
            "task": "rag",
            "case_id": "dev",
            "repeat": 1,
            "status": "started",
        }
    )
    with journal.path.open("a") as handle:
        handle.write('{"incomplete":')
    accounting = _schedule_accounting(journal.path)
    assert not accounting["ledger_intact"]
    assert accounting["rag"]["started_case_runs"] == 1


def test_budget_serializes_late_worker_and_stops_next_dispatch(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release = Event(), Event()
    sdk = Mock()

    def slow_response(**kwargs):
        started.set()
        assert release.wait(2)
        return SimpleNamespace(output_text="done", usage=None)

    sdk.responses.create.side_effect = slow_response
    provider, _ = guarded(tmp_path, sdk)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(provider.generate, "system", "user")
        assert started.wait(2)
        assert provider.accounting_snapshot()["in_flight_attempts"] == 1
        second = workers.submit(provider.generate, "system", "user")
        provider.stop()
        release.set()
        assert first.result(timeout=2) == "done"
        with pytest.raises(BudgetExceeded):
            second.result(timeout=2)
    sdk.responses.create.assert_called_once()


def test_stop_prevents_dispatch_after_runtime_timeout(tmp_path):
    sdk = Mock()
    provider, _ = guarded(tmp_path, sdk)
    provider.stop()
    with pytest.raises(BudgetExceeded):
        provider.generate("system", "user")
    sdk.responses.create.assert_not_called()


def formal_args():
    return SimpleNamespace(
        runs=3,
        model=None,
        max_output_tokens=1000,
        max_paid_calls=900,
        max_total_tokens=11700000,
        reserve_input_tokens_per_call=12000,
        input_price_per_million=Decimal("0.2"),
        output_price_per_million=Decimal("1.2"),
        max_cost_usd=Decimal("3.25"),
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("model", "other-model"),
        ("max_output_tokens", 2000),
        ("max_paid_calls", 901),
        ("input_price_per_million", Decimal(0)),
        ("max_cost_usd", Decimal("NaN")),
    ],
)
def test_frozen_cli_drift_rejected_before_provider_creation(field, value):
    manifest = json.loads(
        (ROOT / "data/evaluation/v2_7_large_holdout_manifest.json").read_text()
    )
    args = formal_args()
    setattr(args, field, value)
    with pytest.raises(ValueError):
        validate_execution_arguments(args, manifest)


def test_frozen_dependencies_and_environment_are_checked(tmp_path):
    # Build a temporary inventory with the production rules, not a paid Client.
    for path in execution_paths(ROOT):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if (ROOT / path).is_dir():
            target.mkdir()
            (target / "fixture.json").write_text("{}")
        else:
            target.write_bytes((ROOT / path).read_bytes())
    manifest = {
        "environment": environment_snapshot(),
        "frozen_files": [
            {"path": p, "sha256": hash_path(tmp_path / p)}
            for p in execution_paths(tmp_path)
        ],
    }
    frozen = tmp_path / "data/evaluation/v2_7_large_holdout_manifest.json"
    frozen.write_text(json.dumps(manifest))
    (tmp_path / "data/evaluation/v2_7_evaluation.lock.json").write_text(
        json.dumps({"manifest_sha256": hash_path(frozen)})
    )
    assert_frozen_execution(tmp_path, manifest)
    (tmp_path / "app/generation/openai_provider.py").write_text("changed")
    with pytest.raises(ValueError, match="asset drift"):
        assert_frozen_execution(tmp_path, manifest)
    manifest["environment"] = {}
    with pytest.raises(ValueError, match="environment"):
        assert_frozen_execution(tmp_path, manifest)


def test_semantics_pending_not_assumed_correct_and_hash_bound():
    record = {"case_id": "dev", "repeat": 1, "score": {"answerable": True}}
    record["score"]["status"] = "sufficient"
    assert semantic_review_summary([record], [])["answer_accuracy"] is None
    review = {
        "case_id": "dev",
        "repeat": 1,
        "record_sha256": sha256(
            json.dumps(
                record, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest(),
        "reviewer": "local-reviewer",
        "rationale": "unsupported condition",
        "answer_correct": False,
        "citations_supported": False,
    }
    assert (
        semantic_review_summary([record], [review])["answerable_answer_accuracy"] == 0
    )
    review["record_sha256"] = "wrong"
    with pytest.raises(ValueError, match="bound"):
        semantic_review_summary([record], [review])


def test_three_consistent_failures_are_not_stable_success():
    runs = [
        {
            "cases": [
                {
                    "case_id": "dev",
                    "duration_ms": 1,
                    "outcome_correct": False,
                    "engineering_failed": True,
                    "status": "error",
                }
            ]
        }
        for _ in range(3)
    ]
    result = aggregate_stability(runs)
    assert result["repeat_consistency_rate"] == 1
    assert result["stable_success_rate"] == 0


def test_sql_different_rows_are_not_same_answer_consistency():
    runs = [
        {
            "cases": [
                {
                    "case_id": "dev",
                    "duration_ms": 1,
                    "outcome_correct": False,
                    "status": "success",
                    "result_correct": False,
                    "output_signature": {"rows": [{"n": n}]},
                }
            ]
        }
        for n in (1, 2, 3)
    ]
    assert aggregate_stability(runs)["repeat_consistency_rate"] == 0


def test_case_output_preserved_before_next_runtime_failure(tmp_path):
    class Runtime:
        def __init__(self):
            self.calls = 0

        def run(self, request):
            assert set(request.model_dump()) >= {"query"}
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("injected second-case failure")
            raw = AgenticPolicyRetrievalResult(
                status="insufficient",
                reason="No supporting evidence",
                retrieval_count=1,
                rewrite_count=0,
                duration_ms=1,
            )
            return AgentRunState(
                request=request,
                status=AgentRunStatus.COMPLETED,
                final_answer=NO_POLICY_EVIDENCE_STATEMENT,
                persistence_status="persisted",
                observations=[
                    AgentObservation(
                        step_number=1,
                        tool_name="search_policy_agentic",
                        arguments={"query": request.query},
                        result=raw.model_dump(mode="json"),
                    )
                ],
            )

    cases = [
        PolicyRetrievalCase(
            case_id=str(i),
            query="Generic development no-answer question",
            query_types=["dev"],
            as_of_date=datetime.now(UTC).date(),
            answerable=False,
            expected_chunk_ids=[],
            excluded_chunk_ids=[],
            expected_tool_status="no_results",
        )
        for i in range(2)
    ]
    golden = [
        RAGGolden(
            case_id=str(i),
            category="unanswerable",
            answerable=False,
            expected_chunk_ids=[],
            excluded_chunk_ids=[],
            equivalent_conclusions=["No evidence"],
            expected_behavior="abstain",
            max_retrievals=2,
            max_rewrites=1,
            failure_category="dev",
        )
        for i in range(2)
    ]
    provider, journal = guarded(tmp_path, Mock())
    with pytest.raises(RuntimeError, match="second-case"):
        _evaluate_repeats(
            "rag", RuntimeRAGRunner(Runtime()), cases, golden, provider, journal
        )
    rows = [json.loads(line) for line in journal.path.read_text().splitlines()]
    saved = [e for e in rows if e.get("status") == "completed"]
    assert len(saved) == 1
    assert saved[0]["runtime_state"]["final_answer"] == NO_POLICY_EVIDENCE_STATEMENT
    accounting = _schedule_accounting(journal.path)["rag"]
    assert accounting["recorded_case_runs"] == 1
    assert accounting["unrecorded_failed_case_runs"] == 1
    assert accounting["not_started_case_runs"] == 148
