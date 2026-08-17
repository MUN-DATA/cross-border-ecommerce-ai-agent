from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.retrieval.policy_documents import (
    PolicyDocument,
    PolicySection,
    chunk_policy_document,
    load_policy_documents,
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
    assert chunks[0].platform == "synthetic-marketplace"
    assert chunks[0].policy_version == "1.0"
    assert chunks[0].effective_from == date(2026, 1, 1)
    assert chunks[0].effective_to is None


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
        platform="test-marketplace",
        policy_version="1.0",
        effective_from=date(2026, 1, 1),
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


def test_policy_document_rejects_reversed_effective_period() -> None:
    with pytest.raises(ValidationError, match="effective_to"):
        PolicyDocument(
            document_id="invalid-period",
            title="失效日期错误示例",
            source="test",
            platform="test-marketplace",
            policy_version="1.0",
            effective_from=date(2026, 2, 1),
            effective_to=date(2026, 1, 31),
            sections=[
                PolicySection(
                    section_id="refund",
                    heading="退款",
                    content="符合条件时可以退款。",
                )
            ],
        )


def test_load_policy_documents_rejects_duplicate_document_ids(
    tmp_path: Path,
) -> None:
    policy_json = POLICY_PATH.read_text(encoding="utf-8")
    (tmp_path / "first.json").write_text(policy_json, encoding="utf-8")
    (tmp_path / "second.json").write_text(policy_json, encoding="utf-8")

    with pytest.raises(ValueError, match="document IDs must be unique"):
        load_policy_documents(tmp_path)


def test_load_policy_documents_rejects_empty_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least one JSON"):
        load_policy_documents(tmp_path)
