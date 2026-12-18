import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.evaluation.v2_7_large_holdout import (
    EXPECTED_RAG_COUNTS,
    EXPECTED_SQL_COUNTS,
    aggregate_stability,
    load_and_validate_large_holdout,
    validate_manifest_hashes,
    validate_no_leakage,
)
from app.retrieval.policy_documents import (
    chunk_policy_documents,
    load_policy_documents,
)
from app.text_to_sql.validator import validate_sql_candidate
from scripts.evaluate_v2_7_large_holdout import (
    BudgetExceeded,
    BudgetGuardedProvider,
)


ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "data/evaluation/v2_7_large_holdout_manifest.json"


def _load():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    paths = manifest["paths"]
    datasets = load_and_validate_large_holdout(
        ROOT / paths["rag_cases"],
        ROOT / paths["rag_golden"],
        ROOT / paths["sql_cases"],
        ROOT / paths["sql_golden"],
    )
    return manifest, datasets


def test_v2_7_contract_counts_and_runtime_golden_isolation() -> None:
    _, (rag_cases, rag_golden, sql_cases, sql_golden) = _load()

    assert len(rag_cases.cases) == len(rag_golden.golden) == 50
    assert len(sql_cases.cases) == len(sql_golden.golden) == 50
    assert {
        item.category: sum(case.category == item.category for case in rag_golden.golden)
        for item in rag_golden.golden
    } == EXPECTED_RAG_COUNTS
    assert {
        item.category: sum(case.category == item.category for case in sql_golden.golden)
        for item in sql_golden.golden
    } == EXPECTED_SQL_COUNTS
    assert set(rag_cases.cases[0].model_dump()) == {"case_id", "question", "as_of_date"}
    assert set(sql_cases.cases[0].model_dump()) == {"case_id", "question"}


def test_v2_7_is_disjoint_from_all_historical_case_files() -> None:
    manifest, (rag_cases, _, sql_cases, _) = _load()
    result = validate_no_leakage(
        new_rag_cases=rag_cases.cases,
        new_sql_cases=sql_cases.cases,
        historical_json_paths=[
            ROOT / item for item in manifest["paths"]["historical_case_files"]
        ],
    )
    assert result == {
        "passed": True,
        "duplicate_case_ids": [],
        "duplicate_normalized_questions": [],
        "historical_case_id_overlap": [],
        "historical_normalized_question_overlap": [],
        "historical_structural_fingerprint_overlap": [],
        "near_isomorphic_fingerprint_groups": [],
    }


def test_v2_7_rag_golden_chunks_exist_and_expected_are_effective() -> None:
    manifest, (rag_cases, rag_golden, _, _) = _load()
    chunks = {
        chunk.chunk_id: chunk
        for chunk in chunk_policy_documents(
            load_policy_documents(ROOT / manifest["paths"]["policy_corpus"])
        )
    }
    cases = {item.case_id: item for item in rag_cases.cases}
    for golden in rag_golden.golden:
        analysis_date = date.fromisoformat(cases[golden.case_id].as_of_date)
        assert set(golden.expected_chunk_ids + golden.excluded_chunk_ids) <= set(chunks)
        assert all(
            chunks[item].is_effective_on(analysis_date)
            for item in golden.expected_chunk_ids
        )


def test_v2_7_legal_reference_sql_passes_same_ast_validator() -> None:
    _, (_, _, _, sql_golden) = _load()
    legal = [item for item in sql_golden.golden if item.expectation == "generate"]
    assert len(legal) == 25
    for item in legal:
        result = validate_sql_candidate(item.result_constraint.reference_sql or "")
        assert result.decision == "allow", (item.case_id, result)


def test_v2_7_manifest_hashes_are_frozen() -> None:
    assert validate_manifest_hashes(ROOT, MANIFEST) == {
        "passed": True,
        "mismatches": [],
    }


def test_stability_uses_three_case_runs_not_three_independent_cases() -> None:
    runs = [
        {
            "cases": [
                {
                    "case_id": "a",
                    "duration_ms": run,
                    "outcome_correct": True,
                    "status": "sufficient",
                    "selected_chunk_ids": ["x"],
                }
            ]
        }
        for run in (1.0, 2.0, 3.0)
    ]
    result = aggregate_stability(runs)
    assert result["independent_case_count"] == 1
    assert result["case_run_count"] == 3
    assert result["repeat_consistency_rate"] == 1.0


class _NeverCalledProvider:
    model_name = "fake"
    max_output_tokens = 1000

    def __init__(self) -> None:
        self.called = False

    def usage_snapshot(self):
        return {
            "request_count": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
        }

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        self.called = True
        return "unexpected"


def test_budget_guard_refuses_reserved_request_before_provider_call() -> None:
    delegate = _NeverCalledProvider()
    provider = BudgetGuardedProvider(
        delegate,
        max_calls=1,
        max_total_tokens=5999,
        max_cost_usd=Decimal("2"),
        reserve_input_tokens=5000,
        max_output_tokens=1000,
        input_price_per_million=Decimal("0.2"),
        output_price_per_million=Decimal("1.2"),
    )
    with pytest.raises(BudgetExceeded):
        provider.generate("system", "user")
    assert delegate.called is False
