from decimal import Decimal
import os
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path, Response, status
from pydantic import BaseModel, Field

from sqlalchemy.exc import SQLAlchemyError

from app.agent.contracts import (
    AgentPersistenceStatus,
    AgentRequest,
    AgentRunState,
    AgentRunStatus,
)
from app.agent.openai_provider import OpenAIAgentDecisionProvider
from app.agent.runtime import AgentRuntime
from app.database import (
    check_database_connection,
    create_text_to_sql_engine,
    engine,
)
from app.generation.openai_provider import OpenAIResponsesProvider
from app.rag.policy_answering import (
    PolicyRAGRequest,
    PolicyRAGResult,
    PolicyRAGService,
)
from app.rag.agentic_policy_retrieval import (
    BoundedAgenticPolicyRetriever,
    GenerationPolicyEvidenceAssessmentProvider,
)
from app.repositories.agent_runs import AgentRunRepository
from app.repositories.products import fetch_active_products
from app.repositories.text_to_sql_traces import TextToSQLTraceRepository
from app.retrieval.policy_backend import LazyPolicySearchBackend
from app.tools.base import ToolDefinition
from app.tools.agentic_policy_search import AgenticPolicySearchTool
from app.tools.executor import ToolExecutor
from app.tools.policy_search import PolicySearchTool
from app.tools.product_operations import ProductOperationsTool
from app.tools.product_risk import ProductRiskTool, ProductRiskToolResult
from app.tools.registry import ToolRegistry
from app.tools.safe_text_to_sql import SafeTextToSQLTool
from app.text_to_sql.executor import SafeSQLExecutor
from app.text_to_sql.generation import GenerationSQLCandidateProvider
from app.text_to_sql.service import SafeTextToSQLService


app = FastAPI(
    title="Enterprise Data & Knowledge AI Agent Platform",
    description=(
        "Backend API for ecommerce operations risk and policy analysis."
    ),
    version="0.3.0",
)

product_risk_tool = ProductRiskTool(engine)
product_operations_tool = ProductOperationsTool(engine)
policy_search_tool = PolicySearchTool(LazyPolicySearchBackend())
tool_registry = ToolRegistry()
tool_registry.register(product_risk_tool)
tool_registry.register(product_operations_tool)
tool_registry.register(policy_search_tool)
agentic_policy_retriever = BoundedAgenticPolicyRetriever(
    tool_registry,
    GenerationPolicyEvidenceAssessmentProvider(OpenAIResponsesProvider()),
)
agentic_policy_search_tool = AgenticPolicySearchTool(
    agentic_policy_retriever
)
tool_registry.register(agentic_policy_search_tool)
text_to_sql_database_url = os.getenv("TEXT_TO_SQL_DATABASE_URL")
safe_text_to_sql_service = (
    SafeTextToSQLService(
        GenerationSQLCandidateProvider(OpenAIResponsesProvider()),
        SafeSQLExecutor(create_text_to_sql_engine(text_to_sql_database_url)),
        TextToSQLTraceRepository(engine),
    )
    if text_to_sql_database_url
    else None
)
safe_text_to_sql_tool = SafeTextToSQLTool(safe_text_to_sql_service)
tool_registry.register(safe_text_to_sql_tool)
policy_rag_service = PolicyRAGService(
    tool_registry,
    OpenAIResponsesProvider(),
)
agent_run_repository = AgentRunRepository(engine)
agent_runtime = AgentRuntime(
    tool_registry,
    OpenAIAgentDecisionProvider(),
    tool_executor=ToolExecutor(tool_registry),
    run_store=agent_run_repository,
)


class ReviewRequest(BaseModel):
    """Data received when a product review is submitted."""

    product_id: str = Field(min_length=1)
    review_text: str = Field(min_length=3, max_length=2000)
    rating: int = Field(ge=1, le=5)


class ReviewAnalysis(BaseModel):
    """Structured analysis returned by the API."""

    product_id: str
    sentiment: Literal["negative", "neutral", "positive"]
    priority: Literal["low", "medium", "high"]
    summary: str


class DatabaseHealthResponse(BaseModel):
    """Structured response for the database health check."""

    status: Literal["healthy"]
    database: Literal["connected"]


