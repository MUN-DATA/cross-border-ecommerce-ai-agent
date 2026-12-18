"""Real PostgreSQL tests for the V2-5C database-enforced boundary."""

import os
from datetime import datetime, timezone
from time import perf_counter

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_POSTGRES_INTEGRATION=1 to run real PostgreSQL tests.",
        allow_module_level=True,
    )

from app.agent.contracts import (  # noqa: E402
    AgentFinalAnswer,
    AgentRequest,
    AgentRunState,
    AgentToolCall,
)
from app.agent.runtime import AgentRuntime  # noqa: E402
from app.database import (  # noqa: E402
    create_text_to_sql_engine,
    engine as owner_engine,
)
from app.repositories.text_to_sql_traces import (  # noqa: E402
    TextToSQLTraceRepository,
)
from app.repositories.agent_runs import AgentRunRepository  # noqa: E402
from app.text_to_sql.executor import SafeSQLExecutor  # noqa: E402
from app.text_to_sql.generation import (  # noqa: E402
    SQLCandidate,
    SQLCandidateGeneration,
)
from app.text_to_sql.service import (  # noqa: E402
    SafeTextToSQLRequest,
    SafeTextToSQLService,
)
from app.text_to_sql.tracing import TextToSQLTrace  # noqa: E402
from app.tools.base import ToolDefinition  # noqa: E402
from app.tools.registry import ToolRegistry  # noqa: E402
from app.tools.safe_text_to_sql import SafeTextToSQLTool  # noqa: E402


TEXT_TO_SQL_DATABASE_URL = os.getenv("TEXT_TO_SQL_DATABASE_URL")
if not TEXT_TO_SQL_DATABASE_URL:
    pytest.skip(
        "TEXT_TO_SQL_DATABASE_URL is required for the read-only integration.",
        allow_module_level=True,
    )

reader_engine = create_text_to_sql_engine(TEXT_TO_SQL_DATABASE_URL)


class IntegrationCandidateProvider:
    def configuration(self) -> dict[str, str]:
        return {"provider": "integration-fixed", "model_name": "none"}

    def generate_candidate(
        self,
        *,
        question: str,
        schema_context: dict[str, object],
    ) -> SQLCandidateGeneration:
        assert schema_context["schema"] == "text2sql_analytics"
        return SQLCandidateGeneration(
            candidate=SQLCandidate(
                decision="generate",
                sql=(
                    "SELECT sku, product_name "
                    "FROM text2sql_analytics.products "
                    "ORDER BY sku LIMIT 2"
                ),
                reason="列出两个商品。",
            ),
            attempt_count=1,
        )


class RuntimeTextToSQLProvider:
    def decide(
        self,
        state: AgentRunState,
        _tools: list[ToolDefinition],
    ):
        if not state.observations:
            return AgentToolCall(
                tool_name="safe_text_to_sql",
                arguments={"question": "列出两个商品名称"},
            )
        evidence_id = state.observations[0].result["evidence_id"]
        return AgentFinalAnswer(
            answer=f"查询返回两个商品。[{evidence_id}]"
        )


def test_reader_role_has_restricted_attributes_and_session_defaults() -> None:
    with reader_engine.connect() as connection:
        settings = connection.execute(
            text(
                """
                SELECT
                    current_user AS current_user,
                    current_setting('transaction_read_only') AS read_only,
                    current_setting('statement_timeout') AS statement_timeout,
                    current_setting('search_path') AS search_path
                """
            )
        ).mappings().one()
        role = connection.execute(
            text(
                """
                SELECT
                    rolsuper,
                    rolcreatedb,
                    rolcreaterole,
                    rolreplication,
                    rolbypassrls,
                    rolconnlimit,
                    pg_has_role(
                        current_user,
                        'text2sql_view_owner',
                        'MEMBER'
                    ) AS owns_view_role
                FROM pg_catalog.pg_roles
                WHERE rolname = current_user
                """
            )
        ).mappings().one()

    assert settings["current_user"] == "text2sql_reader"
    assert settings["read_only"] == "on"
    assert settings["statement_timeout"] == "1s"
    assert "text2sql_analytics" in settings["search_path"]
    assert role == {
        "rolsuper": False,
        "rolcreatedb": False,
        "rolcreaterole": False,
        "rolreplication": False,
        "rolbypassrls": False,
        "rolconnlimit": 4,
        "owns_view_role": False,
    }


