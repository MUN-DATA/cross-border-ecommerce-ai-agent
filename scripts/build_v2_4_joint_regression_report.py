import argparse
import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.evaluation.v2_4_joint_regression import (
    RETRIEVAL_STRATEGIES,
    build_v2_4_joint_regression_report,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build the V2-4E joint regression report."
    )
    for strategy in RETRIEVAL_STRATEGIES:
        option = strategy.replace("_", "-")
        parser.add_argument(
            f"--{option}-baseline",
            type=Path,
            required=True,
        )
        parser.add_argument(
            f"--{option}-regression",
            type=Path,
            required=True,
        )
    parser.add_argument("--agentic-policy", type=Path, required=True)
    parser.add_argument("--agent-task-baseline", type=Path, required=True)
    parser.add_argument("--agent-task-regression", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    retrieval_baselines = {
        strategy: _read_json(
            getattr(args, f"{strategy}_baseline")
        )
        for strategy in RETRIEVAL_STRATEGIES
    }
    retrieval_regressions = {
        strategy: _read_json(
            getattr(args, f"{strategy}_regression")
        )
        for strategy in RETRIEVAL_STRATEGIES
    }
    paths = {
        "vector_baseline": args.vector_baseline,
        "vector_regression": args.vector_regression,
        "hybrid_baseline": args.hybrid_baseline,
        "hybrid_regression": args.hybrid_regression,
        "hybrid_reranked_baseline": args.hybrid_reranked_baseline,
        "hybrid_reranked_regression": args.hybrid_reranked_regression,
        "agentic_policy": args.agentic_policy,
        "agent_task_baseline": args.agent_task_baseline,
        "agent_task_regression": args.agent_task_regression,
    }
    report = build_v2_4_joint_regression_report(
        retrieval_baselines=retrieval_baselines,
        retrieval_regressions=retrieval_regressions,
        agentic_policy_report=_read_json(args.agentic_policy),
        agent_task_baseline=_read_json(args.agent_task_baseline),
        agent_task_regression=_read_json(args.agent_task_regression),
    )
    payload = {
        "evaluation_name": "v2-4e-joint-regression",
        "evaluated_at": datetime.now(UTC).isoformat(),
        "sources": {
            name: {
                "path": _display_path(path),
                "sha256": sha256(path.read_bytes()).hexdigest(),
            }
            for name, path in paths.items()
        },
        "report": report,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(args.output)
    print(args.output)
    print(json.dumps(report["gates"], ensure_ascii=False, indent=2))
    if not report["overall_passed"]:
        raise SystemExit(1)


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _display_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(resolved)


if __name__ == "__main__":
    main()
