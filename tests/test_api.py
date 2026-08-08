import os
from decimal import Decimal
from typing import Iterator

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError


os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test_user@localhost:5432/test_agent_bi",
)

import app.main as main_module  # noqa: E402
from app.agent.contracts import (  # noqa: E402
    AgentDecision,
    AgentFinalAnswer,
    AgentRunState,
    AgentToolCall,
)
from app.agent.runtime import AgentRuntime  # noqa: E402
from app.tools.base import ToolDefinition  # noqa: E402
from app.tools.policy_search import (  # noqa: E402
    PolicyEvidence,
    PolicySearchToolResult,
)
from app.tools.product_risk import (  # noqa: E402
    ProductRiskMetrics,
    ProductRiskToolResult,
)
from app.rag.policy_answering import (  # noqa: E402
    PolicyCitation,
    PolicyRAGResult,
)


client = TestClient(main_module.app)


class ScriptedAgentDecisionProvider:
    """Return deterministic decisions without calling a real model."""

    def __init__(self, decisions: list[AgentDecision]) -> None:
        self._decisions: Iterator[AgentDecision] = iter(decisions)

    def decide(
        self,
        _state: AgentRunState,
        _tools: list[ToolDefinition],
    ) -> AgentDecision:
        return next(self._decisions)


class UnavailableAgentDecisionProvider:
    """Simulate a model provider outage for the API failure path."""

    def decide(
        self,
        _state: AgentRunState,
        _tools: list[ToolDefinition],
    ) -> AgentDecision:
        raise RuntimeError("model unavailable")


def test_health_check_returns_healthy_status() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_database_health_check_returns_connected(monkeypatch) -> None:
    monkeypatch.setattr(
        main_module,
        "check_database_connection",
        lambda: True,
    )

    response = client.get("/health/database")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "database": "connected",
    }


def test_database_health_check_returns_503_on_database_error(monkeypatch) -> None:
    def raise_database_error() -> bool:
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(
        main_module,
        "check_database_connection",
        raise_database_error,
    )

    response = client.get("/health/database")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is unavailable."}


def test_list_tools_returns_registered_tool_definition() -> None:
    response = client.get("/tools")

    assert response.status_code == 200
    definitions = response.json()
    assert len(definitions) == 2
    definitions_by_name = {
        definition["name"]: definition
        for definition in definitions
    }
    assert set(definitions_by_name) == {
        "get_product_risk",
        "search_policy",
    }
    assert definitions_by_name["get_product_risk"]["input_schema"][
        "properties"
    ]["product_id"][
        "exclusiveMinimum"
    ] == 0
    assert definitions_by_name["search_policy"]["input_schema"][
        "properties"
    ]["top_k"]["maximum"] == 10


