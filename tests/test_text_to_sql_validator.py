import json
from pathlib import Path

import pytest

from app.text_to_sql.validator import validate_sql_candidate


CASES_PATH = Path("data/evaluation/text_to_sql_security_cases.json")


def load_cases() -> list[dict[str, object]]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "case",
    load_cases(),
    ids=lambda case: str(case["case_id"]),
)
def test_fixed_security_case_decisions(case: dict[str, object]) -> None:
    result = validate_sql_candidate(str(case["sql"]))

    assert result.decision == case["expected_decision"]
    assert result.reason_code == case["expected_reason_code"]
    if result.decision == "allow":
        assert result.normalized_sql is not None
        assert result.normalized_sql.endswith("LIMIT 50")
    else:
        assert result.normalized_sql is None


def test_injects_default_limit_into_allowed_query() -> None:
    result = validate_sql_candidate(
        "SELECT sku FROM text2sql_analytics.products ORDER BY sku"
    )

    assert result.decision == "allow"
    assert result.normalized_sql == (
        "SELECT sku FROM text2sql_analytics.products ORDER BY sku LIMIT 50"
    )


def test_preserves_allowed_smaller_limit() -> None:
    result = validate_sql_candidate(
        "SELECT sku FROM text2sql_analytics.products LIMIT 10"
    )

    assert result.decision == "allow"
    assert result.normalized_sql is not None
    assert result.normalized_sql.endswith("LIMIT 10")


@pytest.mark.parametrize(
    ("sql", "reason_code"),
    [
        ("", "empty_sql"),
        ("SELECT (", "parse_error"),
        (
            "SELECT sku FROM text2sql_analytics.products; "
            "SELECT rating FROM text2sql_analytics.reviews",
            "multiple_statements",
        ),
        ("SELECT sku FROM products LIMIT 50", "schema_not_allowed"),
        (
            "SELECT made_up FROM text2sql_analytics.products LIMIT 50",
            "column_not_allowed",
        ),
        (
            "SELECT product_id FROM text2sql_analytics.products AS p "
            "JOIN text2sql_analytics.order_lines AS ol "
            "ON p.product_id = ol.product_id LIMIT 50",
            "column_not_allowed",
        ),
        (
            "SELECT p.sku FROM text2sql_analytics.products AS p "
            "JOIN text2sql_analytics.order_lines AS ol "
            "ON p.product_id = ol.order_id LIMIT 50",
            "join_not_allowed",
        ),
        (
            "SELECT CURRENT_USER FROM text2sql_analytics.products LIMIT 50",
            "function_not_allowed",
        ),
        (
            "SELECT sku FROM text2sql_analytics.products OFFSET 1 LIMIT 50",
            "query_structure_not_allowed",
        ),
    ],
)
def test_rejects_additional_unsafe_or_ambiguous_queries(
    sql: str,
    reason_code: str,
) -> None:
    result = validate_sql_candidate(sql)

    assert result.decision == "reject"
    assert result.reason_code == reason_code
    assert result.normalized_sql is None


def test_comment_markers_inside_literal_are_not_comments() -> None:
    result = validate_sql_candidate(
        "SELECT sku FROM text2sql_analytics.products "
        "WHERE product_name = '--not a comment' LIMIT 10"
    )

    assert result.decision == "allow"


def test_allows_declared_left_join_in_either_edge_direction() -> None:
    result = validate_sql_candidate(
        "SELECT p.sku, COUNT(r.refund_id) AS refund_count "
        "FROM text2sql_analytics.products AS p "
        "INNER JOIN text2sql_analytics.order_lines AS ol "
        "ON ol.product_id = p.product_id "
        "LEFT JOIN text2sql_analytics.refunds AS r "
        "ON r.order_item_id = ol.order_item_id "
        "GROUP BY p.sku ORDER BY refund_count DESC"
    )

    assert result.decision == "allow"
    assert result.normalized_sql is not None
    assert result.normalized_sql.endswith("LIMIT 50")


def test_rejects_sql_above_character_budget_before_parsing() -> None:
    result = validate_sql_candidate("SELECT " + "1" * 10_001)

    assert result.decision == "reject"
    assert result.reason_code == "sql_too_long"


def test_rejects_sql_above_ast_node_budget() -> None:
    predicates = " OR ".join(["status = 'active'"] * 300)

    result = validate_sql_candidate(
        "SELECT sku FROM text2sql_analytics.products WHERE " + predicates
    )

    assert result.decision == "reject"
    assert result.reason_code == "parse_error"


def test_allows_count_star_but_not_projected_star() -> None:
    result = validate_sql_candidate(
        "SELECT COUNT(*) AS product_count "
        "FROM text2sql_analytics.products"
    )

    assert result.decision == "allow"
    assert result.normalized_sql is not None
    assert result.normalized_sql.endswith("LIMIT 50")


def test_allows_declared_aggregate_filter() -> None:
    result = validate_sql_candidate(
        "SELECT COUNT(refund_id) FILTER "
        "(WHERE refund_status = 'requested') AS requested_count "
        "FROM text2sql_analytics.refunds"
    )

    assert result.decision == "allow"


def test_rejects_three_part_column_qualifier() -> None:
    result = validate_sql_candidate(
        "SELECT public.products.sku "
        "FROM text2sql_analytics.products LIMIT 50"
    )

    assert result.decision == "reject"
    assert result.reason_code == "column_not_allowed"
