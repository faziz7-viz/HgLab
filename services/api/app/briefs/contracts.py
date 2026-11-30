"""Closed M12 inputs and public responses; scientific content is server-bound."""
from datetime import datetime, timezone
from typing import Annotated, Literal
import unicodedata
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, AfterValidator, ConfigDict, Field, model_validator
from app.external_context.contracts import ENRICHED, ExternalContext, ProfileId
from app.evidence.contracts import Citation
from app.ingestion.contracts import reject_secrets
from app.retrieval.filters import FilterSpec

MAX_WIRE_BYTES=3_000_000
POLICY_VERSION='m12-exact-supported-v1'
SECTION_IDS=('question_scope','concise_answer','supporting_evidence','conflicting_limiting_evidence',
             'overlap_counting_limits','unresolved_questions','references','method_provenance')
ERROR_CODES=('INVALID_REQUEST','REQUEST_TOO_LARGE','INVALID_ORIGIN','NOT_FOUND','IDEMPOTENCY_CONFLICT',
             'REVISION_CONFLICT','BRIEF_LIMIT_REACHED','RUN_UNAVAILABLE','PARTIAL_ACK_REQUIRED',
             'SOURCE_UNAVAILABLE','ILLUSTRATIVE_NOT_ALLOWED','VERIFICATION_REQUIRED','REVIEW_NOT_ALLOWED',
             'CONTENT_UNAVAILABLE','INTEGRITY_FAILED','DATABASE_UNAVAILABLE','OPERATION_TIMEOUT','INTERNAL_ERROR','OPERATION_RETIRED')
ISSUE_CODES=('NO_SUPPORTED_CLAIMS','CLAIM_TEXT_CHANGED','CLAIM_NOT_SUPPORTED','UNVERIFIED_NOTES',
             'UNVERIFIED_RUN_CONTEXT','SOURCE_UNAVAILABLE','COUNT_VERIFICATION_FAILED','PROVENANCE_INCOMPLETE','ILLUSTRATIVE_NOT_ALLOWED')


def canonical_id(value):
    if not isinstance(value,(str,UUID)) or str(UUID(str(value)))!=str(value):
        raise ValueError('Noncanonical identity')
    return value


def utc_time(value):
    if value.tzinfo is None or value.utcoffset().total_seconds()!=0:
        raise ValueError('UTC timestamp required')
    return value


def safe_text(value):
    reject_secrets(value)
    if any(unicodedata.category(char).startswith('C') and char not in '\n\r\t' for char in value):
        raise ValueError('Control characters are not accepted')
    return value

Id=Annotated[UUID,BeforeValidator(canonical_id)]
Stamp=Annotated[datetime,AfterValidator(utc_time)]
Hash=Annotated[str,Field(pattern=r'^[0-9a-f]{64}$',strict=True)]
Text=Annotated[str,Field(min_length=1,max_length=2000,strict=True),AfterValidator(safe_text)]
Notes=Annotated[str,Field(max_length=4000,strict=True),AfterValidator(safe_text)]
IdList=Annotated[list[Id],Field(max_length=24)]


class Closed(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,hide_input_in_errors=True)


class ClaimText(Closed):
    claim_id:Id
    text:Text
    @model_validator(mode='after')
    def nonempty(self):
        if not self.text.strip():raise ValueError('Empty claim')
        return self


class Content(Closed):
    claims:list[ClaimText]=Field(max_length=8)
    notes:Notes
    @model_validator(mode='after')
    def distinct(self):
        if len({x.claim_id for x in self.claims})!=len(self.claims):raise ValueError('Duplicate claim')
        return self


class CreateInput(Content):
    run_id:Id
    acknowledge_partial:bool=Field(strict=True)


class EditInput(Content):
    expected_revision_id:Id


class VerifyInput(Closed):
    expected_revision_id:Id