def test_analytics_views_use_dedicated_non_login_owner() -> None:
    with reader_engine.connect() as connection:
        owners = connection.execute(
            text(
                """
                SELECT DISTINCT pg_get_userbyid(class.relowner) AS owner
                FROM pg_catalog.pg_class AS class
                JOIN pg_catalog.pg_namespace AS namespace
                    ON namespace.oid = class.relnamespace
                WHERE namespace.nspname = 'text2sql_analytics'
                    AND class.relkind = 'v'
                """
            )
        ).scalars().all()
        owner_can_login = connection.execute(
            text(
                """
                SELECT rolcanlogin
                FROM pg_catalog.pg_roles
                WHERE rolname = 'text2sql_view_owner'
                """
            )
        ).scalar_one()

    assert owners == ["text2sql_view_owner"]
    assert owner_can_login is False


def test_view_owner_has_only_required_base_columns() -> None:
    with owner_engine.connect() as connection:
        with connection.begin():
            connection.execute(text("SET LOCAL ROLE text2sql_view_owner"))
            assert connection.execute(
                text("SELECT product_id FROM public.products LIMIT 1")
            ).scalar_one() > 0

    with owner_engine.connect() as connection:
        with pytest.raises(DBAPIError) as exc_info:
            with connection.begin():
                connection.execute(text("SET LOCAL ROLE text2sql_view_owner"))
                connection.execute(
                    text("SELECT unit_price FROM public.products LIMIT 1")
                )

    assert getattr(exc_info.value.orig, "sqlstate", None) == "42501"


def test_executor_reads_only_the_curated_analytics_view() -> None:
    executor = SafeSQLExecutor(reader_engine)

    result = executor.execute(
        "SELECT sku, product_name "
        "FROM text2sql_analytics.products ORDER BY sku LIMIT 3"
    )

    assert result.status == "success"
    assert result.columns == ["sku", "product_name"]
    assert result.row_count == 3
    assert result.rows[0]["sku"] == "SKU-001"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT sku FROM public.products LIMIT 1",
        "SELECT email FROM public.customers LIMIT 1",
        "SELECT query FROM public.agent_runs LIMIT 1",
        "UPDATE text2sql_analytics.products SET status = 'inactive'",
        "SET ROLE text2sql_view_owner",
    ],
)
def test_reader_role_rejects_base_tables_and_writes(sql: str) -> None:
    with reader_engine.connect() as connection:
        with pytest.raises(DBAPIError) as exc_info:
            connection.execute(text(sql))

    assert getattr(exc_info.value.orig, "sqlstate", None) in {
        "25006",
        "42501",
    }


def test_reader_default_read_only_transaction_rejects_ddl() -> None:
    with reader_engine.connect() as connection:
        with pytest.raises(DBAPIError) as exc_info:
            connection.execute(text("CREATE TEMP TABLE unsafe_probe(id int)"))

    assert getattr(exc_info.value.orig, "sqlstate", None) == "25006"


def test_reader_statement_timeout_cancels_slow_query() -> None:
    started = perf_counter()
    with reader_engine.connect() as connection:
        with pytest.raises(DBAPIError) as exc_info:
            connection.execute(text("SELECT pg_sleep(2)"))
    duration = perf_counter() - started

    assert getattr(exc_info.value.orig, "sqlstate", None) == "57014"
    assert duration < 1.8


def test_application_persists_sanitized_trace_but_reader_cannot_read_it() -> None:
    now = datetime.now(timezone.utc)
    trace = TextToSQLTrace(
        started_at=now,
        finished_at=now,
        duration_ms=5.0,
        question_sha256="a" * 64,
        provider_name="integration-provider",
        generation_status="completed",
        generation_duration_ms=2.0,
        generation_attempts=1,
        candidate_decision="generate",
        candidate_sql_redacted=(
            "SELECT sku FROM text2sql_analytics.products LIMIT '[REDACTED]'"
        ),
        candidate_sql_sha256="b" * 64,
        candidate_sql_length=62,
        validation_decision="allow",
        execution_status="success",
        row_count=1,
    )
    TextToSQLTraceRepository(owner_engine).save(trace)

    try:
        with owner_engine.connect() as connection:
            stored = connection.execute(
                text(
                    """
                    SELECT question_sha256, candidate_sql_redacted, row_count
                    FROM text_to_sql_traces
                    WHERE trace_id = :trace_id
                    """
                ),
                {"trace_id": trace.trace_id},
            ).mappings().one()
        assert stored["question_sha256"] == "a" * 64
        assert "[REDACTED]" in stored["candidate_sql_redacted"]
        assert stored["row_count"] == 1

        with reader_engine.connect() as connection:
            with pytest.raises(DBAPIError) as exc_info:
                connection.execute(
                    text("SELECT * FROM public.text_to_sql_traces LIMIT 1")
                )
        assert getattr(exc_info.value.orig, "sqlstate", None) == "42501"
    finally:
        with owner_engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM text_to_sql_traces WHERE trace_id = :trace_id"
                ),
                {"trace_id": trace.trace_id},
            )


