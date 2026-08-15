from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, TypedDict
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.business_time import BUSINESS_TIMEZONE


_PERCENT_QUANTUM = Decimal("0.01")


class OperationPeriodRecord(TypedDict):
    """One inclusive business-date window and its refund-request metric."""

    start_date: date
    end_date: date
    eligible_order_line_count: int
    refund_request_line_count: int
    refund_request_line_rate_percent: Decimal | None


class RefundReasonRecord(TypedDict):
    """Current-window refund-request reason distribution."""

    reason: str
    refund_record_count: int
    share_percent: Decimal


class NegativeReviewRecord(TypedDict):
    """A low-rating review that can be exposed as data evidence."""

    review_id: int
    rating: int
    review_text: str
    review_date: datetime


class OperationsTrendRecord(TypedDict):
    """Difference between current and previous refund-request rates."""

    direction: Literal["increased", "unchanged", "decreased"] | None
    rate_change_percentage_points: Decimal | None


class ProductOperationsRecord(TypedDict):
    """Raw, structured measurements for one controlled operations query."""

    product_id: int
    sku: str
    product_name: str
    timezone: str
    as_of_date: date
    window_days: int
    current_period: OperationPeriodRecord
    previous_period: OperationPeriodRecord
    trend: OperationsTrendRecord
    refund_reason_breakdown: list[RefundReasonRecord]
    negative_review_evidence: list[NegativeReviewRecord]


class OperationWindowBounds(TypedDict):
    """Timestamp boundaries used as bound SQL parameters."""

    current_start: datetime
    current_end_exclusive: datetime
    previous_start: datetime
    previous_end_exclusive: datetime


_PRODUCT_BY_SKU_QUERY = text(
    """
    SELECT product_id, sku, product_name
    FROM products
    WHERE sku = :sku;
    """
)


_PERIOD_STATS_QUERY = text(
    """
    WITH periods(period_key, start_at, end_at) AS (
        VALUES
            ('previous', :previous_start, :previous_end_exclusive),
            ('current', :current_start, :current_end_exclusive)
    )
    SELECT
        periods.period_key,
        COUNT(DISTINCT order_items.order_item_id) AS eligible_order_line_count,
        COUNT(DISTINCT order_items.order_item_id) FILTER (
            WHERE refunds.refund_id IS NOT NULL
        ) AS refund_request_line_count
    FROM periods
    LEFT JOIN orders
        ON orders.order_date >= periods.start_at
        AND orders.order_date < periods.end_at
        AND orders.order_status IN ('delivered', 'refunded')
    LEFT JOIN order_items
        ON order_items.order_id = orders.order_id
        AND order_items.product_id = :product_id
    LEFT JOIN refunds
        ON refunds.order_item_id = order_items.order_item_id
        AND refunds.requested_at >= periods.start_at
        AND refunds.requested_at < periods.end_at
    GROUP BY periods.period_key;
    """
)


_CURRENT_REFUND_REASONS_QUERY = text(
    """
    SELECT
        refunds.refund_reason AS reason,
        COUNT(refunds.refund_id) AS refund_record_count
    FROM refunds
    JOIN order_items
        ON order_items.order_item_id = refunds.order_item_id
    JOIN orders
        ON orders.order_id = order_items.order_id
    WHERE order_items.product_id = :product_id
        AND orders.order_status IN ('delivered', 'refunded')
        AND orders.order_date >= :current_start
        AND orders.order_date < :current_end_exclusive
        AND refunds.requested_at >= :current_start
        AND refunds.requested_at < :current_end_exclusive
    GROUP BY refunds.refund_reason
    ORDER BY refund_record_count DESC, reason ASC;
    """
)


_CURRENT_NEGATIVE_REVIEWS_QUERY = text(
    """
    SELECT
        reviews.review_id,
        reviews.rating,
        reviews.review_text,
        reviews.review_date
    FROM reviews
    JOIN order_items
        ON order_items.order_item_id = reviews.order_item_id
    WHERE order_items.product_id = :product_id
        AND reviews.rating <= 2
        AND reviews.review_date >= :current_start
        AND reviews.review_date < :current_end_exclusive
    ORDER BY reviews.rating ASC, reviews.review_date DESC, reviews.review_id ASC
    LIMIT 5;
    """
)


def build_operation_window_bounds(
    as_of_date: date,
    window_days: int,
) -> OperationWindowBounds:
    """Build two adjacent, left-closed/right-open business-time windows."""

    if window_days <= 0:
        raise ValueError("window_days must be greater than zero")

    timezone = ZoneInfo(BUSINESS_TIMEZONE)
    current_start_date = as_of_date - timedelta(days=window_days - 1)
    previous_start_date = as_of_date - timedelta(days=(2 * window_days) - 1)

    return OperationWindowBounds(
        current_start=datetime.combine(current_start_date, time.min, timezone),
        current_end_exclusive=datetime.combine(
            as_of_date + timedelta(days=1),
            time.min,
            timezone,
        ),
        previous_start=datetime.combine(previous_start_date, time.min, timezone),
        previous_end_exclusive=datetime.combine(
            current_start_date,
            time.min,
            timezone,
        ),
    )