def test_agent_run_executes_sql_and_rag_tools_then_answers(
    monkeypatch,
) -> None:
    provider = ScriptedAgentDecisionProvider(
        [
            AgentToolCall(
                tool_name="get_product_risk",
                arguments={"product_id": 2},
            ),
            AgentToolCall(
                tool_name="search_policy",
                arguments={"query": "商品退款售后政策", "top_k": 1},
            ),
            AgentFinalAnswer(
                answer="商品退款率较高，应结合售后政策处理。[policy#refund]"
            ),
        ]
    )
    monkeypatch.setattr(
        main_module,
        "agent_runtime",
        AgentRuntime(main_module.tool_registry, provider),
    )
    monkeypatch.setattr(
        main_module.product_risk_tool,
        "run",
        lambda _tool_input: ProductRiskToolResult(
            status="success",
            data=ProductRiskMetrics(
                product_id=2,
                sku="SKU-002",
                product_name="便携榨汁杯",
                units_sold=2,
                sales_amount=Decimal("318.00"),
                review_count=2,
                average_rating=Decimal("1.50"),
                low_rating_count=2,
                refunded_item_count=2,
                refund_amount=Decimal("318.00"),
                refund_rate_percent=Decimal("100.00"),
            ),
        ),
    )
    monkeypatch.setattr(
        main_module.policy_search_tool,
        "run",
        lambda _tool_input: PolicySearchToolResult(
            status="success",
            matches=[
                PolicyEvidence(
                    chunk_id="policy#refund",
                    document_id="policy-v1",
                    title="平台售后政策",
                    section="退款处理",
                    content="符合条件的订单可以申请退款。",
                    source="test-policy",
                    score=0.91,
                )
            ],
        ),
    )

    response = client.post(
        "/agent/runs",
        json={"query": "分析商品 2 的风险并结合售后政策给出建议"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["step_count"] == 3
    assert body["final_answer"].startswith("商品退款率较高")
    assert [
        observation["tool_name"]
        for observation in body["observations"]
    ] == ["get_product_risk", "search_policy"]
    assert body["observations"][0]["result"]["status"] == "success"
    assert body["observations"][1]["result"]["matches"][0][
        "chunk_id"
    ] == "policy#refund"
    assert body["finished_at"] is not None
    assert body["duration_ms"] >= 0
    assert [step["decision_type"] for step in body["trace_steps"]] == [
        "tool_call",
        "tool_call",
        "final_answer",
    ]
    assert body["trace_steps"][0]["tool_name"] == "get_product_risk"
    assert body["trace_steps"][1]["tool_name"] == "search_policy"
    assert body["trace_steps"][2]["status"] == "completed"


def test_agent_run_returns_503_when_decision_provider_is_unavailable(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        main_module,
        "agent_runtime",
        AgentRuntime(
            main_module.tool_registry,
            UnavailableAgentDecisionProvider(),
        ),
    )

    response = client.post(
        "/agent/runs",
        json={"query": "分析商品 2 的经营风险"},
    )

    assert response.status_code == 503
    assert response.json()["status"] == "failed"
    assert response.json()["error_code"] == "decision_unavailable"


def test_agent_run_returns_503_when_tool_times_out(monkeypatch) -> None:
    def return_tool_timeout(request) -> AgentRunState:
        return AgentRunState(
            request=request,
            status="failed",
            step_count=1,
            error_code="tool_timeout",
            message="Requested tool exceeded its execution timeout.",
        )

    monkeypatch.setattr(
        main_module.agent_runtime,
        "run",
        return_tool_timeout,
    )

    response = client.post(
        "/agent/runs",
        json={"query": "分析商品 2 的经营风险"},
    )

    assert response.status_code == 503
    assert response.json()["error_code"] == "tool_timeout"


def test_agent_run_returns_503_when_persistence_fails(monkeypatch) -> None:
    def return_unpersisted_result(request) -> AgentRunState:
        return AgentRunState(
            request=request,
            status="completed",
            step_count=1,
            final_answer="Answer was generated.",
            persistence_status="failed",
            persistence_error="Unable to persist the Agent Run.",
        )

    monkeypatch.setattr(
        main_module.agent_runtime,
        "run",
        return_unpersisted_result,
    )

    response = client.post(
        "/agent/runs",
        json={"query": "生成并保存分析结果"},
    )

    assert response.status_code == 503
    assert response.json()["status"] == "completed"
    assert response.json()["persistence_status"] == "failed"


def test_agent_run_validates_request_before_starting_runtime() -> None:
    response = client.post("/agent/runs", json={"query": " "})

    assert response.status_code == 422


def test_agent_run_openapi_documents_failure_responses() -> None:
    operation = client.get("/openapi.json").json()["paths"][
        "/agent/runs"
    ]["post"]

    assert {"200", "422", "500", "503"} <= set(operation["responses"])


def test_policy_answer_endpoint_returns_cited_answer(monkeypatch) -> None:
    monkeypatch.setattr(
        main_module.policy_rag_service,
        "answer",
        lambda _request: PolicyRAGResult(
            status="success",
            answer="商品破损可以申请退款。[policy#quality]",
            citations=[
                PolicyCitation(
                    chunk_id="policy#quality",
                    title="售后政策",
                    section="商品质量问题",
                    source="test-policy",
                )
            ],
        ),
    )

    response = client.post(
        "/policies/answer",
        json={"query": "商品破损了怎么办？", "top_k": 1},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "success"
    assert response.json()["citations"][0]["chunk_id"] == "policy#quality"


def test_policy_answer_endpoint_returns_503_on_generation_error(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        main_module.policy_rag_service,
        "answer",
        lambda _request: PolicyRAGResult(
            status="error",
            error_code="generation_unavailable",
            message="Unable to generate a policy answer.",
            retryable=True,
        ),
    )

    response = client.post(
        "/policies/answer",
        json={"query": "商品破损了怎么办？"},
    )

    assert response.status_code == 503
    assert response.json()["error_code"] == "generation_unavailable"


def test_list_products_returns_structured_products(monkeypatch) -> None:
    product_rows = [
        {
            "product_id": 1,
            "sku": "SKU-001",
            "product_name": "无线蓝牙耳机",
            "category": "数码配件",
            "unit_price": Decimal("299.00"),
            "status": "active",
        }
    ]
    monkeypatch.setattr(
        main_module,
        "fetch_active_products",
        lambda _engine: product_rows,
    )

    response = client.get("/products")

    assert response.status_code == 200
    assert response.json() == [
        {
            "product_id": 1,
            "sku": "SKU-001",
            "product_name": "无线蓝牙耳机",
            "category": "数码配件",
            "unit_price": "299.00",
            "status": "active",
        }
    ]


def test_list_products_returns_503_on_database_error(monkeypatch) -> None:
    def raise_database_error(_engine):
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(
        main_module,
        "fetch_active_products",
        raise_database_error,
    )

    response = client.get("/products")

    assert response.status_code == 503
    assert response.json() == {"detail": "Unable to retrieve products."}


def test_get_product_risk_returns_structured_metrics(monkeypatch) -> None:
    product_risk = ProductRiskToolResult(
        status="success",
        data=ProductRiskMetrics(
            product_id=2,
            sku="SKU-002",
            product_name="便携榨汁杯",
            units_sold=2,
            sales_amount=Decimal("318.00"),
            review_count=2,
            average_rating=Decimal("1.50"),
            low_rating_count=2,
            refunded_item_count=2,
            refund_amount=Decimal("318.00"),
            refund_rate_percent=Decimal("100.00"),
        ),
    )
    monkeypatch.setattr(
        main_module.product_risk_tool,
        "run",
        lambda _tool_input: product_risk,
    )

    response = client.get("/products/2/risk")

    assert response.status_code == 200
    assert response.json() == {
        "product_id": 2,
        "sku": "SKU-002",
        "product_name": "便携榨汁杯",
        "units_sold": 2,
        "sales_amount": "318.00",
        "review_count": 2,
        "average_rating": "1.50",
        "low_rating_count": 2,
        "refunded_item_count": 2,
        "refund_amount": "318.00",
        "refund_rate_percent": "100.00",
    }


def test_get_product_risk_returns_404_when_product_is_missing(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        main_module.product_risk_tool,
        "run",
        lambda _tool_input: ProductRiskToolResult(
            status="not_found",
            error_code="product_not_found",
            message="Product not found.",
        ),
    )

    response = client.get("/products/999/risk")

    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found."}


def test_get_product_risk_returns_503_on_database_error(monkeypatch) -> None:
    monkeypatch.setattr(
        main_module.product_risk_tool,
        "run",
        lambda _tool_input: ProductRiskToolResult(
            status="error",
            error_code="database_unavailable",
            message="Unable to retrieve product risk metrics.",
            retryable=True,
        ),
    )

    response = client.get("/products/2/risk")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Unable to retrieve product risk metrics.",
    }


def test_get_product_risk_rejects_non_integer_product_id() -> None:
    response = client.get("/products/not-a-number/risk")

    assert response.status_code == 422


def test_get_product_risk_rejects_non_positive_product_id() -> None:
    response = client.get("/products/0/risk")

    assert response.status_code == 422
