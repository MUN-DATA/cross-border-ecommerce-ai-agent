"""Build the final V2-5E2 versioned joint-regression report."""

import argparse
import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.evaluation.v2_5_joint_regression import (
    build_v2_5_e2_joint_report,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build V2-5E2 safety, quality, and joint-regression gates."
    )
    parser.add_argument("--e1-report", type=Path, required=True)
    parser.add_argument("--e2-report", type=Path, required=True)
    parser.add_argument("--v2-4-joint-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    sources = {
        "text_to_sql_e1": args.e1_report,
        "text_to_sql_e2": args.e2_report,
        "v2_3_v2_4_joint_regression": args.v2_4_joint_report,
    }
    report = build_v2_5_e2_joint_report(
        e1_report=_read_json(args.e1_report),
        e2_report=_read_json(args.e2_report),
        v2_4_joint_report=_read_json(args.v2_4_joint_report),
    )
    payload = {
        "evaluation_name": "safe-text-to-sql-v2-5e2-joint-regression",
        "evaluated_at": datetime.now(UTC).isoformat(),
        "sources": {
            name: {
                "path": _display_path(path),
                "sha256": sha256(path.read_bytes()).hexdigest(),
            }
            for name, path in sources.items()
        },
        "report": report,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(args.output)
    print(args.output)
    print(json.dumps(report["gates"], ensure_ascii=False, indent=2))
    if not report["overall_passed"]:
        raise SystemExit(1)


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path.resolve())


if __name__ == "__main__":
    main()
