"""Small evaluation-only durable ledger and frozen execution checks."""

from __future__ import annotations

import json
import os
import platform
from importlib.metadata import distributions
from pathlib import Path
from threading import Lock
from typing import Any

from app.evaluation.v2_7_large_holdout import hash_path


class AuditPersistenceError(RuntimeError):
    pass


class EvaluationJournal:
    """Exclusive, append-only, fsynced JSONL; never records prompts or secrets."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8"):
            pass
        os.chmod(path, 0o600)
        self.path = path
        self._lock = Lock()
        self._failed = False

    def append(self, event: dict[str, Any]) -> None:
        with self._lock:
            if self._failed:
                raise AuditPersistenceError("Evaluation ledger unavailable.")
            try:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(event, ensure_ascii=False) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
            except OSError as exc:
                self._failed = True
                raise AuditPersistenceError(
                    "Cannot persist evaluation ledger."
                ) from exc


def execution_paths(root: Path) -> list[str]:
    """Freeze local imports, scoring, migrations, history, and environment inputs."""
    paths = [
        *root.glob("app/**/*.py"),
        *root.glob("sql/*.sql"),
        *root.glob("data/evaluation/*.json"),
    ]
    paths = [
        p
        for p in paths
        if p.name
        not in {"v2_7_large_holdout_manifest.json", "v2_7_evaluation.lock.json"}
    ]
    paths.extend(
        root / name
        for name in (
            "scripts/evaluate_v2_7_large_holdout.py",
            "scripts/review_v2_7_semantics.py",
            "scripts/freeze_v2_7_evaluation.py",
            "requirements.txt",
            "compose.yaml",
            "Dockerfile",
            "docs/V2_7_LARGE_HOLDOUT_REPORT_TEMPLATE.zh-CN.md",
            "data/policies/v2_4",
            "data/evaluation/reports/agentic_policy_vector_v2_6_holdout_first_run_2026-09-13.json",
            "data/evaluation/reports/text_to_sql_v2_6_holdout_first_run_2026-09-13.json",
        )
    )
    return sorted({str(p.relative_to(root)) for p in paths})


def environment_snapshot() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "packages": dict(
            sorted(
                (d.metadata["Name"].lower().replace("_", "-"), d.version)
                for d in distributions()
                if d.metadata["Name"]
            )
        ),
    }


def assert_frozen_execution(root: Path, manifest: dict[str, Any]) -> None:
    lock = json.loads((root / "data/evaluation/v2_7_evaluation.lock.json").read_text())
    if (
        hash_path(root / "data/evaluation/v2_7_large_holdout_manifest.json")
        != lock["manifest_sha256"]
    ):
        raise ValueError("Frozen Manifest metadata/configuration drift.")
    actual_paths = execution_paths(root)
    if actual_paths != sorted(item["path"] for item in manifest["frozen_files"]):
        raise ValueError("Frozen execution inventory changed or incomplete.")
    if environment_snapshot() != manifest["environment"]:
        raise ValueError("Frozen Python/dependency environment differs.")
    for item in manifest["frozen_files"]:
        if hash_path(root / item["path"]) != item["sha256"]:
            raise ValueError(f"Frozen asset drift: {item['path']}")


def validate_execution_arguments(args: Any, manifest: dict[str, Any]) -> None:
    """Model/prices/limits cannot silently replace the formal frozen contract."""
    model = manifest["model_configuration"]
    budget = manifest["budget_preflight"]
    from decimal import Decimal

    expected = {
        "runs": 3,
        "model": model["model"],
        "max_output_tokens": model["max_output_tokens"],
        "max_paid_calls": budget["model_call_upper_bound"],
        "max_total_tokens": budget["hard_total_token_envelope"],
        "reserve_input_tokens_per_call": budget["hard_reserved_input_tokens_per_call"],
        "input_price_per_million": Decimal(str(budget["input_usd_per_million_tokens"])),
        "output_price_per_million": Decimal(
            str(budget["output_usd_per_million_tokens"])
        ),
    }
    for key, value in expected.items():
        actual = getattr(args, key)
        if key == "model" and actual is None:
            continue
        if actual != value:
            raise ValueError(f"CLI {key} differs from frozen Manifest.")
    if (
        args.max_cost_usd is None
        or not args.max_cost_usd.is_finite()
        or not (
            0 < args.max_cost_usd <= Decimal(str(budget["suggested_hard_cost_cap_usd"]))
        )
    ):
        raise ValueError("Require a positive cost cap at or below the frozen ceiling.")


def semantic_review_summary(records: list[dict], reviews: list[dict]) -> dict:
    """Hash-bound post-run semantic review, never sent to generation providers."""
    import hashlib

    by_key = {(r["case_id"], r["repeat"]): r for r in records}
    if len(by_key) != len(records):
        raise ValueError("Duplicate recorded case-run.")
    seen: set[tuple] = set()
    judged = []
    for review in reviews:
        key = (review["case_id"], review["repeat"])
        if key in seen or key not in by_key:
            raise ValueError("Duplicate or unknown semantic review.")
        seen.add(key)
        digest = hashlib.sha256(
            json.dumps(
                by_key[key], ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()
        if review["record_sha256"] != digest:
            raise ValueError("Semantic review is not bound to this case-run output.")
        if not review.get("reviewer") or not review.get("rationale"):
            raise ValueError("Review requires reviewer identity and rationale.")
        if type(review.get("answer_correct")) is not bool:
            raise ValueError("Unfilled semantic review; never default to pass.")
        citation_applicable = by_key[key]["score"].get("status") == "sufficient"
        if citation_applicable and type(review.get("citations_supported")) is not bool:
            raise ValueError(
                "Citation-bearing answer requires semantic citation review."
            )
        if not citation_applicable and review.get("citations_supported") is not None:
            raise ValueError("Citation support is N/A for non-answer outputs.")
        judged.append(review)
    complete = len(judged) == len(records) and bool(records)
    answerable = [
        r for r in judged if by_key[(r["case_id"], r["repeat"])]["score"]["answerable"]
    ]
    cited = [
        r
        for r in judged
        if by_key[(r["case_id"], r["repeat"])]["score"].get("status") == "sufficient"
    ]
    return {
        "status": "reviewed" if complete else "pending_review",
        "planned_case_runs": len(records),
        "reviewed_case_runs": len(judged),
        "answer_accuracy": sum(r["answer_correct"] for r in judged) / len(records)
        if complete
        else None,
        "citation_support_rate": sum(r["citations_supported"] for r in cited)
        / len(cited)
        if complete and cited
        else None,
        "citation_review_applicable_runs": len(cited),
        "answerable_answer_accuracy": sum(r["answer_correct"] for r in answerable)
        / len(answerable)
        if complete and answerable
        else None,
        "independent_blind_review": False,
    }
