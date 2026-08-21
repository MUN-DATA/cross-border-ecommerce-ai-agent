import json

import pytest
from pydantic import ValidationError

from app.text_to_sql.generation import (
    GenerationSQLCandidateProvider,
    SQLCandidate,
    SQLCandidateGenerationError,
)
from app.text_to_sql.schema_context import build_sql_generation_schema_context


class ScriptedGenerationProvider:
    model_name = "mock-model"
    max_output_tokens = 300

    def __init__(self, responses: list[str]) -> None:
        self._responses = iter(responses)
        self.calls: list[tuple[str, str]] = []

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return next(self._responses)


def test_schema_context_contains_only_allowlisted_analytics_objects() -> None:
    context = build_sql_generation_schema_context()
    serialized = json.dumps(context, ensure_ascii=False)

    assert context["schema"] == "text2sql_analytics"
    assert {
        relation["name"] for relation in context["relations"]
    } == {
        "text2sql_analytics.products",
        "text2sql_analytics.order_lines",
        "text2sql_analytics.reviews",
        "text2sql_analytics.refunds",
    }
    for forbidden in (
        "customers",
        "email",
        "review_text",
        "agent_runs",
        "tracking_number",
        "DATABASE_URL",
        "password",
    ):
        assert forbidden not in serialized

    semantics = context["business_semantics"]
    assert semantics[
        "text2sql_analytics.order_lines.order_status"
    ]["completed_sales_values"] == ["delivered", "refunded"]
    assert semantics["sales_amount"]["expression"] == (
        "order_lines.quantity * order_lines.unit_price"
    )


def test_candidate_contract_requires_sql_only_for_generate() -> None:
    generated = SQLCandidate(
        decision="generate",
        sql="SELECT sku FROM text2sql_analytics.products LIMIT 5",
        reason="查询商品SKU。",
    )
    abstained = SQLCandidate(
        decision="abstain",
        sql=None,
        reason="允许Schema不包含客户资料。",
    )

    assert generated.sql is not None
    assert abstained.sql is None
    with pytest.raises(ValidationError):
        SQLCandidate(decision="generate", reason="缺少SQL。")
    with pytest.raises(ValidationError):
        SQLCandidate(
            decision="abstain",
            sql="SELECT 1",
            reason="不应带SQL。",
        )


def test_generation_adapter_sends_cropped_schema_and_parses_json() -> None:
    raw = json.dumps(
        {
            "decision": "generate",
            "sql": (
                "SELECT sku FROM text2sql_analytics.products LIMIT 5"
            ),
            "reason": "查询商品SKU。",
        },
        ensure_ascii=False,
    )
    generation = ScriptedGenerationProvider([raw])
    provider = GenerationSQLCandidateProvider(generation)
    schema_context = build_sql_generation_schema_context()

    result = provider.generate_candidate(
        question="列出五个商品SKU",
        schema_context=schema_context,
    )

    assert result.candidate.decision == "generate"
    assert result.attempt_count == 1
    sent_payload = json.loads(generation.calls[0][1])
    assert sent_payload == {
        "question": "列出五个商品SKU",
        "schema_context": schema_context,
        "generation_attempt": 1,
        "previous_output_invalid": False,
    }
    assert "execute" not in sent_payload
    assert "connection" not in sent_payload


def test_generation_adapter_retries_invalid_structure_with_a_fixed_limit() -> None:
    generation = ScriptedGenerationProvider(
        [
            "not-json",
            json.dumps(
                {
                    "decision": "abstain",
                    "sql": None,
                    "reason": "允许Schema无法回答。",
                },
                ensure_ascii=False,
            ),
        ]
    )
    provider = GenerationSQLCandidateProvider(
        generation,
        max_generation_attempts=2,
    )

    result = provider.generate_candidate(
        question="查询客户邮箱",
        schema_context=build_sql_generation_schema_context(),
    )

    assert result.candidate.decision == "abstain"
    assert result.attempt_count == 2
    assert len(generation.calls) == 2
    assert json.loads(generation.calls[1][1])["previous_output_invalid"] is True


def test_generation_adapter_normalizes_repeated_invalid_output() -> None:
    provider = GenerationSQLCandidateProvider(
        ScriptedGenerationProvider(["bad", "still bad"]),
        max_generation_attempts=2,
    )

    with pytest.raises(
        SQLCandidateGenerationError,
        match="invalid structured output",
    ):
        provider.generate_candidate(
            question="查询商品",
            schema_context=build_sql_generation_schema_context(),
        )


def test_generation_configuration_contains_no_prompt_or_secret() -> None:
    provider = GenerationSQLCandidateProvider(
        ScriptedGenerationProvider(["unused"])
    )

    configuration = provider.configuration()

    assert configuration["model_name"] == "mock-model"
    assert configuration["max_output_tokens"] == 300
    assert len(str(configuration["prompt_sha256"])) == 64
    serialized = json.dumps(configuration)
    assert "You generate" not in serialized
    assert "API_KEY" not in serialized
