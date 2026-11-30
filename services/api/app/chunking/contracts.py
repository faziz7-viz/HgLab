"""Immutable snapshot payloads; all offsets are Unicode code points, end-exclusive."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExactModel(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True, str_strip_whitespace=False)


class ChunkConfig(ExactModel):
    max_tokens: int = Field(default=500, ge=100, le=1000, strict=True)
    overlap_tokens: int = Field(default=75, ge=0, le=200, strict=True)
    tokenizer: Literal['cl100k_base'] = 'cl100k_base'
    tokenizer_version: Literal['0.14.0'] = '0.14.0'
    splitter_version: Literal['m04-recursive-v1'] = 'm04-recursive-v1'
    boundary_policy: Literal['paragraph-sentence-word-character-v1'] = 'paragraph-sentence-word-character-v1'
    context_policy: Literal['title-section-v1'] = 'title-section-v1'
    table_policy: Literal['header-row-groups-v1'] = 'header-row-groups-v1'

    @model_validator(mode='after')
    def valid_overlap(self):
        if self.overlap_tokens >= self.max_tokens:
            raise ValueError('Overlap must be smaller than maximum chunk tokens')
        return self


class SpanMapping(ExactModel):
    source_span_id: UUID
    chunk_start: int = Field(ge=0)
    chunk_end: int = Field(ge=1)
    source_start: int = Field(ge=0)
    source_end: int = Field(ge=1)
    role: Literal['body', 'overlap', 'table_header', 'table_row']

    @model_validator(mode='after')
    def exact_length(self):
        if self.chunk_end <= self.chunk_start or self.source_end <= self.source_start or self.chunk_end - self.chunk_start != self.source_end - self.source_start:
            raise ValueError('Source and chunk mapping lengths must agree')
        return self


class GeneratedRange(ExactModel):
    chunk_start: int = Field(ge=0)
    chunk_end: int = Field(ge=1)
    kind: Literal['separator'] = 'separator'

    @model_validator(mode='after')
    def ordered(self):
        if self.chunk_end <= self.chunk_start:
            raise ValueError('Generated range must be nonempty')
        return self


class ExcludedSpan(ExactModel):
    source_span_id: UUID
    section_path: list[str]
    table_id: str | None = None
    reason: str


class Chunk(ExactModel):
    id: UUID
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    chunk_set_id: UUID
    ordinal: int = Field(ge=0)
    kind: Literal['text', 'table', 'caption']
    section_path: list[str]
    table_id: str | None = None
    text: str
    token_count: int = Field(ge=0, le=1000)
    overlap_token_count: int = Field(ge=0, le=200)
    repeated_header_token_count: int = Field(ge=0, le=200)
    text_hash: str
    embedding_input_hash: str
    config_hash: str
    parser_version: str
    splitter_version: str
    embedding_input: str
    embedding_input_token_count: int = Field(ge=0, le=8191)
    span_mappings: list[SpanMapping]
    generated_ranges: list[GeneratedRange]
    quantitative_extraction_eligible: bool
    warnings: list[str]


class ChunkSet(ExactModel):
    id: UUID
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    parsed_artifact_hash: str
    config: ChunkConfig
    config_hash: str
    parser_version: str
    created_at: datetime
    chunk_count: int = Field(ge=0, le=5000)
    total_text_tokens: int = Field(ge=0)
    total_embedding_input_tokens: int = Field(ge=0)
    # Includes narrative overlap and repeated table headers; each chunk exposes
    # these separately. Counts are measurements, not additive unique-token math.
    total_overlap_tokens: int = Field(ge=0)
    exclusions: list[ExcludedSpan]
    warnings: list[str]
    coverage: Literal['full_text', 'abstract_only']
    indexing_status: Literal['not_started'] = 'not_started'
