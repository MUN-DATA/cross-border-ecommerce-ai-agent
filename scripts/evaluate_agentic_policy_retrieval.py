import argparse
import json
import os
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.evaluation.agentic_policy_retrieval import (
    evaluate_agentic_policy_retrieval,
)
from app.evaluation.policy_retrieval import (
    PolicyRetrievalCase,
    load_policy_retrieval_cases,
)
from app.generation.openai_provider import OpenAIResponsesProvider
from app.rag.agentic_policy_retrieval import (
    BoundedAgenticPolicyRetriever,
    GenerationPolicyEvidenceAssessmentProvider,
)
from app.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL
from app.retrieval.policy_backend import (
    LazyHybridPolicySearchBackend,
    LazyPolicySearchBackend,
    LazyRerankedHybridPolicySearchBackend,
)
from app.retrieval.reranker import (
    DEFAULT_RERANKER_MODEL,
    FastEmbedCrossEncoderReranker,
)
from app.retrieval.reranked_index import DEFAULT_RERANK_TOP_N
from app.tools.policy_search import PolicySearchTool
from app.tools.registry import ToolRegistry


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES_PATH = (
    PROJECT_ROOT
    / "data"
    / "evaluation"
    / "policy_retrieval_cases_v2_4.json"
)
DEFAULT_CORPUS_PATH = PROJECT_ROOT / "data" / "policies" / "v2_4"
DEFAULT_REPORTS_PATH = PROJECT_ROOT / "data" / "evaluation" / "reports"
PAID_EVALUATION_ENV = "RUN_AGENTIC_POLICY_EVALUATION"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate bounded policy retrieval with a paid evidence "
            "assessment model."
        )
    )
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_PATH)
    parser.add_argument(
        "--case-id",
        action="append",
        dest="case_ids",
        help=(
            "Evaluate only this fixed case ID; repeat the option for a "
            "small smoke set."
        ),
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--strategy",
        choices=("vector", "hybrid", "hybrid_reranked"),
        default="vector",
    )
    parser.add_argument("--model")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--min-score", type=float, default=-1.0)
    parser.add_argument("--candidate-k", type=int, default=10)
    parser.add_argument("--rrf-k", type=int, default=60)
    parser.add_argument(
        "--rerank-top-n",
        type=int,
        default=DEFAULT_RERANK_TOP_N,
    )
    parser.add_argument("--reranker-model", default=DEFAULT_RERANKER_MODEL)
    parser.add_argument("--max-retrievals", type=int, default=2)
    parser.add_argument("--max-rewrites", type=int, default=1)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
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

    payload = _run_evaluation(args)
    output_path = args.output or _default_output_path(
        args.strategy,
        datetime.now(UTC),
    )
    _write_report(output_path, payload)
    if not args.quiet:
        print(output_path)
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def _run_evaluation(
    args: argparse.Namespace,
    *,
    backend: Any | None = None,
    generation_provider: Any | None = None,
    evaluated_at: datetime | None = None,
) -> dict[str, object]:
    all_cases = load_policy_retrieval_cases(args.cases)
    cases = _select_cases(all_cases, args.case_ids)
    case_dataset_sha256 = _hash_file(args.cases)
    policy_corpus_sha256 = _hash_corpus(args.corpus)
    search_backend = backend or _build_backend(args)
    text_provider = generation_provider or OpenAIResponsesProvider(
        model_name=args.model,
        max_output_tokens=1000,
    )
    assessment_provider = GenerationPolicyEvidenceAssessmentProvider(
        text_provider
    )
    registry = ToolRegistry()
    registry.register(
        PolicySearchTool(search_backend, min_score=args.min_score)
    )
    retriever = BoundedAgenticPolicyRetriever(
        registry,
        assessment_provider,
        max_retrievals=args.max_retrievals,
        max_rewrites=args.max_rewrites,
        timeout_seconds=args.timeout_seconds,
    )
    report = evaluate_agentic_policy_retrieval(retriever, cases)
    usage_snapshot = getattr(text_provider, "usage_snapshot", lambda: {})()
    timestamp = evaluated_at or datetime.now(UTC)

    return {
        "evaluation_name": "agentic-policy-retrieval-v2-4d",
        "evaluated_at": timestamp.isoformat(),
        "strategy": args.strategy,
        "case_dataset": _display_path(args.cases),
        "case_dataset_sha256": case_dataset_sha256,
        "case_dataset_size": len(all_cases),
        "evaluated_case_count": len(cases),
        "evaluated_case_ids": [case.case_id for case in cases],
        "policy_corpus": _display_path(args.corpus),
        "policy_corpus_sha256": policy_corpus_sha256,
        "embedding_model": DEFAULT_EMBEDDING_MODEL,
        "reranker_model": (
            args.reranker_model
            if args.strategy == "hybrid_reranked"
            else None
        ),
        "assessment_configuration": (
            assessment_provider.evaluation_configuration()
        ),
        "retrieval_configuration": {
            "top_k": args.top_k,
            "min_score": args.min_score,
            "candidate_k": (
                args.candidate_k if args.strategy != "vector" else None
            ),
            "rrf_k": args.rrf_k if args.strategy != "vector" else None,
            "rerank_top_n": (
                args.rerank_top_n
                if args.strategy == "hybrid_reranked"
                else None
            ),
        },
        "controller_configuration": retriever.evaluation_configuration(),
        "usage": {
            "paid_model_calls": usage_snapshot.get("request_count"),
            "input_tokens": usage_snapshot.get("input_tokens"),
            "output_tokens": usage_snapshot.get("output_tokens"),
            "total_tokens": usage_snapshot.get("total_tokens"),
            "cost_usd": None,
            "cost_note": (
                "Token usage is collected when exposed by the provider; "
                "model pricing is not hard-coded."
            ),
        },
        "report": report.model_dump(mode="json"),
        "boundaries": [
            "Fixed synthetic policy corpus and queries only.",
            "Metrics do not represent production answer accuracy.",
            "Expected and excluded truth is used only after each run.",
            "Latency is local single-process wall-clock time, not load testing.",
            "The total timeout is cooperative and cannot cancel blocked calls.",
            "Cost is not calculated because model pricing is not versioned here.",
        ],
    }