class ReviewInput(VerifyInput):
    verification_id:Id
    attest_human:Literal[True]
    reason:Annotated[str,Field(min_length=1,max_length=1000,strict=True),AfterValidator(safe_text)]
    @model_validator(mode='before')
    @classmethod
    def explicit_human(cls,value):
        if isinstance(value,dict) and value.get('attest_human') is not True:raise ValueError('Explicit human attestation required')
        return value
    @model_validator(mode='after')
    def reason_present(self):
        if not self.reason.strip():raise ValueError('Review reason required')
        return self


class ExportInput(VerifyInput):
    format:Literal['markdown','json']
    mode:Literal['draft','verified']


class Issue(Closed):
    code:Literal[*ISSUE_CODES]
    claim_id:Id|None


class Verification(Closed):
    id:Id
    revision_id:Id
    content_hash:Hash
    basis_hash:Hash
    checker_version:Literal['m12-exact-supported-v1']
    checked_at:Stamp
    status:Literal['passed','failed']
    issues:list[Issue]=Field(max_length=16)
    @model_validator(mode='after')
    def consistent(self):
        if (self.status=='passed')!= (not self.issues):raise ValueError('Inconsistent verification')
        return self


class HumanReview(Closed):
    id:Id
    revision_id:Id
    verification_id:Id
    method:Literal['human_attestation']
    reviewer_id:Literal['local-human-attested']
    created_at:Stamp
    reason_hash:Hash


class RevisionSummary(Closed):
    id:Id
    revision:int=Field(ge=1,le=100,strict=True)
    parent_revision_id:Id|None
    created_at:Stamp
    content_hash:Hash
    recorded_status:Literal['draft','verified','reviewed']


class ClaimChoice(Closed):
    claim_id:Id
    revision:int=Field(ge=1,le=2,strict=True)
    text:Text
    verification_status:Literal['supported','unresolved']


class ClaimRevision(Closed):
    claim_id:Id
    revision:int=Field(ge=1,le=2,strict=True)


class Configuration(Closed):
    profile_id:ProfileId
    configuration_hash:Hash
    evidence_configuration_hash:Hash
    model:str=Field(min_length=1,max_length=100,strict=True)
    prompt_hash:Hash
    schema_hash:Hash
    evidence_checker_version:str=Field(min_length=1,max_length=100,strict=True)
    retrieval_configuration_hash:Hash
    context_configuration_hash:Hash
    embedding_model:str=Field(min_length=1,max_length=100,strict=True)
    embedding_dimensions:int=Field(ge=1,le=4096,strict=True)
    chunk_configuration_hashes:list[Hash]=Field(max_length=100)


class Provenance(Closed):
    run_id:Id
    source_draft_id:Id|None
    source_draft_revision:int|None=Field(ge=1,le=2,strict=True)
    corpus_snapshot_id:Id
    evidence_registry_snapshot_id:Id
    registry_revision:int=Field(ge=0,strict=True)
    registry_hash:Hash
    assessment_id:Id|None
    trace_id:Id
    configuration:Configuration
    original_claim_revisions:list[ClaimRevision]=Field(max_length=8)
    original_citation_ids:IdList
    original_evidence_ids:list[Id]=Field(max_length=8)
    original_count_summary_ids:list[Id]=Field(max_length=6)
    graph_result_ids:list[Id]=Field(max_length=3)
    source_dependency_count:int=Field(ge=0,le=300,strict=True)
    verification_policy_version:Literal['m12-exact-supported-v1']


class CountSummary(Closed):
    id:Id
    assessment_id:Id
    unit:Literal['documents','identified_studies','analysis_records','cohort_records','unique_participants','independent_studies']
    scope:Literal['included_context_documents']
    document_ids:list[Id]=Field(max_length=100)
    member_ids:list[Id]=Field(max_length=200)
    value:int|None=Field(ge=0,strict=True)
    unresolved_record_ids:list[Id]=Field(max_length=300)
    overlap_assessment:Literal['unassessed']
    reason:str|None=Field(max_length=2000)
    method_version:Literal['m09-v1']
    snapshot_id:Id
    evidence_registry_snapshot_id:Id
    statement:str|None=Field(max_length=2000)


