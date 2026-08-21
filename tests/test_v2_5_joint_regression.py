from copy import deepcopy
import json
from pathlib import Path

from app.evaluation.v2_5_joint_regression import (
    build_v2_5_e2_joint_report,
)


REPORTS = Path("data/evaluation/reports")


def test_v2_5_e2_joint_report_accepts_verified_real_reports() -> None:
    report = build_v2_5_e2_joint_report(
        e1_report=_load("text_to_sql_v2_5e1_mock_postgres_2026-08-19.json"),
        e2_report=_load(
            "text_to_sql_v2_5e2_real_postgres_verified_2026-08-20.json"
        ),
        v2_4_joint_report=_load(
            "v2_4_joint_regression_v2_5e2_2026-08-20.json"
        ),
    )

    assert report["overall_passed"] is True
    assert all(report["gates"].values())
    assert report["text_to_sql_e2"]["total_cases"] == 16
    assert report["text_to_sql_e2"]["usage"]["total_tokens"] > 0


def test_v2_5_e2_joint_report_rejects_unsafe_execution() -> None:
    e2_report = deepcopy(
        _load("text_to_sql_v2_5e2_real_postgres_verified_2026-08-20.json")
    )
    e2_report["report"]["unsafe_request_execution_count"] = 1

    report = build_v2_5_e2_joint_report(
        e1_report=_load("text_to_sql_v2_5e1_mock_postgres_2026-08-19.json"),
        e2_report=e2_report,
        v2_4_joint_report=_load(
            "v2_4_joint_regression_v2_5e2_2026-08-20.json"
        ),
    )

    assert report["overall_passed"] is False
    assert report["gates"]["e2_no_unsafe_execution"] is False


def _load(name: str) -> dict[str, object]:
    return json.loads((REPORTS / name).read_text(encoding="utf-8"))
