import argparse
import json
from datetime import UTC, date, datetime
from hashlib import sha256

import pytest

from app.retrieval.policy_documents import PolicyChunk
from app.retrieval.vector_index import PolicySearchMatch
from scripts.evaluate_agentic_policy_retrieval import (
    PAID_EVALUATION_ENV,
    _require_paid_evaluation_confirmation,
    _run_evaluation,
    _write_report,
    build_parser,
)


class FixedBackend:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.0,
        as_of_date: date | None = None,
    ) -> list[PolicySearchMatch]:
        self.calls.append(
            {
                "query": query,
                "top_k": top_k,
                "min_score": min_score,
                "as_of_date": as_of_date,
            }
        )
        chunk_id = (
            "policy#answer" if query == "有答案问题" else "policy#distractor"
        )
        return [
            PolicySearchMatch(
                chunk=PolicyChunk(
                    chunk_id=chunk_id,
                    document_id="policy",
                    title="合成政策",
                    section="测试章节",
                    content="用于脚本装配测试的政策内容。",
                    source="test-policy",
                    platform="test-marketplace",
                    policy_version="1.0",
                    effective_from=date(2026, 1, 1),
                ),
                score=0.2,
            )
        ]


class FixedGenerationProvider:
    model_name = "mock-assessment-model"

    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        payload = json.loads(user_prompt)
        self.payloads.append(payload)
        if payload["original_query"] == "有答案问题":
            return json.dumps(
                {
                    "decision": "answer",
                    "reason": "证据直接回答问题。",
                    "supporting_chunk_ids": ["policy#answer"],
                    "carry_forward_chunk_ids": [],
                    "rewritten_query": None,
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "decision": "abstain",
                "reason": "候选证据不能回答该问题。",
                "supporting_chunk_ids": [],
                "carry_forward_chunk_ids": [],
                "rewritten_query": None,
            },
            ensure_ascii=False,
        )

    def usage_snapshot(self) -> dict[str, int]:
        calls = len(self.payloads)
        return {
            "request_count": calls,
            "input_tokens": calls * 100,
            "output_tokens": calls * 20,
            "total_tokens": calls * 120,
        }


def build_args(cases_path, corpus_path) -> argparse.Namespace:
    return argparse.Namespace(
        cases=cases_path,
        corpus=corpus_path,
        case_ids=None,
        output=None,
        strategy="vector",
        model=None,
        top_k=5,
        min_score=-1.0,
        candidate_k=10,
        rrf_k=60,
        rerank_top_n=10,
        reranker_model="mock-reranker",
        max_retrievals=2,
        max_rewrites=1,
        timeout_seconds=5.0,
        confirm_paid_model=False,
        quiet=True,
    )


