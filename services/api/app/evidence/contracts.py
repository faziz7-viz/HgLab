"""Closed M08 public wire contracts."""
from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import Field, model_validator
from app.chunking.contracts import ExactModel

class DraftInput(ExactModel):
    context_id: UUID
    question: str = Field(min_length=1, max_length=2000)

class MissingText(ExactModel):
    status: Literal['known','not_reported','not_extracted','not_applicable']
    value: str | None = Field(max_length=2000)
    @model_validator(mode='after')
    def valid_value(self):
        if (self.status == 'known') != (self.value is not None and bool(self.value.strip())):
            raise ValueError('Invalid missing text')
        return self

class Measure(ExactModel):
    name: str = Field(min_length=1,max_length=2000)
    source_value: str = Field(min_length=1,max_length=2000)
    unit: MissingText

class Evidence(ExactModel):
    id: UUID
    claim_text: str = Field(min_length=1,max_length=2000)
    source_span_ids: list[UUID] = Field(max_length=24)
    chunk_ids: list[UUID] = Field(max_length=8)
    gene_variant: MissingText
    phenotype: MissingText
    population: MissingText
    study_id: None
    analysis_ids: list[UUID] = Field(max_length=0)
    source_coverage: Literal['full_text','abstract_only','identifier_only']
    reported_measures: list[Measure] = Field(max_length=20)
    limitations: list[str] = Field(max_length=20)
    extraction_status: Literal['extracted','unresolved']

class Claim(ExactModel):
    id: UUID
    revision: int = Field(ge=1,strict=True)
    claim_text: str = Field(min_length=1,max_length=2000)
    evidence_ids: list[UUID] = Field(max_length=8)
    citation_ids: list[UUID] = Field(max_length=24)
    verification_status: Literal['supported','unresolved']
    checks: list[str] = Field(max_length=20)
    limitations: list[str] = Field(max_length=20)
    count_summary_ids: list[UUID] = Field(max_length=0)

class Citation(ExactModel):
    id: UUID
    claim_id: UUID
    claim_revision: int = Field(ge=1,strict=True)
    document_id: UUID
    version_id: UUID
    metadata_revision_id: UUID
    chunk_id: UUID
    source_span_id: UUID
    source_start: int = Field(ge=0,strict=True)
    source_end: int = Field(ge=1,strict=True)
    quote: str = Field(min_length=1,max_length=10000)
    title: str | None = Field(max_length=2000)
    doi: str | None = Field(max_length=2000)
    canonical_url: str | None = Field(max_length=2000)
    coverage: Literal['full_text','abstract_only','identifier_only']
    identity_check: Literal['passed','failed']
    location_check: Literal['passed','failed']
    numeric_check: Literal['passed','failed','not_applicable']
    support_check: Literal['supported','unsupported','unknown']
    rationale: str = Field(max_length=2000)
    checked_at: datetime
    checker_version: str = Field(min_length=1,max_length=100)
    @model_validator(mode='after')
    def valid_offsets(self):
        if self.source_end <= self.source_start: raise ValueError('Invalid offsets')
        return self

class Conflict(ExactModel):
    claim_ids: list[UUID] = Field(max_length=8)
    summary: str = Field(max_length=2000)

class Usage(ExactModel):
    generation_calls: int = Field(ge=0,le=5,strict=True)
    input_tokens: int = Field(ge=0,strict=True)
    output_tokens: int = Field(ge=0,strict=True)
    estimated_generation_usd: float = Field(ge=0,allow_inf_nan=False)
    reserved_generation_usd: float = Field(ge=0,allow_inf_nan=False)
    uncertain: bool
    cost_status: Literal['partial']

class Stage(ExactModel):
    stage: Literal['validate_scope','extract_evidence','draft_answer','verify_citations','repair','recheck','finalize']
    started_at: datetime
    ended_at: datetime | None
    status: Literal['running','succeeded','failed','skipped']

class DraftResult(ExactModel):
    id: UUID
    context_id: UUID
    search_id: UUID
    snapshot_id: UUID
    query_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    configuration_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    created_at: datetime
    finished_at: datetime | None
    status: Literal['queued','running','completed','failed']
    answer_status: Literal['draft','supported','partial','insufficient']
    model: Literal['gpt-5.4-mini-2026-03-17']
    revision: int = Field(ge=1,strict=True)
    cached: bool
    warnings: list[str] = Field(max_length=20)
    limitations: list[str] = Field(max_length=20)
    unanswered_questions: list[str] = Field(max_length=20)
    conflicts: list[Conflict] = Field(max_length=20)
    evidence: list[Evidence] = Field(max_length=8)
    claims: list[Claim] = Field(max_length=8)
    citations: list[Citation] = Field(max_length=24)
    usage: Usage
    stages: list[Stage] = Field(max_length=20)
    trace_id: UUID
    trace_delivery_status: Literal['disabled','pending','submitted','failed']