class Reference(Closed):
    number:int=Field(ge=1,le=24,strict=True)
    document_id:Id
    version_id:Id
    metadata_revision_id:Id
    title:str|None=Field(max_length=2000)
    doi:str|None=Field(max_length=2000)
    canonical_url:str|None=Field(max_length=2000)
    coverage:Literal['full_text','abstract_only','identifier_only']
    citation_ids:IdList


class SourceCitation(Citation):
    reference_number:int=Field(ge=1,le=24,strict=True)
    chunk_text_hash:Hash
    source_span_text_hash:Hash
    document_version_content_hash:Hash


class Section(Closed):
    id:Literal[*SECTION_IDS]
    title:str=Field(min_length=1,max_length=100)
    paragraphs:list[Annotated[str,Field(max_length=12000)]]=Field(max_length=40)


class GraphBasis(Closed):
    status:Literal['ready','stale','unavailable','truncated','not_assessed']
    coverage:Literal['available','bounded_subset','unavailable','not_assessable']
    result_ids:list[Id]=Field(max_length=3)
    warning_codes:list[str]=Field(max_length=32)
    independent_studies:None
    unique_participants:None
    safe_to_sum:Literal[False]


class Presentation(Closed):
    question:Text
    filters:FilterSpec
    corpus_date:Stamp
    selected_evidence_count:int=Field(ge=0,le=8,strict=True)
    cited_document_count:int=Field(ge=0,le=24,strict=True)
    sections:list[Section]=Field(min_length=8,max_length=8)
    references:list[Reference]=Field(max_length=24)
    citations:list[SourceCitation]=Field(max_length=24)
    count_summaries:list[CountSummary]=Field(max_length=6)
    graph:GraphBasis
    @model_validator(mode='after')
    def ordered_sections(self):
        if tuple(s.id for s in self.sections)!=SECTION_IDS:raise ValueError('Incomplete brief sections')
        return self


class Warning(Closed):
    code:Literal['MACHINE_VERIFICATION_ONLY','NEW_WORDING_REQUIRES_SOURCE_REVIEW','UNVERIFIED_NOTES',
                 'SOURCE_UNAVAILABLE','ORIGINAL_COUNT_SCOPE','OVERLAP_UNKNOWN','PARTIAL_SOURCE_ANSWER',
                 'NO_SUPPORTED_CLAIMS','UNCLASSIFIED_EVIDENCE','DOWNLOADED_COPIES_NOT_RECALLABLE']
    message:str=Field(min_length=1,max_length=400)


class BriefView(Closed):
    external_context: ExternalContext | None = None
    schema_version:Literal['m12-brief-v1']
    id:Id
    run_id:Id
    revision_id:Id
    revision:int=Field(ge=1,le=100,strict=True)
    current_revision_id:Id
    is_current:bool=Field(strict=True)
    created_at:Stamp
    content_hash:Hash
    basis_hash:Hash
    availability:Literal['available','source_unavailable']
    unavailable_reason:Literal['SOURCE_UNAVAILABLE']|None
    status:Literal['draft','verified','reviewed']
    content:Content|None
    available_claims:list[ClaimChoice]|None=Field(max_length=8)
    verification:Verification|None
    review:HumanReview|None
    presentation:Presentation|None
    provenance:Provenance
    issues:list[Issue]=Field(max_length=16)
    warnings:list[Warning]=Field(max_length=12)
    history:list[RevisionSummary]=Field(min_length=1,max_length=100)
    @model_validator(mode='after')
    def coherent(self):
        expected_external=self.availability=='available' and self.provenance.configuration.profile_id==ENRICHED
        if (self.external_context is not None)!=expected_external or self.external_context and self.external_context.run_id!=str(self.run_id):
            raise ValueError('Unbound external context')
        if self.is_current!=(self.revision_id==self.current_revision_id):raise ValueError('Wrong current revision')
        if self.availability=='source_unavailable':
            if self.content is not None or self.presentation is not None or self.available_claims is not None or self.status!='draft' or self.unavailable_reason!='SOURCE_UNAVAILABLE':raise ValueError('Unavailable source publication')
        elif self.content is None or self.presentation is None or self.available_claims is None or self.unavailable_reason is not None:raise ValueError('Missing available content')
        if self.status in ('verified','reviewed') and (self.verification is None or self.verification.status!='passed' or self.issues):raise ValueError('Unverified status')
        if self.status=='reviewed' and self.review is None:raise ValueError('Missing human attestation')
        if self.verification and (self.verification.revision_id!=self.revision_id or self.verification.content_hash!=self.content_hash or self.verification.basis_hash!=self.basis_hash):raise ValueError('Foreign verification')
        if self.review and (self.review.revision_id!=self.revision_id or self.verification is None or self.review.verification_id!=self.verification.id or self.verification.status!='passed'):raise ValueError('Foreign review')
        if self.provenance.run_id!=self.run_id:raise ValueError('Foreign run provenance')
        if len({row.id for row in self.history})!=len(self.history) or [row.revision for row in self.history]!=list(range(1,len(self.history)+1)):raise ValueError('Invalid revision history')
        if self.history[-1].id!=self.current_revision_id:raise ValueError('Invalid current head')
        for index,row in enumerate(self.history):
            if row.parent_revision_id!=(self.history[index-1].id if index else None):raise ValueError('Invalid parent revision')
        selected=[row for row in self.history if row.id==self.revision_id]
        if len(selected)!=1 or selected[0].revision!=self.revision or selected[0].content_hash!=self.content_hash or selected[0].created_at!=self.created_at:raise ValueError('Unbound revision projection')
        return self