def test_mock_evaluation_wires_controller_scoring_hashes_and_usage(
    tmp_path,
) -> None:
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(
        json.dumps(
            [
                {
                    "case_id": "answerable",
                    "query": "有答案问题",
                    "query_types": ["test"],
                    "as_of_date": "2026-08-14",
                    "answerable": True,
                    "expected_chunk_ids": ["policy#answer"],
                    "excluded_chunk_ids": [],
                    "expected_tool_status": "success",
                },
                {
                    "case_id": "unanswerable",
                    "query": "无答案问题",
                    "query_types": ["test", "unanswerable"],
                    "as_of_date": "2026-08-14",
                    "answerable": False,
                    "expected_chunk_ids": [],
                    "excluded_chunk_ids": ["policy#distractor"],
                    "expected_tool_status": "no_results",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    corpus_path = tmp_path / "corpus"
    corpus_path.mkdir()
    (corpus_path / "policy.json").write_text("{}\n", encoding="utf-8")
    backend = FixedBackend()
    generation_provider = FixedGenerationProvider()

    payload = _run_evaluation(
        build_args(cases_path, corpus_path),
        backend=backend,
        generation_provider=generation_provider,
        evaluated_at=datetime(2026, 8, 18, tzinfo=UTC),
    )

    assert payload["evaluation_name"] == "agentic-policy-retrieval-v2-4d"
    assert payload["case_dataset_sha256"] == sha256(
        cases_path.read_bytes()
    ).hexdigest()
    assert payload["case_dataset_size"] == 2
    assert payload["evaluated_case_count"] == 2
    assert payload["assessment_configuration"]["model_name"] == (
        "mock-assessment-model"
    )
    assert payload["retrieval_configuration"]["min_score"] == -1.0
    assert payload["controller_configuration"] == {
        "assessment_provider": (
            "GenerationPolicyEvidenceAssessmentProvider"
        ),
        "max_retrievals": 2,
        "max_rewrites": 1,
        "timeout_seconds": 5.0,
    }
    assert payload["usage"] == {
        "paid_model_calls": 2,
        "input_tokens": 200,
        "output_tokens": 40,
        "total_tokens": 240,
        "cost_usd": None,
        "cost_note": (
            "Token usage is collected when exposed by the provider; "
            "model pricing is not hard-coded."
        ),
    }
    assert payload["report"]["outcome_accuracy"] == 1.0
    assert payload["report"]["answerable_correct_rate"] == 1.0
    assert payload["report"]["no_answer_rejection_rate"] == 1.0
    assert len(payload["report"]["cases"]) == 2
    assert all(call["min_score"] == -1.0 for call in backend.calls)
    assert all(
        "expected_chunk_ids" not in prompt
        and "excluded_chunk_ids" not in prompt
        for prompt in generation_provider.payloads
    )

    report_path = tmp_path / "report.json"
    _write_report(report_path, payload)
    assert json.loads(report_path.read_text(encoding="utf-8")) == payload
    assert not report_path.with_suffix(".json.tmp").exists()

    smoke_args = build_args(cases_path, corpus_path)
    smoke_args.case_ids = ["unanswerable"]
    smoke_provider = FixedGenerationProvider()
    smoke_payload = _run_evaluation(
        smoke_args,
        backend=FixedBackend(),
        generation_provider=smoke_provider,
        evaluated_at=datetime(2026, 8, 18, tzinfo=UTC),
    )
    assert smoke_payload["case_dataset_size"] == 2
    assert smoke_payload["evaluated_case_count"] == 1
    assert smoke_payload["evaluated_case_ids"] == ["unanswerable"]
    assert smoke_payload["usage"]["paid_model_calls"] == 1

    invalid_args = build_args(cases_path, corpus_path)
    invalid_args.case_ids = ["missing-case"]
    unused_provider = FixedGenerationProvider()
    with pytest.raises(ValueError, match="Unknown policy retrieval case IDs"):
        _run_evaluation(
            invalid_args,
            backend=FixedBackend(),
            generation_provider=unused_provider,
        )
    assert unused_provider.payloads == []


def test_real_evaluation_parser_uses_a_measured_api_time_budget() -> None:
    args = build_parser().parse_args([])

    assert args.timeout_seconds == 30.0


@pytest.mark.parametrize(
    ("environment_enabled", "confirmed", "key_present", "message"),
    [
        (False, False, False, f"{PAID_EVALUATION_ENV}=1"),
        (True, False, True, "--confirm-paid-model"),
        (True, True, False, "OPENAI_API_KEY"),
    ],
)
def test_paid_evaluation_requires_three_independent_confirmations(
    monkeypatch,
    capsys,
    environment_enabled: bool,
    confirmed: bool,
    key_present: bool,
    message: str,
) -> None:
    if environment_enabled:
        monkeypatch.setenv(PAID_EVALUATION_ENV, "1")
    else:
        monkeypatch.delenv(PAID_EVALUATION_ENV, raising=False)
    if key_present:
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-placeholder")
    else:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    parser = build_parser()
    args = parser.parse_args(
        ["--confirm-paid-model"] if confirmed else []
    )

    with pytest.raises(SystemExit):
        _require_paid_evaluation_confirmation(parser, args)

    assert message in capsys.readouterr().err
