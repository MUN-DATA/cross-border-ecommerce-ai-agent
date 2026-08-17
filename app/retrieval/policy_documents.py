from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

# 政策文档中的一个章节
class PolicySection(BaseModel):
    """One independently citable section in a policy document."""

    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=1)
    heading: str = Field(min_length=1)
    content: str = Field(min_length=1)

# 一整份经过清洗和结构化的政策文档
class PolicyDocument(BaseModel):
    """A cleaned policy document before retrieval indexing."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    source: str = Field(min_length=1)
    platform: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    effective_from: date
    effective_to: date | None = None
    sections: list[PolicySection] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_effective_period(self) -> "PolicyDocument":
        if (
            self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValueError("effective_to must not precede effective_from")
        return self

# 真正准备进入检索索引的最小文本单元
class PolicyChunk(BaseModel):
    """The smallest policy unit returned by the future retriever."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    document_id: str
    title: str
    section: str
    content: str
    source: str
    platform: str
    policy_version: str
    effective_from: date
    effective_to: date | None = None

    def is_effective_on(self, as_of_date: date) -> bool:
        return self.effective_from <= as_of_date and (
            self.effective_to is None or as_of_date <= self.effective_to
        )


def load_policy_document(path: Path) -> PolicyDocument:
    """Load and validate one cleaned JSON policy document."""

# 先从磁盘读取json文件，然后使用pydantic的model_validate_json方法进行验证和转换
    return PolicyDocument.model_validate_json(path.read_text(encoding="utf-8"))


def load_policy_documents(path: Path) -> list[PolicyDocument]:
    """Load one policy JSON file or every policy JSON in one directory."""

    policy_paths = sorted(path.glob("*.json")) if path.is_dir() else [path]
    if not policy_paths:
        raise ValueError("Policy corpus must contain at least one JSON document.")

    documents = [load_policy_document(policy_path) for policy_path in policy_paths]
    document_ids = [document.document_id for document in documents]
    if len(document_ids) != len(set(document_ids)):
        raise ValueError("Policy document IDs must be unique within one corpus.")
    return documents

# 把一份PolucyDocument转换成多个PolicyChunk
def chunk_policy_document(document: PolicyDocument) -> list[PolicyChunk]:
    """Turn each short policy section into one stable, citable chunk."""

# 先获取所有章节的section_id，然后检查是否存在重复的section_id，set会消除重复值。
    section_ids = [section.section_id for section in document.sections]
    if len(section_ids) != len(set(section_ids)):
        raise ValueError("Policy section IDs must be unique within one document.")

# 遍历所有章节，为每个章节创建一个PolicyChunk
    return [
        PolicyChunk(
            chunk_id=f"{document.document_id}#{section.section_id}",
            document_id=document.document_id,
            title=document.title,
            section=section.heading,
            content=section.content,
            source=document.source,
            platform=document.platform,
            policy_version=document.policy_version,
            effective_from=document.effective_from,
            effective_to=document.effective_to,
        )
        for section in document.sections
    ]


def chunk_policy_documents(
    documents: list[PolicyDocument],
) -> list[PolicyChunk]:
    """Chunk a validated policy corpus and reject global ID collisions."""

    if not documents:
        raise ValueError("At least one policy document is required.")

    chunks = [
        chunk
        for document in documents
        for chunk in chunk_policy_document(document)
    ]
    chunk_ids = [chunk.chunk_id for chunk in chunks]
    if len(chunk_ids) != len(set(chunk_ids)):
        raise ValueError("Policy chunk IDs must be unique within one corpus.")
    return chunks
