from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.repositories.products import fetch_product_risk
from app.tools.base import BaseTool


class ProductRiskToolInput(BaseModel):
    """Validated arguments accepted by the product-risk tool."""

    model_config = ConfigDict(extra="forbid")

    product_id: int = Field(gt=0)


class ProductRiskMetrics(BaseModel):
    """Business metrics returned after a successful tool call."""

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


class ProductRiskToolResult(BaseModel):
    """Structured result shared by API routes and the future Agent runtime."""

    status: Literal["success", "not_found", "error"]
    data: ProductRiskMetrics | None = None
    error_code: Literal[
        "product_not_found",
        "database_unavailable",
    ] | None = None
    message: str | None = None
    retryable: bool = False


class ProductRiskTool(
    BaseTool[ProductRiskToolInput, ProductRiskToolResult]
):
    """Controlled read-only tool for one product's operating-risk metrics."""

    name = "get_product_risk"
    description = (
        "Return sales, review, and refund risk metrics for one product ID."
    )
    input_schema = ProductRiskToolInput
    output_schema = ProductRiskToolResult

    def __init__(self, database_engine: Engine) -> None:
        self._database_engine = database_engine

    def run(self, tool_input: ProductRiskToolInput) -> ProductRiskToolResult:
        """Execute the controlled repository query and normalize its outcome."""

        try:
            row = fetch_product_risk(
                self._database_engine,
                tool_input.product_id,
            )
        except SQLAlchemyError:
            return ProductRiskToolResult(
                status="error",
                error_code="database_unavailable",
                message="Unable to retrieve product risk metrics.",
                retryable=True,
            )

        if row is None:
            return ProductRiskToolResult(
                status="not_found",
                error_code="product_not_found",
                message="Product not found.",
            )

        return ProductRiskToolResult(
            status="success",
            data=ProductRiskMetrics(**row),
        )
