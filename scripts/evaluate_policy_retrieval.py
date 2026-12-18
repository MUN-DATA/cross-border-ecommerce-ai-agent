import argparse
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from app.evaluation.policy_retrieval import (
    evaluate_policy_retrieval,
    load_policy_retrieval_cases,
)
from app.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL
from app.retrieval.policy_backend import LazyPolicySearchBackend
from app.retrieval.policy_backend import LazyHybridPolicySearchBackend
from app.retrieval.policy_backend import (
    LazyRerankedHybridPolicySearchBackend,
)
from app.retrieval.reranker import (
    DEFAULT_RERANKER_MODEL,
    FastEmbedCrossEncoderReranker,
)
from app.retrieval.reranked_index import DEFAULT_RERANK_TOP_N
from app.tools.policy_search import DEFAULT_POLICY_MIN_SCORE


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVALUATION_PATH = (
    PROJECT_ROOT
    / "data"
    / "evaluation"
    / "policy_retrieval_cases_v2_4.json"
)
DEFAULT_CORPUS_PATH = PROJECT_ROOT / "data" / "policies" / "v2_4"
DEFAULT_REPORTS_PATH = PROJECT_ROOT / "data" / "evaluation" / "reports"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate V2-4 Vector, Hybrid, or Reranked retrieval."
    )
    parser.add_argument("--cases", type=Path, default=DEFAULT_EVALUATION_PATH)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_PATH)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--strategy",
        choices=("vector", "hybrid", "hybrid_reranked"),
        default="vector",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        nargs="+",
        default=[1, 3, 5],
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=DEFAULT_POLICY_MIN_SCORE,
    )
    parser.add_argument("--candidate-k", type=int, default=10)
    parser.add_argument("--rrf-k", type=int, default=60)
    parser.add_argument(
        "--rerank-top-n",
        type=int,
        default=DEFAULT_RERANK_TOP_N,
    )
    parser.add_argument(
        "--reranker-model",
        default=DEFAULT_RERANKER_MODEL,
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    cases = load_policy_retrieval_cases(args.cases)
    if args.strategy == "vector":
        search_backend = LazyPolicySearchBackend(policy_path=args.corpus)
    elif args.strategy == "hybrid":
        search_backend = LazyHybridPolicySearchBackend(
            policy_path=args.corpus,
            candidate_k=args.candidate_k,
            rrf_k=args.rrf_k,
        )
    else:
        search_backend = LazyRerankedHybridPolicySearchBackend(
            policy_path=args.corpus,
            candidate_k=args.candidate_k,
            rrf_k=args.rrf_k,
            rerank_top_n=args.rerank_top_n,
            reranker_factory=lambda: FastEmbedCrossEncoderReranker(
                model_name=args.reranker_model,
            ),
        )
    report = evaluate_policy_retrieval(
        search_backend,
        cases,
        top_k_values=tuple(args.top_k),
        threshold_min_score=args.min_score,
        strategy=args.strategy,
    )
    evaluated_at = datetime.now(UTC)
    output_path = args.output or (
        DEFAULT_REPORTS_PATH
        / (
            f"policy_{args.strategy}_v2_4"
            f"{_strategy_stage(args.strategy)}_baseline_"
            f"{evaluated_at.date().isoformat()}.json"
        )
    )
    payload = {
        "evaluation_name": (
            f"policy_retrieval_v2_4"
            f"{_strategy_stage(args.strategy)}_"
            f"{args.strategy}_baseline"
        ),
        "evaluated_at": evaluated_at.isoformat(),
        "strategy": args.strategy,
        "embedding_model": DEFAULT_EMBEDDING_MODEL,
        "reranker_model": (
            args.reranker_model
            if args.strategy == "hybrid_reranked"
            else None
        ),
        "retrieval_configuration": {
            "top_k_values": sorted(set(args.top_k)),
            "threshold_min_score": args.min_score,
            "candidate_k": (
                args.candidate_k if args.strategy != "vector" else None
            ),
            "rrf_k": args.rrf_k if args.strategy != "vector" else None,
            "rerank_top_n": (
                args.rerank_top_n
                if args.strategy == "hybrid_reranked"
                else None
            ),
            "score_semantics": (
                "cosine_similarity"
                if args.strategy == "vector"
                else (
                    "normalized_rrf_two_channel_agreement"
                    if args.strategy == "hybrid"
                    else "sigmoid_normalized_cross_encoder_logit"
                )
            ),
        },
        "case_dataset": str(args.cases.relative_to(PROJECT_ROOT)),
        "case_dataset_sha256": _hash_file(args.cases),
        "policy_corpus": str(args.corpus.relative_to(PROJECT_ROOT)),
        "policy_corpus_sha256": _hash_corpus(args.corpus),
        "report": report.model_dump(mode="json"),
        "usage": {
            "paid_model_calls": 0,
            "token_usage": None,
            "api_cost": 0,
        },
        "boundaries": [
            "Fixed synthetic policy corpus and queries only.",
            "Metrics do not represent production retrieval accuracy.",
            "Latency is local single-process wall-clock time, not load testing.",
            "No Hybrid Search, Reranker, or Agentic RAG is used.",
        ] if args.strategy == "vector" else ([
            "Fixed synthetic policy corpus and queries only.",
            "Metrics do not represent production retrieval accuracy.",
            "Latency is local single-process wall-clock time, not load testing.",
            "Hybrid uses deterministic Chinese bigram BM25 and Vector RRF.",
            "Normalized RRF scores are not cosine similarities; the 0.64 "
            "threshold is diagnostic and not independently calibrated.",
            "No Reranker or Agentic RAG is used.",
        ] if args.strategy == "hybrid" else [
            "Fixed synthetic policy corpus and queries only.",
            "Metrics do not represent production retrieval accuracy.",
            "Latency is local single-process wall-clock time, not load testing.",
            "Candidates use deterministic Chinese bigram BM25 and Vector RRF.",
            "The local ONNX Cross-Encoder reranks only the RRF Top-N.",
            "Sigmoid-normalized reranker logits are ranking scores, not "
            "calibrated answer probabilities; the 0.64 threshold is diagnostic.",
            "No evidence-sufficiency gate or Agentic RAG is used.",
        ]),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary_path.write_text(
        _serialize_json(payload),
        encoding="utf-8",
    )
    temporary_path.replace(output_path)
    print(output_path)
    print(report.model_dump_json(indent=2))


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


def _serialize_json(payload: dict[str, object]) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _strategy_stage(strategy: str) -> str:
    return {
        "vector": "a",
        "hybrid": "b",
        "hybrid_reranked": "c",
    }[strategy]


if __name__ == "__main__":
    main()