class BriefMutation(Closed):
    brief:BriefView
    reused:bool=Field(strict=True)


class ExportView(Closed):
    schema_version:Literal['m12-export-v1']
    id:Id
    brief_id:Id
    revision_id:Id
    revision:int=Field(ge=1,le=100,strict=True)
    run_id:Id
    created_at:Stamp
    format:Literal['markdown','json']
    mode:Literal['draft','verified']
    availability:Literal['available','source_unavailable']
    unavailable_reason:Literal['SOURCE_UNAVAILABLE']|None
    filename:str=Field(pattern=r'^brief-[0-9a-f-]{36}-r[0-9]{1,3}-[0-9a-f-]{36}\.(?:md|json)$')
    media_type:Literal['text/markdown; charset=utf-8','application/json; charset=utf-8']
    content_sha256:Hash
    markdown_sha256:Hash
    manifest_sha256:Hash
    content_bytes:int=Field(ge=1,le=MAX_WIRE_BYTES,strict=True)
    content:str|None=Field(max_length=MAX_WIRE_BYTES)
    @model_validator(mode='after')
    def coherent(self):
        if self.availability=='available':
            if self.content is None or self.unavailable_reason is not None:raise ValueError('Missing export')
        elif self.content is not None or self.unavailable_reason!='SOURCE_UNAVAILABLE':raise ValueError('Unavailable export content')
        extension='md' if self.format=='markdown' else 'json'
        mime='text/markdown; charset=utf-8' if self.format=='markdown' else 'application/json; charset=utf-8'
        if self.filename!=f'brief-{self.brief_id}-r{self.revision}-{self.id}.{extension}' or self.media_type!=mime:raise ValueError('Unbound export filename or format')
        if self.format=='markdown' and self.markdown_sha256!=self.content_sha256 or self.format=='json' and self.manifest_sha256!=self.content_sha256:raise ValueError('Unbound format checksum')
        if self.content is not None:
            from hashlib import sha256
            raw=self.content.encode('utf-8')
            if len(raw)!=self.content_bytes or sha256(raw).hexdigest()!=self.content_sha256:raise ValueError('Export bytes differ')
        return self


class ExportMutation(Closed):
    export:ExportView
    reused:bool=Field(strict=True)


class ErrorView(Closed):
    code:Literal[*ERROR_CODES]
    message:str=Field(min_length=1,max_length=300)
    request_id:Id
    retryable:Literal[False]


