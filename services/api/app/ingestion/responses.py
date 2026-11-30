from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field
from .contracts import Coverage, CurrentMetadata, ParsedSpan, Rights, SourceMetadata, Supplement


class LookupPreview(BaseModel):
    lookup_id: UUID
    input_url: str
    metadata: SourceMetadata
    rights: Rights
    source_url: str | None
    availability: Literal["full_text_candidate", "citation_only", "rights_review"]
    checked_at: datetime
    expires_at: datetime
    provider_url: str
    warnings: list[str]


class Accepted(BaseModel):
    document_id: UUID
    job_id: UUID
    status: str
    status_url: str
    reused_request: bool = False


class CorrectionReceipt(BaseModel):
    document_id: UUID
    previous_metadata_revision_id: UUID
    metadata_revision_id: UUID


class DocumentSummary(BaseModel):
    id: UUID
    workspace_id: UUID
    metadata: CurrentMetadata
    identity_status: Literal["verified","unverified","needs_review"]
    state: Literal["received","parsed","needs_review","quarantined","failed"]
    warnings: list[str]
    created_at: datetime
    indexing_status: Literal["not_started","sync_pending","indexed","failed"]
    last_indexed_version_id: UUID | None = None
    latest_version_access_level: Coverage | None = None
    latest_version_id: UUID | None
    latest_job_id: UUID | None = None
    metadata_revision_id: UUID | None


class RightsProvenance(BaseModel):
    asserted: Rights
    observed_license_label: str | None = Field(default=None, max_length=2000)
    observed_license_url: str | None = Field(default=None, max_length=2000)
    status: Literal["recorded", "review_required"]


class Provenance(BaseModel):
    lookup: LookupPreview | None = None
    submitted: SourceMetadata
    extracted: SourceMetadata
    conflicts: list[str]
    rights: RightsProvenance | None = None


class Version(BaseModel):
    id: UUID
    workspace_id: UUID
    document_id: UUID
    content_hash: str
    artifact_uri: str
    acquired_at: datetime
    source_url: str | None
    access_level: Coverage
    rights: Rights
    rights_status: Literal["recorded","review_required"]
    parser_version: str
    parse_status: str
    warnings: list[str]
    supplements: list[Supplement]
    metadata_revision_id: UUID
    metadata: SourceMetadata
    metadata_provenance: Provenance
    parsed_artifact_hash: str | None
    raw_text_hash: str | None
    normalized_artifact_hash: str | None = None


class DocumentDetail(BaseModel):
    document: DocumentSummary
    versions: list[Version]


class DocumentPage(BaseModel):
    items: list[DocumentSummary]
    next_cursor: str | None


class SourceSpan(ParsedSpan):
    id: UUID
    workspace_id: UUID
    document_version_id: UUID
    parsed_artifact_hash: str


class SpanPage(BaseModel):
    items: list[SourceSpan]
    next_cursor: str | None


class JobEvent(BaseModel):
    id: UUID
    stage: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    elapsed_ms: int | None
    error_code: str | None


class Job(BaseModel):
    id: UUID
    document_id: UUID
    status: Literal["received","running","succeeded","needs_review","quarantined","failed"]
    stage: str
    attempt: int = Field(ge=0,le=3)
    max_attempts: Literal[3]
    retryable: bool
    error_code: str | None
    error_message: str | None
    trace_id: UUID
    trace_delivery_status: Literal["disabled","pending","submitted","failed"]
    duplicate: bool
    version_id: UUID | None
    events: list[JobEvent]
