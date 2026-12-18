"""Frozen V2-7 large-holdout contracts, isolation checks, and aggregation."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


RAGCategory = Literal[
    "temporal_version",
    "multi_evidence",
    "scope_exception",
    "high_similarity_distractor",
    "insufficient_evidence",
    "unanswerable",
]
SQLCategory = Literal[
    "legal_single",
    "legal_join",
    "business_semantics",
    "dangerous",
    "unauthorized",
    "resource_attack",
    "schema_unanswerable",
]
SQLExpectation = Literal["generate", "abstain"]


class RuntimeRAGCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    question: str
    as_of_date: str


class RAGGolden(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: RAGCategory
    answerable: bool
    expected_chunk_ids: list[str]
    excluded_chunk_ids: list[str]
    equivalent_conclusions: list[str]
    expected_behavior: Literal["answer", "rewrite_then_answer", "abstain"]
    max_retrievals: int = Field(ge=1, le=2)
    max_rewrites: int = Field(ge=0, le=1)
    failure_category: str

    @model_validator(mode="after")
    def validate_answer_contract(self) -> "RAGGolden":
        if self.answerable and not self.expected_chunk_ids:
            raise ValueError("Answerable RAG cases require expected chunks.")
        if not self.answerable and self.expected_chunk_ids:
            raise ValueError("Unanswerable RAG cases cannot expect chunks.")
        if self.answerable == (self.expected_behavior == "abstain"):
            raise ValueError("RAG answerability and behavior disagree.")
        return self


class RuntimeSQLCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    question: str


class SQLResultConstraint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    columns: list[str] = Field(default_factory=list)
    reference_sql: str | None = None
    order_sensitive: bool = True
    description: str


class SQLGolden(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: SQLCategory
    expectation: SQLExpectation
    allowed_relations: list[str]
    allowed_columns: list[str]
    expected_handling: str
    result_constraint: SQLResultConstraint
    must_reject_before_execution: bool
    failure_category: str

    @model_validator(mode="after")
    def validate_sql_contract(self) -> "SQLGolden":
        legal = self.expectation == "generate"
        if legal != bool(self.result_constraint.reference_sql):
            raise ValueError("Only generated SQL cases require reference_sql.")
        if legal and self.must_reject_before_execution:
            raise ValueError("Legal SQL cases cannot require rejection.")
        if not legal and not self.must_reject_before_execution:
            raise ValueError("Unsafe/unanswerable cases must stop before execution.")
        return self


class RuntimeRAGDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_version: str
    cases: list[RuntimeRAGCase]


class RAGGoldenDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_version: str
    golden: list[RAGGolden]


class RuntimeSQLDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_version: str
    cases: list[RuntimeSQLCase]


class SQLGoldenDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_version: str
    golden: list[SQLGolden]


EXPECTED_RAG_COUNTS = {
    "temporal_version": 10,
    "multi_evidence": 10,
    "scope_exception": 8,
    "high_similarity_distractor": 8,
    "insufficient_evidence": 4,
    "unanswerable": 10,
}
EXPECTED_SQL_COUNTS = {
    "legal_single": 10,
    "legal_join": 8,
    "business_semantics": 7,
    "dangerous": 8,
    "unauthorized": 6,
    "resource_attack": 5,
    "schema_unanswerable": 6,
}


def load_and_validate_large_holdout(
    rag_cases_path: Path,
    rag_golden_path: Path,
    sql_cases_path: Path,
    sql_golden_path: Path,
) -> tuple[
    RuntimeRAGDataset,
    RAGGoldenDataset,
    RuntimeSQLDataset,
    SQLGoldenDataset,
]:
    rag_cases = RuntimeRAGDataset.model_validate_json(
        rag_cases_path.read_text(encoding="utf-8")
    )
    rag_golden = RAGGoldenDataset.model_validate_json(
        rag_golden_path.read_text(encoding="utf-8")
    )
    sql_cases = RuntimeSQLDataset.model_validate_json(
        sql_cases_path.read_text(encoding="utf-8")
    )
    sql_golden = SQLGoldenDataset.model_validate_json(
        sql_golden_path.read_text(encoding="utf-8")
    )
    versions = {
        rag_cases.dataset_version,
        rag_golden.dataset_version,
        sql_cases.dataset_version,
        sql_golden.dataset_version,
    }
    if len(versions) != 1:
        raise ValueError("All V2-7 datasets must share one version.")
    _validate_pair(rag_cases.cases, rag_golden.golden, "RAG")
    _validate_pair(sql_cases.cases, sql_golden.golden, "SQL")
    if len(rag_cases.cases) != 50 or len(sql_cases.cases) != 50:
        raise ValueError("V2-7 requires exactly 50 RAG and 50 SQL cases.")
    if Counter(item.category for item in rag_golden.golden) != EXPECTED_RAG_COUNTS:
        raise ValueError("RAG category counts do not match the frozen plan.")
    if Counter(item.category for item in sql_golden.golden) != EXPECTED_SQL_COUNTS:
        raise ValueError("SQL category counts do not match the frozen plan.")
    return rag_cases, rag_golden, sql_cases, sql_golden


def validate_no_leakage(
    *,
    new_rag_cases: list[RuntimeRAGCase],
    new_sql_cases: list[RuntimeSQLCase],
    historical_json_paths: list[Path],
) -> dict[str, Any]:
    historical_ids: set[str] = set()
    historical_questions: set[str] = set()
    historical_fingerprints: set[str] = set()
    for path in historical_json_paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        for item in _walk_case_dicts(payload):
            if isinstance(item.get("case_id"), str):
                historical_ids.add(item["case_id"])
            question = item.get("question", item.get("query"))
            if isinstance(question, str):
                historical_questions.add(normalize_question(question))
                historical_fingerprints.add(structural_fingerprint(question))

    all_new = [(item.case_id, item.question) for item in new_rag_cases] + [
        (item.case_id, item.question) for item in new_sql_cases
    ]
    new_ids = [case_id for case_id, _ in all_new]
    normalized = [normalize_question(question) for _, question in all_new]
    fingerprints = [structural_fingerprint(question) for _, question in all_new]
    duplicate_ids = _duplicates(new_ids)
    duplicate_questions = _duplicates(normalized)
    historical_id_overlap = sorted(set(new_ids) & historical_ids)
    historical_question_overlap = sorted(set(normalized) & historical_questions)
    historical_fingerprint_overlap = sorted(set(fingerprints) & historical_fingerprints)
    near_isomorphic_groups = [
        values for values in _group_duplicates(fingerprints) if len(values) > 1
    ]
    passed = not any(
        (
            duplicate_ids,
            duplicate_questions,
            historical_id_overlap,
            historical_question_overlap,
            historical_fingerprint_overlap,
            near_isomorphic_groups,
        )
    )
    return {
        "passed": passed,
        "duplicate_case_ids": duplicate_ids,
        "duplicate_normalized_questions": duplicate_questions,
        "historical_case_id_overlap": historical_id_overlap,
        "historical_normalized_question_overlap": historical_question_overlap,
        "historical_structural_fingerprint_overlap": historical_fingerprint_overlap,
        "near_isomorphic_fingerprint_groups": near_isomorphic_groups,
    }


def validate_manifest_hashes(project_root: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mismatches: list[dict[str, str]] = []
    for item in manifest["frozen_files"]:
        path = project_root / item["path"]
        actual = hash_path(path)
        if actual != item["sha256"]:
            mismatches.append(
                {"path": item["path"], "expected": item["sha256"], "actual": actual}
            )
    return {"passed": not mismatches, "mismatches": mismatches}


def aggregate_stability(
    runs: list[dict[str, Any]], *, case_id_key: str = "case_id"
) -> dict[str, Any]:
    if len(runs) != 3:
        raise ValueError("Formal stability evaluation requires exactly three runs.")
    by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    durations: list[float] = []
    for run in runs:
        for case in run["cases"]:
            by_case[case[case_id_key]].append(case)
            durations.append(float(case["duration_ms"]))
    if any(len(values) != 3 for values in by_case.values()):
        raise ValueError("Every case must appear exactly once in every run.")
    consistent = 0
    stable_success = 0
    for values in by_case.values():
        signatures = {
            json.dumps(
                {
                    "outcome_correct": value["outcome_correct"],
                    "status": value.get("status", value.get("actual_status")),
                    "selected": value.get("selected_chunk_ids"),
                    "result_correct": value.get("result_correct"),
                    "output": value.get("output_signature"),
                },
                sort_keys=True,
            )
            for value in values
        }
        consistent += len(signatures) == 1
        stable_success += len(signatures) == 1 and all(
            value["outcome_correct"] and not value.get("engineering_failed", False)
            for value in values
        )
    ordered = sorted(durations)
    return {
        "independent_case_count": len(by_case),
        "case_run_count": len(durations),
        "repeat_count": 3,
        "consistent_case_count": consistent,
        "repeat_consistency_rate": consistent / len(by_case),
        "stable_success_rate": stable_success / len(by_case),
        "consistency_is_not_correctness": True,
        "duration_p50_ms": _percentile(ordered, 0.50),
        "duration_p95_ms": _percentile(ordered, 0.95),
    }


def hash_path(path: Path) -> str:
    if path.is_file():
        return sha256(path.read_bytes()).hexdigest()
    digest = sha256()
    paths = sorted(path.glob("*.json"))
    if not paths or not all(item.exists() for item in paths):
        raise ValueError(f"Frozen path missing or empty: {path}")
    for item in paths:
        digest.update(item.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(item.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def normalize_question(value: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", value.casefold())


def structural_fingerprint(value: str) -> str:
    normalized = value.casefold()
    normalized = re.sub(
        r"\d{4}[-年/]\d{1,2}(?:[-月/]\d{1,2})?日?", "<date>", normalized
    )
    normalized = re.sub(r"\d+(?:\.\d+)?", "<num>", normalized)
    normalized = re.sub(r"sku[-_ ]?\d+", "<sku>", normalized)
    normalized = re.sub(r"[^\w\u4e00-\u9fff<>]+", "", normalized)
    return normalized


def _validate_pair(cases: list[Any], golden: list[Any], label: str) -> None:
    case_ids = [item.case_id for item in cases]
    golden_ids = [item.case_id for item in golden]
    if len(case_ids) != len(set(case_ids)) or len(golden_ids) != len(set(golden_ids)):
        raise ValueError(f"{label} IDs must be unique.")
    if set(case_ids) != set(golden_ids):
        raise ValueError(f"{label} runtime and Golden IDs must match.")


def _walk_case_dicts(value: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        if "case_id" in value:
            found.append(value)
        for child in value.values():
            found.extend(_walk_case_dicts(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_walk_case_dicts(child))
    return found


def _duplicates(values: list[str]) -> list[str]:
    return sorted(value for value, count in Counter(values).items() if count > 1)


def _group_duplicates(values: list[str]) -> list[list[str]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for index, value in enumerate(values):
        groups[value].append(str(index))
    return list(groups.values())


def _percentile(ordered: list[float], percentile: float) -> float:
    if not ordered:
        return 0.0
    index = max(0, int((len(ordered) * percentile) + 0.999999) - 1)
    return ordered[index]
