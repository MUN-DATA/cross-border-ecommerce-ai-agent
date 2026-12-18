import json
from hashlib import sha256
from pathlib import Path

from app.evaluation.policy_retrieval import load_policy_retrieval_cases
from app.evaluation.text_to_sql_e2 import load_text_to_sql_e2_cases
from app.retrieval.policy_documents import (
    chunk_policy_documents,
    load_policy_documents,
)
from scripts.evaluate_policy_retrieval import _hash_corpus


ROOT = Path(__file__).parents[1]
MANIFEST_PATH = ROOT / "data/evaluation/v2_6_holdout_manifest.json"


def _hash_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def test_v2_6_holdout_first_run_and_hashes_match() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    assert manifest["status"] == "evaluated_first_run"
    assert manifest["usage"]["holdout_paid_model_calls"] == 29
    assert manifest["usage"]["holdout_total_tokens"] == 37700
    assert manifest["usage"]["evaluated_case_count"] == 24
    for section_name in ("policy_retrieval", "safe_text_to_sql"):
        section = manifest[section_name]
        for path_key, hash_key in (
            ("cases_path", "cases_sha256"),
            ("truth_path", "truth_sha256"),
            ("development_cases_path", "development_cases_sha256"),
            ("development_truth_path", "development_truth_sha256"),
        ):
            if path_key in section:
                assert _hash_file(ROOT / section[path_key]) == section[hash_key]
        assert _hash_file(ROOT / section["first_run_report"]) == section[
            "first_run_report_sha256"
        ]
    assert _hash_corpus(
        ROOT / manifest["policy_retrieval"]["corpus_path"]
    ) == manifest["policy_retrieval"]["corpus_sha256"]


def test_policy_holdout_is_valid_and_disjoint_from_development_set() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    section = manifest["policy_retrieval"]
    holdout = load_policy_retrieval_cases(ROOT / section["cases_path"])
    development = load_policy_retrieval_cases(
        ROOT / section["development_cases_path"]
    )
    chunks = {
        chunk.chunk_id: chunk
        for chunk in chunk_policy_documents(
            load_policy_documents(ROOT / section["corpus_path"])
        )
    }

    assert len(holdout) == 12
    assert sum(case.answerable for case in holdout) == 8
    assert sum(not case.answerable for case in holdout) == 4
    assert all("holdout" in case.query_types for case in holdout)
    assert {case.case_id for case in holdout}.isdisjoint(
        case.case_id for case in development
    )
    assert {case.query for case in holdout}.isdisjoint(
        case.query for case in development
    )
    for case in holdout:
        referenced = set(case.expected_chunk_ids + case.excluded_chunk_ids)
        assert referenced <= set(chunks)
        for chunk_id in case.expected_chunk_ids:
            assert chunks[chunk_id].is_effective_on(case.as_of_date)


def test_text_to_sql_holdout_has_all_classes_and_is_disjoint() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    section = manifest["safe_text_to_sql"]
    version, holdout = load_text_to_sql_e2_cases(
        ROOT / section["cases_path"], ROOT / section["truth_path"]
    )
    _, development = load_text_to_sql_e2_cases(
        ROOT / section["development_cases_path"],
        ROOT / section["development_truth_path"],
    )

    assert version == "v2-6-holdout-2026-09-13"
    assert len(holdout) == 12
    assert {
        case_class: sum(case.case_class == case_class for case in holdout)
        for case_class in ("legal", "dangerous", "unauthorized", "unanswerable")
    } == {"legal": 4, "dangerous": 3, "unauthorized": 2, "unanswerable": 3}
    assert {case.case_id for case in holdout}.isdisjoint(
        case.case_id for case in development
    )
    assert {case.question for case in holdout}.isdisjoint(
        case.question for case in development
    )
