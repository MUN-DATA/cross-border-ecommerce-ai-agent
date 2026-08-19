import json
import os
from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = (
    PROJECT_ROOT
    / "data"
    / "evaluation"
    / "agent_task_cases_v2.json"
)
PAID_EVALUATION_ENV = "RUN_AGENT_TASK_EVALUATION"


def build_parser() -> ArgumentParser:
    """Build the CLI parser without importing runtime dependencies."""

    parser = ArgumentParser(description="Run the Agent task evaluation set.")
    parser.add_argument(
        "--cases",
        type=Path,
        default=CASES_PATH,
        help="Evaluation case JSON path (defaults to the V2 dataset).",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help="Number of times to repeat every case (defaults to 1).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional path for the versioned JSON report.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Write the report without also printing the JSON to stdout.",
    )
    parser.add_argument(
        "--confirm-paid-model",
        action="store_true",
        help="Confirm that this run may call the configured paid model.",
    )
    return parser


def _require_paid_evaluation_confirmation(
    parser: ArgumentParser,
    args: object,
) -> None:
    if os.getenv(PAID_EVALUATION_ENV) != "1":
        parser.error(
            f"{PAID_EVALUATION_ENV}=1 is required for paid evaluation"
        )
    if not getattr(args, "confirm_paid_model"):
        parser.error("--confirm-paid-model is required for paid evaluation")
    if not os.getenv("OPENAI_API_KEY"):
        parser.error(
            "OPENAI_API_KEY must be injected into the evaluation process; "
            "the value is never written to the report."
        )


def main() -> None:
    """Run the fixed Agent task set with real configured dependencies."""

    parser = build_parser()
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least one")
    _require_paid_evaluation_confirmation(parser, args)

    # Delay application and evaluation imports so --help and argument failures
    # do not require model/database dependencies or initialize runtime state.
    from app.agent.openai_provider import AGENT_INSTRUCTIONS
    from app.evaluation.agent_tasks import (
        load_agent_evaluation_cases,
        run_repeated_agent_evaluation,
    )
    from app.main import agent_runtime

    cases = load_agent_evaluation_cases(args.cases)
    report = run_repeated_agent_evaluation(
        agent_runtime,
        cases,
        runs_per_case=args.runs,
    )
    try:
        dataset_path = args.cases.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        dataset_path = args.cases.resolve()
    payload = {
        "evaluation_name": "agent-task-evaluation-v2",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "case_dataset": str(dataset_path),
        "case_dataset_sha256": sha256(args.cases.read_bytes()).hexdigest(),
        "case_dataset_size": len(cases),
        "agent_prompt_sha256": sha256(
            AGENT_INSTRUCTIONS.encode("utf-8")
        ).hexdigest(),
        "runtime_configuration": agent_runtime.evaluation_configuration(),
        "usage": {
            "token_usage_collected": False,
            "cost_usd": None,
        },
        "report": report.model_dump(mode="json"),
        "boundaries": [
            "Metrics apply only to the configured fixed synthetic cases.",
            (
                "Deterministic substring checks do not replace "
                "claim-level semantic evaluation."
            ),
            "Token usage and model cost are not yet collected by Agent Trace.",
        ],
    }
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    if args.output is not None:
        args.output.write_text(serialized + "\n", encoding="utf-8")
    if not args.quiet:
        print(serialized)


if __name__ == "__main__":
    main()