def _build_backend(args: argparse.Namespace) -> Any:
    if args.strategy == "vector":
        return LazyPolicySearchBackend(policy_path=args.corpus)
    if args.strategy == "hybrid":
        return LazyHybridPolicySearchBackend(
            policy_path=args.corpus,
            candidate_k=args.candidate_k,
            rrf_k=args.rrf_k,
        )
    return LazyRerankedHybridPolicySearchBackend(
        policy_path=args.corpus,
        candidate_k=args.candidate_k,
        rrf_k=args.rrf_k,
        rerank_top_n=args.rerank_top_n,
        reranker_factory=lambda: FastEmbedCrossEncoderReranker(
            model_name=args.reranker_model,
        ),
    )


def _select_cases(
    cases: list[PolicyRetrievalCase],
    case_ids: list[str] | None,
) -> list[PolicyRetrievalCase]:
    if not case_ids:
        return cases
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("--case-id values must be unique.")
    cases_by_id = {case.case_id: case for case in cases}
    missing = [case_id for case_id in case_ids if case_id not in cases_by_id]
    if missing:
        raise ValueError(
            "Unknown policy retrieval case IDs: " + ", ".join(missing)
        )
    return [cases_by_id[case_id] for case_id in case_ids]


def _validate_args(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
) -> None:
    if not 1 <= args.top_k <= 10:
        parser.error("--top-k must be between 1 and 10")
    if not -1.0 <= args.min_score <= 1.0:
        parser.error("--min-score must be between -1 and 1")
    if args.candidate_k < args.top_k:
        parser.error("--candidate-k must be at least --top-k")
    if args.rerank_top_n < args.top_k:
        parser.error("--rerank-top-n must be at least --top-k")
    if args.max_retrievals < 1:
        parser.error("--max-retrievals must be at least one")
    if not 0 <= args.max_rewrites < args.max_retrievals:
        parser.error(
            "--max-rewrites must be non-negative and less than "
            "--max-retrievals"
        )
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")


def _require_paid_evaluation_confirmation(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
) -> None:
    if os.getenv(PAID_EVALUATION_ENV) != "1":
        parser.error(
            f"{PAID_EVALUATION_ENV}=1 is required for paid evaluation"
        )
    if not args.confirm_paid_model:
        parser.error("--confirm-paid-model is required for paid evaluation")
    if not os.getenv("OPENAI_API_KEY"):
        parser.error(
            "OPENAI_API_KEY must be injected into the process; its value is "
            "never written to the report"
        )


def _default_output_path(strategy: str, evaluated_at: datetime) -> Path:
    return (
        DEFAULT_REPORTS_PATH
        / f"agentic_policy_{strategy}_v2_4d_{evaluated_at.date()}.json"
    )


def _write_report(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)


def _display_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(resolved)


def _hash_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _hash_corpus(path: Path) -> str:
    digest = sha256()
    corpus_paths = sorted(path.glob("*.json")) if path.is_dir() else [path]
    if not corpus_paths:
        raise ValueError("Policy corpus must contain at least one JSON file.")
    for corpus_path in corpus_paths:
        digest.update(corpus_path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(corpus_path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


if __name__ == "__main__":
    main()
