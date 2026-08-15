from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, TypeAlias
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine
from sqlalchemy.exc import (
    DisconnectionError,
    InterfaceError,
    OperationalError,
    SQLAlchemyError,
    TimeoutError as SQLAlchemyTimeoutError,
)

from app.repositories.product_operations import (
    ProductOperationsRecord,
    fetch_product_operations,
)
from app.tools.base import BaseTool


MINIMUM_ELIGIBLE_ORDER_LINES = 10


class StrictToolModel(BaseModel):
    """Reject undeclared fields in public Tool input and output contracts."""

    model_config = ConfigDict(extra="forbid")


class ProductOperationsToolInput(StrictToolModel):
    """Validated arguments for the controlled operations analysis."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sku: str = Field(min_length=1, max_length=50)
    window_days: Literal[30] = 30
    as_of_date: date


class ProductOperationsScope(StrictToolModel):
    sku: str
    product_name: str
    timezone: str
    as_of_date: date
    window_days: int


class ProductOperationsPeriod(StrictToolModel):
    start_date: date
    end_date: date
    eligible_order_line_count: int = Field(ge=0)
    refund_request_line_count: int = Field(ge=0)
    refund_request_line_rate_percent: Decimal | None


class ProductOperationsTrend(StrictToolModel):
    direction: Literal["increased", "unchanged", "decreased"]
    rate_change_percentage_points: Decimal


class ProductOperationsRefundReason(StrictToolModel):
    reason: str
    refund_record_count: int = Field(ge=1)
    share_percent: Decimal = Field(ge=0, le=100)


class ProductOperationsNegativeReview(StrictToolModel):
    review_id: int = Field(gt=0)
    rating: int = Field(ge=1, le=2)
    review_text: str
    review_date: datetime


class ProductOperationsAnalysis(StrictToolModel):
    """Business measurements exposed to the Agent as one observation."""

    scope: ProductOperationsScope
    current_period: ProductOperationsPeriod
    previous_period: ProductOperationsPeriod
    trend: ProductOperationsTrend | None
    refund_reason_breakdown: list[ProductOperationsRefundReason]
    negative_review_evidence: list[ProductOperationsNegativeReview]


class ProductOperationsTrendEvidence(StrictToolModel):
    evidence_id: str
    evidence_type: Literal["metric"] = "metric"
    source: Literal["synthetic-postgresql"] = "synthetic-postgresql"
    sku: str
    as_of_date: date
    current_period: ProductOperationsPeriod
    previous_period: ProductOperationsPeriod
    trend: ProductOperationsTrend


class ProductOperationsRefundReasonEvidence(StrictToolModel):
    evidence_id: str
    evidence_type: Literal["refund_reason"] = "refund_reason"
    source: Literal["synthetic-postgresql"] = "synthetic-postgresql"
    sku: str
    as_of_date: date
    period_start_date: date
    period_end_date: date
    reason: str
    refund_record_count: int = Field(ge=1)
    share_percent: Decimal = Field(ge=0, le=100)


class ProductOperationsReviewEvidence(StrictToolModel):
    evidence_id: str
    evidence_type: Literal["review"] = "review"
    source: Literal["synthetic-postgresql"] = "synthetic-postgresql"
    sku: str
    review_id: int = Field(gt=0)
    rating: int = Field(ge=1, le=2)
    review_text: str
    review_date: datetime


ProductOperationsEvidence: TypeAlias = Annotated[
    ProductOperationsTrendEvidence
    | ProductOperationsRefundReasonEvidence
    | ProductOperationsReviewEvidence,
    Field(discriminator="evidence_type"),
]


class ProductOperationsToolResult(StrictToolModel):
    """Stable success and failure contract for operations analysis."""

    status: Literal["success", "insufficient_data", "not_found", "error"]
    evidence_quality: Literal["sufficient", "partial"] | None = None
    data: ProductOperationsAnalysis | None = None
    evidence: list[ProductOperationsEvidence] = Field(default_factory=list)
    error_code: Literal[
        "product_not_found",
        "insufficient_history",
        "database_unavailable",
        "internal_error",
    ] | None = None
    message: str | None = None
    retryable: bool = False


class ProductOperationsTool(
    BaseTool[ProductOperationsToolInput, ProductOperationsToolResult]
):
    """Controlled read-only Tool for a two-window SKU investigation."""

    name = "analyze_product_operations"
    description = (
        "Compare one exact SKU across the current and previous 30-day "
        "business windows, returning refund-request rates, refund reasons, "
        "and low-rating review evidence. Use it for product operations "
        "trend or refund-anomaly investigations; it does not retrieve policy."
    )
    input_schema = ProductOperationsToolInput
    output_schema = ProductOperationsToolResult

    def __init__(self, database_engine: Engine) -> None:
        self._database_engine = database_engine

    def run(
        self,
        tool_input: ProductOperationsToolInput,
    ) -> ProductOperationsToolResult:
        """Query the Repository and map technical outcomes to Tool semantics."""

        try:
            row = fetch_product_operations(
                self._database_engine,
                sku=tool_input.sku,
                as_of_date=tool_input.as_of_date,
                window_days=tool_input.window_days,
            )
        except (
            DisconnectionError,
            InterfaceError,
            OperationalError,
            SQLAlchemyTimeoutError,
        ):
            return ProductOperationsToolResult(
                status="error",
                error_code="database_unavailable",
                message="The operations database is temporarily unavailable.",
                retryable=True,
            )
        except SQLAlchemyError:
            return ProductOperationsToolResult(
                status="error",
                error_code="internal_error",
                message="The controlled operations query could not be completed.",
            )

        if row is None:
            return ProductOperationsToolResult(
                status="not_found",
                error_code="product_not_found",
                message="Product not found.",
            )

        try:
            analysis = _build_analysis(row)
        except (KeyError, TypeError, ValueError):
            return ProductOperationsToolResult(
                status="error",
                error_code="internal_error",
                message="The operations result did not match its contract.",
            )

        if (
            analysis.current_period.eligible_order_line_count
            < MINIMUM_ELIGIBLE_ORDER_LINES
            or analysis.previous_period.eligible_order_line_count
            < MINIMUM_ELIGIBLE_ORDER_LINES
        ):
            return ProductOperationsToolResult(
                status="insufficient_data",
                data=analysis.model_copy(
                    update={
                        "trend": None,
                        "refund_reason_breakdown": [],
                        "negative_review_evidence": [],
                    }
                ),
                error_code="insufficient_history",
                message=(
                    "Both analysis windows require at least "
                    f"{MINIMUM_ELIGIBLE_ORDER_LINES} eligible order lines."
                ),
            )

        if analysis.trend is None:
            return ProductOperationsToolResult(
                status="error",
                error_code="internal_error",
                message="The operations result did not contain a valid trend.",
            )

        evidence_quality = (
            "sufficient"
            if analysis.refund_reason_breakdown
            or analysis.negative_review_evidence
            else "partial"
        )
        return ProductOperationsToolResult(
            status="success",
            evidence_quality=evidence_quality,
            data=analysis,
            evidence=_build_evidence(analysis),
        )


def _build_analysis(row: ProductOperationsRecord) -> ProductOperationsAnalysis:
    trend = row["trend"]
    parsed_trend = (
        ProductOperationsTrend.model_validate(trend)
        if trend["direction"] is not None
        and trend["rate_change_percentage_points"] is not None
        else None
    )
    return ProductOperationsAnalysis(
        scope=ProductOperationsScope(
            sku=row["sku"],
            product_name=row["product_name"],
            timezone=row["timezone"],
            as_of_date=row["as_of_date"],
            window_days=row["window_days"],
        ),
        current_period=ProductOperationsPeriod.model_validate(
            row["current_period"]
        ),
        previous_period=ProductOperationsPeriod.model_validate(
            row["previous_period"]
        ),
        trend=parsed_trend,
        refund_reason_breakdown=[
            ProductOperationsRefundReason.model_validate(reason)
            for reason in row["refund_reason_breakdown"]
        ],
        negative_review_evidence=[
            ProductOperationsNegativeReview.model_validate(review)
            for review in row["negative_review_evidence"]
        ],
    )


def _build_evidence(
    analysis: ProductOperationsAnalysis,
) -> list[ProductOperationsEvidence]:
    if analysis.trend is None:
        return []

    sku_token = quote(analysis.scope.sku, safe="-_.~")
    date_token = analysis.scope.as_of_date.isoformat()
    evidence: list[ProductOperationsEvidence] = [
        ProductOperationsTrendEvidence(
            evidence_id=(
                f"data:product-operations:{sku_token}:{date_token}:trend"
            ),
            sku=analysis.scope.sku,
            as_of_date=analysis.scope.as_of_date,
            current_period=analysis.current_period,
            previous_period=analysis.previous_period,
            trend=analysis.trend,
        )
    ]
    evidence.extend(
        ProductOperationsRefundReasonEvidence(
            evidence_id=(
                "data:product-operations:"
                f"{sku_token}:{date_token}:refund-reason:"
                f"{quote(reason.reason, safe='-_.~')}"
            ),
            sku=analysis.scope.sku,
            as_of_date=analysis.scope.as_of_date,
            period_start_date=analysis.current_period.start_date,
            period_end_date=analysis.current_period.end_date,
            reason=reason.reason,
            refund_record_count=reason.refund_record_count,
            share_percent=reason.share_percent,
        )
        for reason in analysis.refund_reason_breakdown
    )
    evidence.extend(
        ProductOperationsReviewEvidence(
            evidence_id=f"data:review:{review.review_id}",
            sku=analysis.scope.sku,
            review_id=review.review_id,
            rating=review.rating,
            review_text=review.review_text,
            review_date=review.review_date,
        )
        for review in analysis.negative_review_evidence
    )
    return evidence
