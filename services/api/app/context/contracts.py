from datetime import datetime, timezone
from typing import Literal
from uuid import UUID
from pydantic import Field, field_validator
from app.chunking.contracts import ExactModel
from app.retrieval.hybrid_contracts import HybridCandidate

class ContextInput(ExactModel):
    search_id: UUID
    question: str = Field(min_length=1, max_length=2000)

class ContextCandidate(ExactModel):
    candidate: HybridCandidate
    rerank_rank: int | None = Field(ge=1, le=10, strict=True)
    rerank_score: float | None = Field(allow_inf_nan=False)
    included: bool
    exclusion_reason: Literal['document_limit', 'token_budget', 'chunk_limit', 'not_in_rerank_top_n'] | None

class ContextUsage(ExactModel):
    rerank_calls: int = Field(ge=0, le=1, strict=True)
    rerank_units: int | None = Field(ge=0, strict=True)
    estimated_rerank_usd: float = Field(ge=0, allow_inf_nan=False)
    reserved_rerank_usd: float = Field(ge=0, allow_inf_nan=False)
    uncertain: bool
    cost_status: Literal['partial'] = 'partial'

class ContextResult(ExactModel):
    id: UUID
    search_id: UUID
    snapshot_id: UUID
    query_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    created_at: datetime
    cached: bool
    mode: Literal['reranked', 'fused_fallback', 'empty']
    model: Literal['bge-reranker-v2-m3']
    warnings: list[str]
    candidates: list[ContextCandidate] = Field(max_length=30)
    context_chunk_ids: list[UUID] = Field(max_length=8)
    context_tokens: int = Field(ge=0, le=6000)
    usage: ContextUsage
    trace_id: UUID
    trace_delivery_status: Literal['disabled', 'pending', 'submitted', 'failed']

    @field_validator('created_at')
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('A timezone-aware timestamp is required')
        return value.astimezone(timezone.utc)
