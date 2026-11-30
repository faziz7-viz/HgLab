"""Closed browser contracts. Provider metadata and query text never enter audits."""
from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import Field, model_validator
from app.chunking.contracts import ExactModel

Hash = str
class EmbeddingConfig(ExactModel):
    model: Literal['text-embedding-3-small']
    dimensions: Literal[1536]
    metric: Literal['cosine']
    normalization_version: Literal['m05-input-v1']
    config_hash: str = Field(pattern=r'^[0-9a-f]{64}$')

class Usage(ExactModel):
    input_tokens: int = Field(default=0, ge=0)
    embedding_calls: int = Field(default=0, ge=0)
    cache_hits: int = Field(default=0, ge=0)
    estimated_embedding_usd: float = Field(default=0, ge=0, allow_inf_nan=False)
    reserved_embedding_usd: float = Field(default=0, ge=0, allow_inf_nan=False)
    cost_status: Literal['partial'] = 'partial'
    uncertain: bool = False
    read_units: float = Field(default=0, ge=0, allow_inf_nan=False)
    write_units: float = Field(default=0, ge=0, allow_inf_nan=False)

class Stage(ExactModel):
    id: UUID
    stage: Literal['validate_scope','normalize_query','embed','upsert','reconcile','retrieve_dense','finalize']
    status: Literal['running','succeeded','failed']
    started_at: datetime
    ended_at: datetime | None = None
    elapsed_ms: float = Field(default=0, ge=0, allow_inf_nan=False)
    counts: dict[str, int | float] = Field(default_factory=dict)
    @model_validator(mode='after')
    def safe_counts(self):
        import math
        if not set(self.counts) <= {'chunks','inputs','cache_hits','candidates','rejected','attempt','expected','actual'} or any(isinstance(v,bool) or not math.isfinite(v) or v<0 for v in self.counts.values()):
            raise ValueError('Invalid stage counts')
        return self

class Member(ExactModel):
    document_id: UUID
    version_id: UUID
    metadata_revision_id: UUID
    chunk_set_id: UUID
    title: str
    coverage: Literal['full_text','abstract_only']
    chunk_count: int = Field(ge=0)

class SourceOption(Member):
    embedding_input_tokens: int = Field(ge=0)
    max_tokens: int
    overlap_tokens: int
    created_at: datetime

class Price(ExactModel):
    version: str
    currency: Literal['USD'] = 'USD'
    input_per_million: float
    source_url: str
    checked_at: str
    total_status: Literal['partial'] = 'partial'

class Options(ExactModel):
    configured: dict[str,bool]
    config: EmbeddingConfig
    chunk_sets: list[SourceOption]
    next_cursor: None = None
    price: Price

class Snapshot(ExactModel):
    id: UUID
    status: Literal['indexing','dense_ready','failed','revoked']
    created_at: datetime
    config: EmbeddingConfig
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    members: list[Member]
    chunk_count: int = Field(ge=0, le=5000)
    attempt: int = Field(ge=0, le=3)
    max_attempts: Literal[3] = 3
    retryable: bool
    error_code: str | None
    usage: Usage
    events: list[Stage]
    trace_id: UUID
    trace_delivery_status: Literal['disabled','pending','submitted','failed']

class SnapshotInput(ExactModel):
    chunk_set_ids: list[UUID] = Field(min_length=1,max_length=20)
class RetryInput(ExactModel): pass
class SnapshotAccepted(ExactModel):
    snapshot: Snapshot
    reused: bool
    status_url: str
class SnapshotPage(ExactModel):
    items: list[Snapshot]
    next_cursor: None = None
class SearchInput(ExactModel):
    snapshot_id: UUID
    question: str = Field(min_length=1,max_length=2000)
class Candidate(ExactModel):
    rank: int = Field(ge=1,le=40)
    chunk_id: UUID
    document_id: UUID
    version_id: UUID
    chunk_set_id: UUID
    title: str
    source_url: str | None
    section_path: list[str]
    text: str
    token_count: int = Field(ge=0)
    coverage: Literal['full_text','abstract_only']
    quantitative_extraction_eligible: bool
    score: float = Field(ge=-1,le=1,allow_inf_nan=False)
class SearchResult(ExactModel):
    id: UUID
    snapshot_id: UUID
    created_at: datetime
    query_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    cached: bool
    results: list[Candidate]
    candidate_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    warnings: list[str]
    usage: Usage
    events: list[Stage]
    trace_id: UUID
    trace_delivery_status: Literal['disabled','pending','submitted','failed']
