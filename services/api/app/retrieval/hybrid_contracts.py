"""Closed M06 browser and durable result contracts."""
import math
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.chunking.contracts import ExactModel
from .filters import FilterSpec
from .responses import EmbeddingConfig, Member, Usage, Candidate, Snapshot


class Parameters(ExactModel):
    dense_top_k: int = Field(default=40, ge=1, le=40, strict=True)
    lexical_top_k: int = Field(default=40, ge=1, le=40, strict=True)
    fused_top_k: int = Field(default=80, ge=1, le=80, strict=True)
    rrf_k: int = Field(default=60, ge=1, le=200, strict=True)


class HybridStage(ExactModel):
    id: UUID
    stage: Literal['validate_scope', 'normalize_query', 'embed', 'upsert', 'reconcile', 'retrieve_dense', 'finalize',
                   'index_lexical', 'reconcile_dense', 'reconcile_lexical', 'retrieve_lexical', 'fuse']
    status: Literal['running', 'succeeded', 'failed']
    started_at: datetime
    ended_at: datetime | None = None
    elapsed_ms: float = Field(default=0, ge=0, allow_inf_nan=False)
    counts: dict[str, int | float] = Field(default_factory=dict)

    @field_validator('started_at', 'ended_at')
    @classmethod
    def normalize_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('A timezone-aware timestamp is required')
        return value.astimezone(timezone.utc)

    @model_validator(mode='after')
    def safe_counts(self):
        allowed = {'chunks', 'inputs', 'cache_hits', 'candidates', 'rejected', 'attempt', 'expected', 'actual',
                   'eligible', 'excluded_unknown', 'dense_candidates', 'lexical_candidates', 'fused_candidates'}
        if not set(self.counts) <= allowed or any(isinstance(value, bool) or not math.isfinite(value) or value < 0 for value in self.counts.values()):
            raise ValueError('Invalid stage counts')
        return self


class LexicalConfig(ExactModel):
    version: Literal['m06-lexical-v1']
    english_config: Literal['english']
    identifier_config: Literal['simple']
    ranking: Literal['ts_rank_cd+exact-identifiers']


class Options(ExactModel):
    dense_snapshots: list[Snapshot]
    defaults: Parameters
    lexical_config: LexicalConfig
    unavailable_metadata: list[Literal['human_status', 'target_ids', 'phenotype_ids', 'ancestries', 'variant_ids', 'study_types']]


class HybridSnapshot(ExactModel):
    id: UUID
    dense_snapshot_id: UUID
    status: Literal['indexing', 'ready', 'failed', 'revoked']
    created_at: datetime
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    lexical_config_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    config: EmbeddingConfig
    members: list[Member]
    chunk_count: int = Field(ge=0, le=5000)
    attempt: int = Field(ge=0, le=3)
    max_attempts: Literal[3] = 3
    retryable: bool
    error_code: str | None
    usage: Usage
    events: list[HybridStage]
    trace_id: UUID
    trace_delivery_status: Literal['disabled', 'pending', 'submitted', 'failed']


class SnapshotInput(ExactModel):
    dense_snapshot_id: UUID


class SnapshotAccepted(ExactModel):
    snapshot: HybridSnapshot
    reused: bool
    status_url: str


class SnapshotPage(ExactModel):
    items: list[HybridSnapshot]
    next_cursor: None = None


class SearchInput(ExactModel):
    snapshot_id: UUID
    question: str = Field(min_length=1, max_length=2000)
    filters: FilterSpec
    parameters: Parameters


class BranchHit(ExactModel):
    chunk_id: UUID
    rank: int = Field(ge=1, le=40, strict=True)
    score: float = Field(allow_inf_nan=False)
    exact_match_count: int = Field(ge=0, le=32, strict=True)


class Branch(ExactModel):
    status: Literal['succeeded', 'skipped_empty_scope']
    hits: list[BranchHit] = Field(max_length=40)

    @model_validator(mode='after')
    def valid_ranks(self):
        if [hit.rank for hit in self.hits] != list(range(1, len(self.hits) + 1)) or len({hit.chunk_id for hit in self.hits}) != len(self.hits):
            raise ValueError('Invalid branch ranks')
        if self.status == 'skipped_empty_scope' and self.hits:
            raise ValueError('Invalid skipped branch')
        return self


class Branches(ExactModel):
    dense: Branch
    lexical: Branch

    @model_validator(mode='after')
    def valid_scores(self):
        if any(not -1 <= hit.score <= 1 or hit.exact_match_count != 0 for hit in self.dense.hits):
            raise ValueError('Invalid dense score')
        if any(hit.score < 0 for hit in self.lexical.hits):
            raise ValueError('Invalid lexical score')
        return self


class HybridCandidate(Candidate):
    rank: int = Field(ge=1, le=80, strict=True)
    score: float = Field(gt=0, le=1, allow_inf_nan=False)
    dense_rank: int | None = Field(ge=1, le=40, strict=True)
    lexical_rank: int | None = Field(ge=1, le=40, strict=True)
    dense_score: float | None = Field(ge=-1, le=1, allow_inf_nan=False)
    lexical_score: float | None = Field(ge=0, allow_inf_nan=False)


class Counts(ExactModel):
    total_documents: int = Field(ge=0)
    total_chunks: int = Field(ge=0)
    eligible_documents: int = Field(ge=0)
    eligible_chunks: int = Field(ge=0)
    excluded_unknown_documents: int = Field(ge=0)
    excluded_unknown_chunks: int = Field(ge=0)


class HybridSearchResult(ExactModel):
    id: UUID
    snapshot_id: UUID
    created_at: datetime
    query_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    filters: FilterSpec
    parameters: Parameters
    cached: bool
    retrieval_mode: Literal['hybrid']
    branches: Branches
    results: list[HybridCandidate] = Field(max_length=80)
    scope_counts: Counts
    candidate_count: int = Field(ge=0, le=80)
    rejected_count: int = Field(ge=0)
    warnings: list[str]
    usage: Usage
    events: list[HybridStage]
    trace_id: UUID
    trace_delivery_status: Literal['disabled', 'pending', 'submitted', 'failed']

    @field_validator('created_at')
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('A timezone-aware timestamp is required')
        return value.astimezone(timezone.utc)
