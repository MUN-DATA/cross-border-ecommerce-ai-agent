from contextlib import AbstractContextManager
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.sql.elements import TextClause

from app.repositories.product_operations import (
    _build_trend,
    _percentage,
    build_operation_window_bounds,
    fetch_product_operations,
)


class FakeMappings:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def one_or_none(self) -> dict[str, Any] | None:
        if len(self._rows) > 1:
            raise AssertionError("one_or_none received more than one row")
        return self._rows[0] if self._rows else None

    def all(self) -> list[dict[str, Any]]:
        return self._rows


class FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> FakeMappings:
        return FakeMappings(self._rows)


class RecordingConnection:
    def __init__(self, result_rows: list[list[dict[str, Any]]]) -> None:
        self._result_rows = result_rows
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def execute(
        self,
        statement: TextClause,
        parameters: dict[str, Any],
    ) -> FakeResult:
        self.calls.append((statement.text, parameters))
        if not self._result_rows:
            raise AssertionError("repository executed more queries than expected")
        return FakeResult(self._result_rows.pop(0))


class FakeConnectionContext(AbstractContextManager[RecordingConnection]):
    def __init__(self, connection: RecordingConnection) -> None:
        self._connection = connection

    def __enter__(self) -> RecordingConnection:
        return self._connection

    def __exit__(
        self,
        exc_type: object,
        exc_value: object,
        traceback: object,
    ) -> None:
        return None


class RecordingEngine:
    def __init__(self, result_rows: list[list[dict[str, Any]]]) -> None:
        self.connection = RecordingConnection(result_rows)
        self.connect_count = 0

    def connect(self) -> FakeConnectionContext:
        self.connect_count += 1
        return FakeConnectionContext(self.connection)


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [
        (1, 10, Decimal("10.00")),
        (4, 10, Decimal("40.00")),
        (0, 10, Decimal("0.00")),
        (0, 0, None),
    ],
)
def test_percentage_uses_exact_decimal_business_values(
    numerator: int,
    denominator: int,
    expected: Decimal | None,
) -> None:
    assert _percentage(numerator, denominator) == expected


@pytest.mark.parametrize(
    ("previous", "current", "direction", "change"),
    [
        ("10.00", "40.00", "increased", "30.00"),
        ("40.00", "10.00", "decreased", "-30.00"),
        ("20.00", "20.00", "unchanged", "0.00"),
    ],
)
def test_build_trend_classifies_representative_directions(
    previous: str,
    current: str,
    direction: str,
    change: str,
) -> None:
    assert _build_trend(Decimal(previous), Decimal(current)) == {
        "direction": direction,
        "rate_change_percentage_points": Decimal(change),
    }


def test_build_operation_window_bounds_uses_two_complete_business_windows() -> None:
    bounds = build_operation_window_bounds(date(2026, 8, 14), 30)

    assert bounds["previous_start"].isoformat() == "2026-06-16T00:00:00+08:00"
    assert bounds["previous_end_exclusive"].isoformat() == (
        "2026-07-16T00:00:00+08:00"
    )
    assert bounds["current_start"].isoformat() == "2026-07-16T00:00:00+08:00"
    assert bounds["current_end_exclusive"].isoformat() == (
        "2026-08-15T00:00:00+08:00"
    )


def test_fetch_product_operations_rejects_invalid_window_before_database() -> None:
    engine = RecordingEngine([])

    with pytest.raises(ValueError, match="greater than zero"):
        fetch_product_operations(
            engine,  # type: ignore[arg-type]
            sku="SKU-001",
            as_of_date=date(2026, 8, 14),
            window_days=0,
        )

    assert engine.connect_count == 0


