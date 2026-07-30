from pathlib import Path

import pytest
from pydantic import ValidationError

from app.retrieval.policy_documents import (
    PolicyDocument,
    PolicySection,
    chunk_policy_document,
    load_policy_document,
)


POLICY_PATH = (
    Path(__file__).parents[1]
    / "data"
    / "policies"
    / "marketplace_after_sales_policy.json"
)


def test_load_and_chunk_policy_document() -> None:
    document = load_policy_document(POLICY_PATH)

    chunks = chunk_policy_document(document)

# assert 检查 document 和 chunks 的属性是否正确
    assert document.document_id == "marketplace-after-sales-v1"
    assert len(chunks) == 3
    assert chunks[0].chunk_id == (
        "marketplace-after-sales-v1#quality-defect"
    )
    assert chunks[0].section == "商品质量问题"
    assert chunks[0].source == "synthetic-portfolio-policy"


def test_policy_section_rejects_empty_content() -> None:
    with pytest.raises(ValidationError):
        PolicySection(
            section_id="quality-defect",
            heading="商品质量问题",
            content="",
        )


def test_chunk_policy_document_rejects_duplicate_section_ids() -> None:
    document = PolicyDocument(
        document_id="duplicate-section-example",
        title="重复章节示例",
        source="test",
        sections=[
            PolicySection(
                section_id="refund",
                heading="退款规则一",
                content="第一条退款规则。",
            ),
            PolicySection(
                section_id="refund",
                heading="退款规则二",
                content="第二条退款规则。",
            ),
        ],
    )

    with pytest.raises(
        ValueError,
        match="Policy section IDs must be unique",
    ):
        chunk_policy_document(document)