class ProductResponse(BaseModel):
    """Product data returned by the API."""

    product_id: int
    sku: str
    product_name: str
    category: str
    unit_price: Decimal
    status: str


class ProductRiskResponse(BaseModel):
    """Aggregated sales, review, and refund metrics for one product."""

    product_id: int
    sku: str
    product_name: str
    units_sold: int
    sales_amount: Decimal
    review_count: int
    average_rating: Decimal | None
    low_rating_count: int
    refunded_item_count: int
    refund_amount: Decimal
    refund_rate_percent: Decimal


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "message": "Enterprise Data & Knowledge AI Agent Platform",
        "status": "running",
    }


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "healthy"}


@app.get(
    "/health/database",
    response_model=DatabaseHealthResponse,
)
def database_health_check() -> DatabaseHealthResponse:
    """Check whether the API can communicate with PostgreSQL."""

    try:
        is_connected = check_database_connection()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        ) from exc

    if not is_connected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database health check failed.",
        )

    return DatabaseHealthResponse(
        status="healthy",
        database="connected",
    )


@app.get(
    "/tools",
    response_model=list[ToolDefinition],
)
def list_tools() -> list[ToolDefinition]:
    """Return registered tool definitions for discovery and inspection."""

    return tool_registry.list_definitions()


@app.post(
    "/agent/runs",
    response_model=AgentRunState,
    responses={
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "model": AgentRunState,
            "description": "Agent stopped because of an internal limit or state.",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": AgentRunState,
            "description": "The model provider or a requested tool is unavailable.",
        },
    },
)
def run_agent(
    request: AgentRequest,
    response: Response,
) -> AgentRunState:
    """Run one bounded Agent loop with the registered SQL and RAG tools."""

    result = agent_runtime.run(request)
    if result.persistence_status == AgentPersistenceStatus.FAILED:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    elif result.status == AgentRunStatus.FAILED:
        if result.error_code in {
            "database_unavailable",
            "decision_unavailable",
            "tool_execution_failed",
            "tool_timeout",
        }:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        else:
            response.status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    return result


@app.post(
    "/policies/answer",
    response_model=PolicyRAGResult,
)
def answer_policy_question(
    request: PolicyRAGRequest,
    response: Response,
) -> PolicyRAGResult:
    """Retrieve policy evidence and generate one cited answer."""

    result = policy_rag_service.answer(request)
    if result.status == "error":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


@app.get(
    "/products",
    response_model=list[ProductResponse],
)
def list_products() -> list[ProductResponse]:
    """Return all active products from PostgreSQL."""

    try:
        rows = fetch_active_products(engine)
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to retrieve products.",
        ) from exc

    return [ProductResponse(**row) for row in rows]


@app.get(
    "/products/{product_id}/risk",
    response_model=ProductRiskResponse,
)
def get_product_risk(
    product_id: Annotated[int, Path(gt=0)],
) -> ProductRiskResponse:
    """Return aggregated business risk indicators for one product."""

    result = ProductRiskToolResult.model_validate(
        tool_registry.invoke(
            "get_product_risk",
            {"product_id": product_id},
        )
    )

    if result.status == "error":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=result.message,
        )

    if result.status == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=result.message,
        )

    if result.data is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Product risk tool returned an invalid result.",
        )

    return ProductRiskResponse(**result.data.model_dump())


@app.post("/reviews/analyze", response_model=ReviewAnalysis)
def analyze_review(review: ReviewRequest) -> ReviewAnalysis:
    """Analyze a review using simple rules.

    This rule-based implementation will later be replaced by an LLM.
    """

    if review.rating <= 2:
        sentiment = "negative"
    elif review.rating == 3:
        sentiment = "neutral"
    else:
        sentiment = "positive"

    if review.rating == 1:
        priority = "high"
    elif review.rating <= 3:
        priority = "medium"
    else:
        priority = "low"

    summary = (
        f"Review classified as {sentiment}. "
        f"Customer gave a rating of {review.rating}/5."
    )

    return ReviewAnalysis(
        product_id=review.product_id,
        sentiment=sentiment,
        priority=priority,
        summary=summary,
    )