class ManifestCitation(Closed):
    id:Id
    claim_id:Id
    claim_revision:int=Field(ge=1,le=2,strict=True)
    document_id:Id
    version_id:Id
    metadata_revision_id:Id
    chunk_id:Id
    source_span_id:Id
    source_start:int=Field(ge=0,strict=True)
    source_end:int=Field(ge=1,strict=True)
    quote:str=Field(min_length=1,max_length=10000)
    reference_number:int=Field(ge=1,le=24,strict=True)
    chunk_text_hash:Hash
    source_span_text_hash:Hash
    document_version_content_hash:Hash
    identity_check:Literal['passed','failed']
    location_check:Literal['passed','failed']
    numeric_check:Literal['passed','failed','not_applicable']
    support_check:Literal['supported','unsupported','unknown']
    checked_at:Stamp
    checker_version:str=Field(min_length=1,max_length=100)


class ManifestPresentation(Presentation):
    citations:list[ManifestCitation]=Field(max_length=24)


class ManifestExport(Closed):
    id:Id
    created_at:Stamp
    format:Literal['markdown','json']
    mode:Literal['draft','verified']


class ManifestBrief(Closed):
    id:Id
    revision_id:Id
    revision:int=Field(ge=1,le=100,strict=True)
    created_at:Stamp
    content_hash:Hash
    basis_hash:Hash
    status:Literal['draft','verified','reviewed']


class Manifest(Closed):
    external_context: ExternalContext | None = None
    schema_version:Literal['m12-evidence-manifest-v1']
    export:ManifestExport
    brief:ManifestBrief
    content:Content
    presentation:ManifestPresentation
    provenance:Provenance
    verification:Verification|None
    review:HumanReview|None
    issues:list[Issue]=Field(max_length=16)
    warnings:list[Warning]=Field(max_length=12)
    markdown_sha256:Hash
    @model_validator(mode='after')
    def mode_bound(self):
        if (self.provenance.configuration.profile_id==ENRICHED)!=(self.external_context is not None) or self.external_context and self.external_context.run_id!=str(self.provenance.run_id):
            raise ValueError('Unbound external manifest')
        if self.export.mode=='draft' and self.brief.status!='draft':raise ValueError('Unlabeled draft manifest')
        if self.export.mode=='verified' and (self.brief.status not in ('verified','reviewed') or self.issues or self.verification is None or self.verification.status!='passed'):
            raise ValueError('Unverified manifest')
        return self


class ResolveInput(Closed):
    action:Literal['create','edit','verify','review','export']
    run_id:Id
    brief_id:Id|None
    expected_revision_id:Id|None
    body_sha256:Hash
    @model_validator(mode='after')
    def bound_target(self):
        if self.action=='create':
            if self.brief_id is not None or self.expected_revision_id is not None:raise ValueError('Create target must be absent')
        elif self.brief_id is None or self.expected_revision_id is None:raise ValueError('Missing operation target')
        return self


class OperationReceipt(Closed):
    brief_id:Id
    revision_id:Id
    revision:int=Field(ge=1,le=100,strict=True)
    parent_revision_id:Id|None
    verification_id:Id|None
    review_id:Id|None
    export_id:Id|None


class OperationResolution(ResolveInput):
    schema_version:Literal['m12-operation-resolution-v1']
    key:Id
    status:Literal['committed','retired']
    receipt:OperationReceipt|None
    @model_validator(mode='after')
    def coherent_receipt(self):
        if self.status=='retired':
            if self.receipt is not None:raise ValueError('Retired key has no operation')
            return self
        r=self.receipt
        if r is None:raise ValueError('Missing committed receipt')
        if self.action=='create':
            if r.revision!=1 or r.parent_revision_id is not None:raise ValueError('Wrong create receipt')
        elif r.brief_id!=self.brief_id:raise ValueError('Wrong operation target')
        if self.action=='edit' and (r.revision<2 or r.parent_revision_id!=self.expected_revision_id):raise ValueError('Wrong edit parent')
        if self.action in ('verify','review','export') and r.revision_id!=self.expected_revision_id:raise ValueError('Wrong operation revision')
        if (r.verification_id is not None)!=(self.action in ('verify','review')) or (r.review_id is not None)!=(self.action=='review') or (r.export_id is not None)!=(self.action=='export'):raise ValueError('Wrong outcome identity')
        return self
