"""Bounded public chunk API shapes; source strings retain exact whitespace."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .contracts import Chunk, ChunkConfig, ChunkSet


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class BuildInput(ResponseModel):
    version_id: UUID
    config: ChunkConfig = Field(default_factory=ChunkConfig)


class BuildResponse(ResponseModel):
    chunk_set: ChunkSet
    reused: bool


class ChunkSetPage(ResponseModel):
    items: list[ChunkSet] = Field(max_length=100)
    next_cursor: None = None


class ChunkListItem(ResponseModel):
    id: UUID
    ordinal: int = Field(ge=0)
    kind: Literal["text", "table", "caption"]
    section_path: list[str]
    table_id: str | None
    token_count: int = Field(ge=0)
    overlap_token_count: int = Field(ge=0)
    repeated_header_token_count: int = Field(ge=0)
    quantitative_extraction_eligible: bool
    warnings: list[str]


class ChunkPage(ResponseModel):
    items: list[ChunkListItem] = Field(max_length=100)
    next_cursor: str | None


class SourceExcerpt(ResponseModel):
    source_span_id: UUID
    source_start: int = Field(ge=0)
    source_end: int = Field(ge=0)
    artifact_start: int = Field(ge=0)
    artifact_end: int = Field(ge=0)
    text: str
    context_text: str
    context_start: int = Field(ge=0)
    source_length: int = Field(ge=0)
    kind: str
    paragraph_id: str | None
    page_label: str | None
    table_id: str | None
    section_path: list[str]


class ChunkDetail(ResponseModel):
    chunk: Chunk
    source_excerpts: list[SourceExcerpt]
