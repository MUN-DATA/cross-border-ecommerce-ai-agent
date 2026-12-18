"""Build or score evaluator-only semantic reviews without any model calls."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from app.evaluation.v2_7_audit import semantic_review_summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    events = [json.loads(line) for line in args.ledger.read_text().splitlines()]
    records = [
        e
        for e in events
        if e.get("task") == "rag"
        and e.get("kind") == "case"
        and e.get("status") == "completed"
    ]
    packets = {
        (e["case_id"], e["repeat"]): e["golden"]
        for e in events
        if e.get("kind") == "review_packet" and e.get("task") == "rag"
    }
    if (
        len(records) != 150
        or len({r["case_id"] for r in records}) != 50
        or any(
            {r["repeat"] for r in records if r["case_id"] == case_id} != {1, 2, 3}
            for case_id in {r["case_id"] for r in records}
        )
    ):
        raise ValueError("Formal semantic review requires all 150 RAG case-runs.")
    if args.reviews:
        reviews = json.loads(args.reviews.read_text())["reviews"]
        payload = semantic_review_summary(records, reviews)
    else:
        payload = {"status": "pending_review", "reviews": []}
        for record in records:
            payload["reviews"].append(
                {
                    "case_id": record["case_id"],
                    "repeat": record["repeat"],
                    "record_sha256": sha256(
                        json.dumps(
                            record,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                    ).hexdigest(),
                    "output": record,
                    "golden": packets[(record["case_id"], record["repeat"])],
                    "answer_correct": None,
                    "citations_supported": None,
                    "reviewer": "",
                    "rationale": "",
                }
            )
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    print(args.output)


if __name__ == "__main__":
    main()
