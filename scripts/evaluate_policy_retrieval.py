from pathlib import Path

from app.evaluation.policy_retrieval import (
    evaluate_policy_retrieval,
    load_policy_retrieval_cases,
)
from app.retrieval.policy_backend import LazyPolicySearchBackend


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVALUATION_PATH = (
    PROJECT_ROOT
    / "data"
    / "evaluation"
    / "policy_retrieval_cases.json"
)


def main() -> None:
    cases = load_policy_retrieval_cases(EVALUATION_PATH)
    report = evaluate_policy_retrieval(
        LazyPolicySearchBackend(),
        cases,
        top_k=1,
    )
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
