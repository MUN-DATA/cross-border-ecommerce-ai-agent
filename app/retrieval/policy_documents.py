from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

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
    sections: list[PolicySection] = Field(min_length=1)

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


def load_policy_document(path: Path) -> PolicyDocument:
    """Load and validate one cleaned JSON policy document."""

# 先从磁盘读取json文件，然后使用pydantic的model_validate_json方法进行验证和转换
    return PolicyDocument.model_validate_json(path.read_text(encoding="utf-8"))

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
        )
        for section in document.sections
    ]
