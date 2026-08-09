import json
from pathlib import Path

from app.evaluation.agent_tasks import (
    load_agent_evaluation_cases,
    run_agent_evaluation,
)
from app.main import agent_runtime


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = (
    PROJECT_ROOT
    / "data"
    / "evaluation"
    / "agent_task_cases.json"
)


def main() -> None:
    """Run the fixed Agent task set with real configured dependencies."""

    cases = load_agent_evaluation_cases(CASES_PATH)
    report = run_agent_evaluation(agent_runtime, cases)
    print(
        json.dumps(
            report.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