def test_fetch_product_operations_returns_none_for_unknown_sku() -> None:
    engine = RecordingEngine([[]])

    result = fetch_product_operations(
        engine,  # type: ignore[arg-type]
        sku="SKU-999",
        as_of_date=date(2026, 8, 14),
    )

    assert result is None
    assert len(engine.connection.calls) == 1
    sql, parameters = engine.connection.calls[0]
    assert "WHERE sku = :sku" in sql
    assert "SKU-999" not in sql
    assert parameters == {"sku": "SKU-999"}


def test_fetch_product_operations_builds_verified_truth_record() -> None:
    current_review_time = datetime.fromisoformat("2026-08-05T12:00:00+08:00")
    engine = RecordingEngine(
        [
            [
                {
                    "product_id": 1,
                    "sku": "SKU-001",
                    "product_name": "无线蓝牙耳机",
                }
            ],
            [
                {
                    "period_key": "previous",
                    "eligible_order_line_count": 10,
                    "refund_request_line_count": 1,
                },
                {
                    "period_key": "current",
                    "eligible_order_line_count": 10,
                    "refund_request_line_count": 4,
                },
            ],
            [
                {
                    "reason": "audio_dropout",
                    "refund_record_count": 3,
                },
                {
                    "reason": "battery_failure",
                    "refund_record_count": 1,
                },
            ],
            [
                {
                    "review_id": 10,
                    "rating": 1,
                    "review_text": "续航明显不足，充满电后很快就没电。",
                    "review_date": current_review_time,
                }
            ],
        ]
    )

    result = fetch_product_operations(
        engine,  # type: ignore[arg-type]
        sku="SKU-001",
        as_of_date=date(2026, 8, 14),
    )

    assert result is not None
    assert result["previous_period"] == {
        "start_date": date(2026, 6, 16),
        "end_date": date(2026, 7, 15),
        "eligible_order_line_count": 10,
        "refund_request_line_count": 1,
        "refund_request_line_rate_percent": Decimal("10.00"),
    }
    assert result["current_period"] == {
        "start_date": date(2026, 7, 16),
        "end_date": date(2026, 8, 14),
        "eligible_order_line_count": 10,
        "refund_request_line_count": 4,
        "refund_request_line_rate_percent": Decimal("40.00"),
    }
    assert result["trend"] == {
        "direction": "increased",
        "rate_change_percentage_points": Decimal("30.00"),
    }
    assert result["refund_reason_breakdown"] == [
        {
            "reason": "audio_dropout",
            "refund_record_count": 3,
            "share_percent": Decimal("75.00"),
        },
        {
            "reason": "battery_failure",
            "refund_record_count": 1,
            "share_percent": Decimal("25.00"),
        },
    ]
    assert result["negative_review_evidence"][0]["review_id"] == 10

    assert len(engine.connection.calls) == 4
    period_sql, period_parameters = engine.connection.calls[1]
    assert "order_status IN ('delivered', 'refunded')" in period_sql
    assert ":product_id" in period_sql
    assert period_parameters["product_id"] == 1
    assert period_parameters["current_start"].isoformat() == (
        "2026-07-16T00:00:00+08:00"
    )


def test_fetch_product_operations_marks_zero_denominator_as_unavailable_rate() -> None:
    engine = RecordingEngine(
        [
            [{"product_id": 6, "sku": "SKU-006", "product_name": "测试商品"}],
            [
                {
                    "period_key": "previous",
                    "eligible_order_line_count": 0,
                    "refund_request_line_count": 0,
                },
                {
                    "period_key": "current",
                    "eligible_order_line_count": 2,
                    "refund_request_line_count": 1,
                },
            ],
            [],
            [],
        ]
    )

    result = fetch_product_operations(
        engine,  # type: ignore[arg-type]
        sku="SKU-006",
        as_of_date=date(2026, 8, 14),
    )

    assert result is not None
    assert result["previous_period"]["refund_request_line_rate_percent"] is None
    assert result["current_period"]["refund_request_line_rate_percent"] == Decimal(
        "50.00"
    )
    assert result["trend"] == {
        "direction": None,
        "rate_change_percentage_points": None,
    }