def _percentage(numerator: int, denominator: int) -> Decimal | None:
    if denominator == 0:
        return None
    return (
        Decimal(numerator) * Decimal("100") / Decimal(denominator)
    ).quantize(_PERCENT_QUANTUM, rounding=ROUND_HALF_UP)


def _build_period_record(
    *,
    start_at: datetime,
    end_exclusive: datetime,
    eligible_count: int,
    refund_count: int,
) -> OperationPeriodRecord:
    return OperationPeriodRecord(
        start_date=start_at.date(),
        end_date=(end_exclusive - timedelta(days=1)).date(),
        eligible_order_line_count=eligible_count,
        refund_request_line_count=refund_count,
        refund_request_line_rate_percent=_percentage(refund_count, eligible_count),
    )


def _build_trend(
    previous_rate: Decimal | None,
    current_rate: Decimal | None,
) -> OperationsTrendRecord:
    if previous_rate is None or current_rate is None:
        return OperationsTrendRecord(
            direction=None,
            rate_change_percentage_points=None,
        )

    difference = (current_rate - previous_rate).quantize(_PERCENT_QUANTUM)
    if difference > 0:
        direction = "increased"
    elif difference < 0:
        direction = "decreased"
    else:
        direction = "unchanged"

    return OperationsTrendRecord(
        direction=direction,
        rate_change_percentage_points=difference,
    )


def fetch_product_operations(
    database_engine: Engine,
    *,
    sku: str,
    as_of_date: date,
    window_days: int = 30,
) -> ProductOperationsRecord | None:
    """Return controlled SQL measurements for one product and two windows.

    A missing SKU returns ``None``. Database errors intentionally propagate so
    the future Tool layer can normalize and classify dependency failures.
    """

    bounds = build_operation_window_bounds(as_of_date, window_days)

    with database_engine.connect() as connection:
        product = (
            connection.execute(_PRODUCT_BY_SKU_QUERY, {"sku": sku})
            .mappings()
            .one_or_none()
        )
        if product is None:
            return None

        product_id = int(product["product_id"])
        period_parameters = {
            "product_id": product_id,
            **bounds,
        }
        period_rows = (
            connection.execute(_PERIOD_STATS_QUERY, period_parameters)
            .mappings()
            .all()
        )
        period_counts = {
            str(row["period_key"]): (
                int(row["eligible_order_line_count"]),
                int(row["refund_request_line_count"]),
            )
            for row in period_rows
        }

        current_parameters = {
            "product_id": product_id,
            "current_start": bounds["current_start"],
            "current_end_exclusive": bounds["current_end_exclusive"],
        }
        reason_rows = (
            connection.execute(_CURRENT_REFUND_REASONS_QUERY, current_parameters)
            .mappings()
            .all()
        )
        review_rows = (
            connection.execute(_CURRENT_NEGATIVE_REVIEWS_QUERY, current_parameters)
            .mappings()
            .all()
        )

    previous_counts = period_counts.get("previous", (0, 0))
    current_counts = period_counts.get("current", (0, 0))
    previous_period = _build_period_record(
        start_at=bounds["previous_start"],
        end_exclusive=bounds["previous_end_exclusive"],
        eligible_count=previous_counts[0],
        refund_count=previous_counts[1],
    )
    current_period = _build_period_record(
        start_at=bounds["current_start"],
        end_exclusive=bounds["current_end_exclusive"],
        eligible_count=current_counts[0],
        refund_count=current_counts[1],
    )

    total_reason_records = sum(int(row["refund_record_count"]) for row in reason_rows)
    reason_breakdown = [
        RefundReasonRecord(
            reason=str(row["reason"]),
            refund_record_count=int(row["refund_record_count"]),
            share_percent=_percentage(
                int(row["refund_record_count"]),
                total_reason_records,
            )
            or Decimal("0.00"),
        )
        for row in reason_rows
    ]
    reviews = [
        NegativeReviewRecord(
            review_id=int(row["review_id"]),
            rating=int(row["rating"]),
            review_text=str(row["review_text"]),
            review_date=row["review_date"],
        )
        for row in review_rows
    ]

    return ProductOperationsRecord(
        product_id=product_id,
        sku=str(product["sku"]),
        product_name=str(product["product_name"]),
        timezone=BUSINESS_TIMEZONE,
        as_of_date=as_of_date,
        window_days=window_days,
        current_period=current_period,
        previous_period=previous_period,
        trend=_build_trend(
            previous_period["refund_request_line_rate_percent"],
            current_period["refund_request_line_rate_percent"],
        ),
        refund_reason_breakdown=reason_breakdown,
        negative_review_evidence=reviews,
    )
