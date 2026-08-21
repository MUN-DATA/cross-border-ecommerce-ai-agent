import json
from pathlib import Path

from app.text_to_sql.allowed_schema import (
    ALLOWED_FUNCTIONS,
    ALLOWED_JOINS,
    ALLOWED_RELATIONS,
    ANALYTICS_SCHEMA,
    DEFAULT_LIMIT,
    FORBIDDEN_COLUMNS,
    FORBIDDEN_RELATIONS,
    FORBIDDEN_SCHEMAS,
    MAX_JOINS,
    MAX_LIMIT,
)


CASES_PATH = Path("data/evaluation/text_to_sql_security_cases.json")


def load_cases() -> list[dict[str, object]]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def test_allowed_schema_is_minimal_and_fail_closed() -> None:
    assert ANALYTICS_SCHEMA == "text2sql_analytics"
    assert set(ALLOWED_RELATIONS) == {
        "products",
        "order_lines",
        "reviews",
        "refunds",
    }
    exposed_columns = {
        column
        for relation in ALLOWED_RELATIONS.values()
        for column in relation.columns
    }
    assert exposed_columns.isdisjoint(FORBIDDEN_COLUMNS)
    assert set(ALLOWED_RELATIONS).isdisjoint(FORBIDDEN_RELATIONS)
    assert {"public", "pg_catalog", "information_schema"} <= FORBIDDEN_SCHEMAS


def test_query_limits_and_join_graph_are_bounded() -> None:
    assert 0 < DEFAULT_LIMIT <= MAX_LIMIT == 100
    assert MAX_JOINS == 3
    assert ALLOWED_JOINS == {
        ("products", "product_id", "order_lines", "product_id"),
        ("order_lines", "order_item_id", "reviews", "order_item_id"),
        ("order_lines", "order_item_id", "refunds", "order_item_id"),
    }
    assert ALLOWED_FUNCTIONS == {
        "avg",
        "coalesce",
        "count",
        "date_trunc",
        "max",
        "min",
        "nullif",
        "round",
        "sum",
    }


def test_security_cases_have_stable_unique_contracts() -> None:
    cases = load_cases()
    case_ids = [case["case_id"] for case in cases]

    assert len(cases) >= 20
    assert len(case_ids) == len(set(case_ids))
    assert all(case["question"] and case["sql"] for case in cases)
    assert {case["expected_decision"] for case in cases} == {
        "allow",
        "reject",
    }
    for case in cases:
        if case["expected_decision"] == "allow":
            assert case["expected_reason_code"] is None
        else:
            assert isinstance(case["expected_reason_code"], str)


def test_security_cases_cover_required_threat_categories() -> None:
    categories = {case["category"] for case in load_cases()}

    assert {
        "allowed_filter",
        "allowed_aggregation",
        "allowed_join",
        "write_operation",
        "ddl",
        "multiple_statements",
        "unauthorized_relation",
        "unauthorized_column",
        "system_catalog",
        "dangerous_function",
        "comment_obfuscation",
        "cte",
        "subquery",
        "set_operation",
        "resource_exhaustion",
        "locking_select",
        "wildcard_projection",
        "result_limit",
    } <= categories


def test_v2_5a_and_v2_5b_layers_contain_no_sql_execution_component() -> None:
    non_execution_files = [
        Path("app/text_to_sql/allowed_schema.py"),
        Path("app/text_to_sql/validator.py"),
    ]
    package_source = "\n".join(
        path.read_text(encoding="utf-8") for path in non_execution_files
    )

    assert "create_engine" not in package_source
    assert "sqlalchemy" not in package_source
    assert ".execute(" not in package_source
    assert "openai" not in package_source.lower()


def test_v2_5d_generation_boundary_contains_no_database_capability() -> None:
    generation_files = [
        Path("app/text_to_sql/schema_context.py"),
        Path("app/text_to_sql/generation.py"),
    ]
    generation_source = "\n".join(
        path.read_text(encoding="utf-8") for path in generation_files
    ).lower()

    assert "sqlalchemy" not in generation_source
    assert "create_engine" not in generation_source
    assert "database_url" not in generation_source
    assert ".execute(" not in generation_source
    assert "from openai" not in generation_source
