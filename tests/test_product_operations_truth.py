import json
from decimal import Decimal
from pathlib import Path


TRUTH_PATH = (
    Path(__file__).parents[1]
    / "data"
    / "evaluation"
    / "product_operations_truth_cases.json"
)
PERCENT_QUANTUM = Decimal("0.01")


def load_truth_dataset() -> dict:
    return json.loads(TRUTH_PATH.read_text(encoding="utf-8"))


def test_product_operations_truth_cases_have_unique_ids() -> None:
    dataset = load_truth_dataset()
    case_ids = [case["case_id"] for case in dataset["cases"]]

    assert dataset["dataset_version"] == "2026-08-16"
    assert len(case_ids) == len(set(case_ids))


def test_success_truth_cases_are_arithmetically_consistent() -> None:
    dataset = load_truth_dataset()
    success_cases = [
        case for case in dataset["cases"]
        if case["expected_status"] == "success"
    ]

    assert {
        case["expected"]["trend"]["direction"]
        for case in success_cases
    } == {"increased", "decreased", "unchanged"}

    for case in success_cases:
        expected = case["expected"]
        rates: dict[str, Decimal] = {}
        for period_name in ("previous_period", "current_period"):
            period = expected[period_name]
            calculated_rate = (
                Decimal(period["refund_request_line_count"])
                * Decimal("100")
                / Decimal(period["eligible_order_line_count"])
            ).quantize(PERCENT_QUANTUM)
            rates[period_name] = calculated_rate
            assert calculated_rate == Decimal(
                period["refund_request_line_rate_percent"]
            )

        calculated_change = (
            rates["current_period"] - rates["previous_period"]
        ).quantize(PERCENT_QUANTUM)
        trend = expected["trend"]
        assert calculated_change == Decimal(
            trend["rate_change_percentage_points"]
        )
        assert trend["direction"] == (
            "increased"
            if calculated_change > 0
            else "decreased"
            if calculated_change < 0
            else "unchanged"
        )


def test_truth_evidence_quality_matches_current_cause_evidence() -> None:
    dataset = load_truth_dataset()

    for case in dataset["cases"]:
        if case["expected_status"] != "success":
            continue
        expected = case["expected"]
        has_cause_evidence = bool(
            expected["refund_reason_breakdown"]
            or expected["negative_review_ids"]
        )
        expected_quality = expected.get("evidence_quality", "sufficient")

        assert expected_quality == (
            "sufficient" if has_cause_evidence else "partial"
        )