def test_service_runs_mock_generation_through_real_reader_and_trace_store() -> None:
    service = SafeTextToSQLService(
        IntegrationCandidateProvider(),
        SafeSQLExecutor(reader_engine),
        TextToSQLTraceRepository(owner_engine),
    )

    result = service.run(
        SafeTextToSQLRequest(question="列出两个商品名称")
    )

    try:
        assert result.status == "success"
        assert result.persistence_status == "persisted"
        assert result.row_count == 2
        assert result.rows[0]["sku"] == "SKU-001"
        with owner_engine.connect() as connection:
            stored = connection.execute(
                text(
                    """
                    SELECT provider_name, validation_decision,
                           execution_status, row_count, question_sha256
                    FROM text_to_sql_traces
                    WHERE trace_id = :trace_id
                    """
                ),
                {"trace_id": result.trace.trace_id},
            ).mappings().one()
        assert stored["provider_name"] == "integration-fixed"
        assert stored["validation_decision"] == "allow"
        assert stored["execution_status"] == "success"
        assert stored["row_count"] == 2
        assert stored["question_sha256"] != "列出两个商品名称"
    finally:
        with owner_engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM text_to_sql_traces WHERE trace_id = :trace_id"
                ),
                {"trace_id": result.trace.trace_id},
            )


def test_agent_runtime_runs_safe_sql_through_real_reader_and_both_traces() -> None:
    service = SafeTextToSQLService(
        IntegrationCandidateProvider(),
        SafeSQLExecutor(reader_engine),
        TextToSQLTraceRepository(owner_engine),
    )
    registry = ToolRegistry()
    registry.register(SafeTextToSQLTool(service))
    state = AgentRuntime(
        registry,
        RuntimeTextToSQLProvider(),
        run_store=AgentRunRepository(owner_engine),
    ).run(
        AgentRequest(
            query="执行长尾商品分析",
            enable_safe_text_to_sql=True,
        )
    )

    text_to_sql_trace_id = state.observations[0].result["trace"]["trace_id"]
    try:
        assert state.status == "completed"
        assert state.persistence_status == "persisted"
        assert state.observations[0].result["row_count"] == 2
        assert state.observations[0].arguments.keys() == {"question_sha256"}

        with owner_engine.connect() as connection:
            agent_step = connection.execute(
                text(
                    """
                    SELECT arguments, result
                    FROM agent_trace_steps
                    WHERE run_id = :run_id AND step_number = 1
                    """
                ),
                {"run_id": state.run_id},
            ).mappings().one()
            safe_trace = connection.execute(
                text(
                    """
                    SELECT validation_decision, execution_status, row_count
                    FROM text_to_sql_traces
                    WHERE trace_id = :trace_id
                    """
                ),
                {"trace_id": text_to_sql_trace_id},
            ).mappings().one()

        assert set(agent_step["arguments"]) == {"question_sha256"}
        assert agent_step["result"]["row_count"] == 2
        assert safe_trace == {
            "validation_decision": "allow",
            "execution_status": "success",
            "row_count": 2,
        }
    finally:
        with owner_engine.begin() as connection:
            connection.execute(
                text("DELETE FROM agent_runs WHERE run_id = :run_id"),
                {"run_id": state.run_id},
            )
            connection.execute(
                text(
                    "DELETE FROM text_to_sql_traces "
                    "WHERE trace_id = :trace_id"
                ),
                {"trace_id": text_to_sql_trace_id},
            )
