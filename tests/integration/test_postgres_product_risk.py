"""Real PostgreSQL integration tests for the controlled product-risk tool."""

import os

import pytest

# 先检测是否为1，如果不是1，则跳过测试
if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
    pytest.skip(
        "Set RUN_POSTGRES_INTEGRATION=1 to run real PostgreSQL tests.",
        allow_module_level=True,
    )


from app.database import engine  # noqa: E402
from app.tools.product_risk import ProductRiskTool  # noqa: E402
from app.tools.registry import ToolRegistry  # noqa: E402

# 在每个测试开始之前，帮测试准备好需要使用的对象。
@pytest.fixture
def real_registry() -> ToolRegistry:
    """Build a registry whose product-risk tool uses the real database engine."""

# 测试会创建一个Tool Registry，将使用真实数据库引擎的ProductRiskTool注册进去，然后通过工具名称调用它
    registry = ToolRegistry()
    registry.register(ProductRiskTool(engine))
    return registry


def test_registry_invokes_product_risk_against_postgres(
    real_registry: ToolRegistry,
) -> None:
    """Verify the complete read-only Registry-to-PostgreSQL success path."""

    result = real_registry.invoke(
        "get_product_risk",
        {"product_id": 2},
    )

    assert result.status == "success"
    assert result.data is not None
    assert result.data.product_id == 2
    assert result.data.sku == "SKU-002"


def test_registry_returns_not_found_against_postgres(
    real_registry: ToolRegistry,
) -> None:
    """Verify that a missing real database row becomes a business result."""

    result = real_registry.invoke(
        "get_product_risk",
        {"product_id": 999999},
    )

    assert result.status == "not_found"
    assert result.data is None
    assert result.error_code == "product_not_found"
    assert result.retryable is False
