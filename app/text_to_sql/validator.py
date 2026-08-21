"""PostgreSQL AST validation for untrusted SQL candidates.

The validator never opens a database connection and never executes SQL.
"""

from typing import Literal

import sqlglot
from pydantic import BaseModel, ConfigDict
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from app.text_to_sql.allowed_schema import (
    ALLOWED_FUNCTIONS,
    ALLOWED_JOINS,
    ALLOWED_RELATIONS,
    ANALYTICS_SCHEMA,
    DEFAULT_LIMIT,
    MAX_JOINS,
    MAX_LIMIT,
)


MAX_SQL_LENGTH = 10_000
MAX_AST_NODES = 500

SQLValidationReason = Literal[
    "empty_sql",
    "sql_too_long",
    "parse_error",
    "multiple_statements",
    "statement_not_select",
    "comments_not_allowed",
    "schema_not_allowed",
    "relation_not_allowed",
    "column_not_allowed",
    "function_not_allowed",
    "query_structure_not_allowed",
    "join_not_allowed",
    "locking_clause_not_allowed",
    "wildcard_not_allowed",
    "limit_exceeded",
]


class SQLValidationResult(BaseModel):
    """Fail-closed decision returned before any future execution step."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["allow", "reject"]
    reason_code: SQLValidationReason | None = None
    normalized_sql: str | None = None


_ALLOWED_AST_TYPES = (
    exp.Add,
    exp.Alias,
    exp.And,
    exp.Avg,
    exp.Between,
    exp.Boolean,
    exp.Coalesce,
    exp.Column,
    exp.Count,
    exp.Distinct,
    exp.Div,
    exp.EQ,
    exp.Filter,
    exp.From,
    exp.GT,
    exp.GTE,
    exp.Group,
    exp.Having,
    exp.ILike,
    exp.In,
    exp.Identifier,
    exp.Is,
    exp.Join,
    exp.LT,
    exp.LTE,
    exp.Like,
    exp.Limit,
    exp.Literal,
    exp.Max,
    exp.Min,
    exp.Mod,
    exp.Mul,
    exp.NEQ,
    exp.Neg,
    exp.Not,
    exp.Null,
    exp.Nullif,
    exp.Or,
    exp.Order,
    exp.Ordered,
    exp.Paren,
    exp.Round,
    exp.Select,
    exp.Star,
    exp.Sub,
    exp.Sum,
    exp.Table,
    exp.TableAlias,
    exp.TimestampTrunc,
    exp.Tuple,
    exp.Var,
    exp.Where,
)


def validate_sql_candidate(sql: str) -> SQLValidationResult:
    """Parse and validate one SQL candidate without executing it."""

    if not sql or not sql.strip():
        return _reject("empty_sql")
    if len(sql) > MAX_SQL_LENGTH:
        return _reject("sql_too_long")

    try:
        statements = sqlglot.parse(
            sql,
            read="postgres",
            max_nodes=MAX_AST_NODES,
        )
    except (ParseError, TokenError, RecursionError, ValueError):
        return _reject("parse_error")

    parsed = [statement for statement in statements if statement is not None]
    if len(parsed) != 1:
        return _reject("multiple_statements")

    statement = parsed[0]
    if any(node.comments for node in statement.walk()):
        return _reject("comments_not_allowed")
    if isinstance(statement, exp.SetOperation):
        return _reject("query_structure_not_allowed")
    if not isinstance(statement, exp.Select):
        return _reject("statement_not_select")

    structure_error = _validate_query_structure(statement)
    if structure_error is not None:
        return _reject(structure_error)

    function_error = _validate_functions(statement)
    if function_error is not None:
        return _reject(function_error)

    relation_result = _collect_relations(statement)
    if isinstance(relation_result, str):
        return _reject(relation_result)
    alias_to_relation = relation_result

    join_error = _validate_joins(statement, alias_to_relation)
    if join_error is not None:
        return _reject(join_error)

    column_error = _validate_columns(statement, alias_to_relation)
    if column_error is not None:
        return _reject(column_error)

    unknown_node = next(
        (
            node
            for node in statement.walk()
            if not isinstance(node, _ALLOWED_AST_TYPES)
        ),
        None,
    )
    if unknown_node is not None:
        return _reject("query_structure_not_allowed")

    limit_error = _normalize_limit(statement)
    if limit_error is not None:
        return _reject(limit_error)

    return SQLValidationResult(
        decision="allow",
        normalized_sql=statement.sql(dialect="postgres"),
    )


def _validate_query_structure(statement: exp.Select) -> SQLValidationReason | None:
    if statement.args.get("with_") is not None:
        return "query_structure_not_allowed"
    if statement.args.get("into") is not None:
        return "query_structure_not_allowed"
    if statement.args.get("offset") is not None:
        return "query_structure_not_allowed"
    if statement.args.get("locks"):
        return "locking_clause_not_allowed"
    if any(statement.find_all(exp.Subquery)):
        return "query_structure_not_allowed"
    if any(statement.find_all(exp.Window)):
        return "query_structure_not_allowed"
    if any(statement.find_all(exp.Lateral)):
        return "query_structure_not_allowed"
    if any(statement.find_all(exp.SetOperation)):
        return "query_structure_not_allowed"

    from_clause = statement.args.get("from_")
    if from_clause is None or not isinstance(from_clause.this, exp.Table):
        # Function-only SELECTs are classified by the function check first.
        if not any(statement.find_all(exp.Func)):
            return "query_structure_not_allowed"

    if any(_is_wildcard_projection(item) for item in statement.expressions):
        return "wildcard_not_allowed"
    if not statement.expressions:
        return "query_structure_not_allowed"
    return None


def _validate_functions(statement: exp.Select) -> SQLValidationReason | None:
    for function in statement.find_all(exp.Func):
        function_name = function.sql_name().lower()
        if isinstance(function, exp.TimestampTrunc):
            function_name = "date_trunc"
        if function_name not in ALLOWED_FUNCTIONS:
            return "function_not_allowed"
    return None


def _collect_relations(
    statement: exp.Select,
) -> dict[str, str] | SQLValidationReason:
    tables = list(statement.find_all(exp.Table))
    if not tables:
        return "relation_not_allowed"

    alias_to_relation: dict[str, str] = {}
    seen_relations: set[str] = set()
    for table in tables:
        if table.catalog:
            return "schema_not_allowed"
        schema = table.db.lower()
        if schema in {"information_schema", "pg_catalog"}:
            return "schema_not_allowed"

        relation = table.name.lower()
        if relation not in ALLOWED_RELATIONS:
            return "relation_not_allowed"
        if schema != ANALYTICS_SCHEMA:
            return "schema_not_allowed"
        if relation in seen_relations:
            return "join_not_allowed"
        seen_relations.add(relation)

        alias = table.alias_or_name.lower()
        if alias in alias_to_relation:
            return "query_structure_not_allowed"
        alias_to_relation[alias] = relation

    return alias_to_relation


def _validate_joins(
    statement: exp.Select,
    alias_to_relation: dict[str, str],
) -> SQLValidationReason | None:
    joins = statement.args.get("joins") or []
    if len(joins) > MAX_JOINS:
        return "join_not_allowed"

    from_table = statement.args["from_"].this
    if not isinstance(from_table, exp.Table):
        return "join_not_allowed"
    seen_aliases = {from_table.alias_or_name.lower()}

    for join in joins:
        if not isinstance(join.this, exp.Table):
            return "join_not_allowed"
        side = join.side.upper()
        kind = join.kind.upper()
        if not (
            (side == "" and kind in {"", "INNER"})
            or (side == "LEFT" and kind == "")
        ):
            return "join_not_allowed"

        joined_alias = join.this.alias_or_name.lower()
        condition = join.args.get("on")
        if not isinstance(condition, exp.EQ):
            return "join_not_allowed"
        left = condition.this
        right = condition.expression
        if not isinstance(left, exp.Column) or not isinstance(right, exp.Column):
            return "join_not_allowed"
        if not left.table or not right.table:
            return "join_not_allowed"

        left_alias = left.table.lower()
        right_alias = right.table.lower()
        if left_alias not in alias_to_relation or right_alias not in alias_to_relation:
            return "join_not_allowed"
        if joined_alias not in {left_alias, right_alias}:
            return "join_not_allowed"
        other_alias = right_alias if joined_alias == left_alias else left_alias
        if other_alias not in seen_aliases:
            return "join_not_allowed"

        edge = (
            alias_to_relation[left_alias],
            left.name.lower(),
            alias_to_relation[right_alias],
            right.name.lower(),
        )
        reverse_edge = (edge[2], edge[3], edge[0], edge[1])
        if edge not in ALLOWED_JOINS and reverse_edge not in ALLOWED_JOINS:
            return "join_not_allowed"
        seen_aliases.add(joined_alias)
    return None


def _validate_columns(
    statement: exp.Select,
    alias_to_relation: dict[str, str],
) -> SQLValidationReason | None:
    projection_aliases = {
        item.alias.lower()
        for item in statement.expressions
        if item.alias
    }

    for column in statement.find_all(exp.Column):
        if column.catalog or column.db:
            return "column_not_allowed"
        if isinstance(column.this, exp.Star):
            if not isinstance(column.parent, exp.Count):
                return "wildcard_not_allowed"
            continue

        name = column.name.lower()
        if column.table:
            alias = column.table.lower()
            relation = alias_to_relation.get(alias)
            if relation is None:
                return "column_not_allowed"
            if name not in ALLOWED_RELATIONS[relation].columns:
                return "column_not_allowed"
            continue

        matching_relations = {
            relation
            for relation in alias_to_relation.values()
            if name in ALLOWED_RELATIONS[relation].columns
        }
        if len(matching_relations) == 1:
            continue
        if (
            name in projection_aliases
            and column.find_ancestor(exp.Order, exp.Having) is not None
        ):
            continue
        return "column_not_allowed"
    return None


def _normalize_limit(statement: exp.Select) -> SQLValidationReason | None:
    limit = statement.args.get("limit")
    if limit is None:
        statement.set(
            "limit",
            exp.Limit(expression=exp.Literal.number(DEFAULT_LIMIT)),
        )
        return None

    expression = limit.expression
    if not isinstance(expression, exp.Literal) or expression.is_string:
        return "limit_exceeded"
    try:
        value = int(expression.this)
    except (TypeError, ValueError):
        return "limit_exceeded"
    if value <= 0 or value > MAX_LIMIT:
        return "limit_exceeded"
    return None


def _is_wildcard_projection(expression: exp.Expression) -> bool:
    value = expression.this if isinstance(expression, exp.Alias) else expression
    return isinstance(value, exp.Star) or (
        isinstance(value, exp.Column) and isinstance(value.this, exp.Star)
    )


def _reject(reason_code: SQLValidationReason) -> SQLValidationResult:
    return SQLValidationResult(
        decision="reject",
        reason_code=reason_code,
    )
