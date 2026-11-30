"""Closed public inputs and reference-only checkpoint state for M11."""
import json
import unicodedata
from typing import Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.external_context.contracts import PAPER, ENRICHED, ProfileId, ExternalScope, ExternalContext
from app.chunking.splitter import count_tokens
from app.ingestion.contracts import reject_secrets
from app.retrieval.filters import FilterSpec
from app.retrieval.providers import normalize_input


class RunInput(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)

    question: str = Field(min_length=1, max_length=2000, strict=True)
    corpus_snapshot_id: UUID
    filters: FilterSpec
    include_open_targets: bool = Field(strict=True)
    external_scope: ExternalScope | None = None
    profile_id: ProfileId

    @field_validator('corpus_snapshot_id', mode='before')
    @classmethod
    def canonical_snapshot_id(cls, value):
        if not isinstance(value, (str, UUID)) or str(UUID(str(value))) != str(value):
            raise ValueError('Invalid snapshot identity')
        return value

    @model_validator(mode='after')
    def bound_profile(self):
        if self.include_open_targets != (self.profile_id == ENRICHED) or self.include_open_targets != (self.external_scope is not None):
            raise ValueError('Invalid external profile and scope')
        return self

    @field_validator('question')
    @classmethod
    def safe_question(cls, value):
        reject_secrets(value)
        if any(unicodedata.category(char).startswith('C') and char not in '\r\n\t' for char in value):
            raise ValueError('Control characters are not accepted')
        normalized = normalize_input(value)
        if not normalized or count_tokens(normalized) > 1000:
            raise ValueError('Question exceeds the input limit')
        return value


class ReviewState(TypedDict, total=False):
    schema_version: Literal['m11-state-v1']
    run_id: str
    workspace_id: str
    input_ref: str
    profile_id: ProfileId
    configuration_hash: str
    corpus_snapshot_id: str
    registry_snapshot_id: str
    registry_revision: int
    external_context_ref: str
    scope_ref: str
    prepared_search_id: str
    dense_result_ref: str
    lexical_result_ref: str
    search_id: str
    rerank_response_ref: str
    context_id: str
    draft_id: str
    assessment_id: str
    extraction_ref: str
    draft_proposal_ref: str
    verification_ref: str
    graph_result_ids: list[str]
    overlap_ref: str
    reconciliation_ref: str
    revision: int
    repair_count: int
    outcome_ref: str
    usage_ref: str


_IDS = frozenset(ReviewState.__annotations__) - {
    'schema_version', 'profile_id', 'configuration_hash', 'registry_revision',
    'graph_result_ids', 'revision', 'repair_count',
}


def validate_state(state: dict) -> ReviewState:
    """Reject content or malformed references before a state reaches a saver."""
    import re
    if not isinstance(state, dict) or not set(state) <= set(ReviewState.__annotations__):
        raise ValueError('Invalid checkpoint fields')
    if state.get('schema_version') != 'm11-state-v1' or state.get('profile_id') not in (PAPER, ENRICHED) or ('external_context_ref' in state and state['profile_id'] != ENRICHED):
        raise ValueError('Invalid checkpoint version')
    if not {'run_id', 'workspace_id', 'configuration_hash'} <= state.keys():
        raise ValueError('Missing checkpoint fields')
    if not isinstance(state['configuration_hash'], str) or not re.fullmatch('[0-9a-f]{64}', state['configuration_hash']):
        raise ValueError('Invalid configuration hash')
    try:
        for key in _IDS & state.keys():
            if not isinstance(state[key], str) or str(UUID(state[key])) != state[key]:
                raise ValueError('Invalid checkpoint reference')
        graph_ids = state.get('graph_result_ids', [])
        if not isinstance(graph_ids, list) or len(graph_ids) > 3 or len(set(graph_ids)) != len(graph_ids):
            raise ValueError('Invalid graph references')
        for value in graph_ids:
            if not isinstance(value, str) or str(UUID(value)) != value:
                raise ValueError('Invalid graph reference')
    except (TypeError, AttributeError):
        raise ValueError('Invalid checkpoint reference') from None
    for key, minimum, maximum in [('registry_revision', 0, 2147483647), ('revision', 1, 2), ('repair_count', 0, 1)]:
        if key in state and (type(state[key]) is not int or not minimum <= state[key] <= maximum):
            raise ValueError('Invalid checkpoint revision')
    if len(json.dumps(state, separators=(',', ':')).encode()) > 32768:
        raise ValueError('Checkpoint too large')
    return state


# Closed response projections are validated before route serialization.
from datetime import datetime, timezone
from pydantic import model_validator

StageName = Literal['query_open_targets','validate_scope','normalize_query','prepare_retrieval','retrieve_dense','retrieve_lexical','fuse','rerank','select_context','bind_draft','extract_evidence','check_overlap','reconcile_evidence','draft_answer','verify_citations','repair','recheck','finalize']
RunStatus = Literal['queued','running','interrupted','completed','insufficient','degraded','failed','cancelled']
AnswerStatus = Literal['pending','supported','partial','insufficient']
ErrorCode = Literal['INVALID_REQUEST','REQUEST_TOO_LARGE','NOT_FOUND','ENRICHMENT_NOT_ENABLED','PROFILE_UNAVAILABLE','CONFIGURATION_MISMATCH','IDEMPOTENCY_CONFLICT','SNAPSHOT_NOT_READY','SNAPSHOT_REVOKED','FILTER_SCOPE_MISMATCH','SOURCE_UNAVAILABLE','REGISTRY_SOURCE_UNAVAILABLE','CHECKPOINT_UNAVAILABLE','RUN_CONCURRENCY_LIMIT','RUN_BUDGET_EXCEEDED','DAILY_BUDGET_EXCEEDED','RUN_NOT_RESUMABLE','RUN_DEADLINE_EXCEEDED','PROVIDER_OUTCOME_UNKNOWN','PROVIDER_UNAVAILABLE','PROVIDER_RESPONSE_INVALID','RETRIEVAL_FAILED','VERIFICATION_FAILED','WORKER_OWNERSHIP_LOST','EVENT_CURSOR_INVALID','INTERNAL_ERROR']
WarningCode = Literal['EMPTY_SCOPE','NO_RETRIEVAL_RESULTS','NO_SELECTED_CONTEXT','NO_ACCEPTED_EVIDENCE','NO_SUPPORTED_CLAIMS','PARTIAL_SUPPORT','RERANK_FALLBACK','GRAPH_NOT_ASSESSABLE','GRAPH_UNAVAILABLE','GRAPH_STALE','GRAPH_TRUNCATED','GRAPH_BOUNDED_SUBSET','IDENTITY_REVIEW_REQUIRED','OVERLAP_UNKNOWN','REPAIR_BUDGET_UNAVAILABLE','PROVIDER_COST_UNCERTAIN','PRICE_INCOMPLETE','CANDIDATES_REJECTED','EVIDENCE_REJECTED','CLAIMS_REJECTED','CONFLICT_PROPOSAL_REJECTED','WORKER_INTERRUPTED','TRACE_DELIVERY_FAILED','CACHED_RESULT_REUSED','SOURCE_VERIFICATION_UNAVAILABLE','SCOPE_BREADTH_LIMITATION','MACHINE_REVIEW_ONLY']
LimitationCode = Literal['GRAPH_NOT_ASSESSABLE','GRAPH_UNAVAILABLE','GRAPH_STALE','GRAPH_TRUNCATED','GRAPH_BOUNDED_SUBSET','IDENTITY_REVIEW_REQUIRED','OVERLAP_UNKNOWN','REPAIR_BUDGET_UNAVAILABLE','PROVIDER_COST_UNCERTAIN','PRICE_INCOMPLETE','SCOPE_BREADTH_LIMITATION','MACHINE_REVIEW_ONLY']
SkipCode = Literal['EMPTY_SCOPE','NO_RETRIEVAL_RESULTS','NO_SELECTED_CONTEXT','NO_ACCEPTED_EVIDENCE','NO_SUPPORTED_CLAIMS','GRAPH_NOT_ASSESSABLE','REPAIR_NOT_NEEDED','REPAIR_BUDGET_UNAVAILABLE','CANCEL_REQUESTED']
Hash = str


class ClosedResponse(BaseModel):
    model_config=ConfigDict(extra='forbid',hide_input_in_errors=True)


class RunUsage(ClosedResponse):
    generation_calls:int=Field(ge=0,le=5,strict=True)
    repair_count:int=Field(ge=0,le=1,strict=True)
    embedding_calls:int=Field(ge=0,le=1,strict=True)
    rerank_calls:int=Field(ge=0,le=1,strict=True)
    graph_queries:int=Field(ge=0,le=3,strict=True)
    new_estimated_usd:float=Field(ge=0,allow_inf_nan=False,strict=True)
    reused_estimated_usd:float=Field(ge=0,allow_inf_nan=False,strict=True)
    reserved_usd:float=Field(ge=0,allow_inf_nan=False,strict=True)
    uncertain_usd:float=Field(ge=0,allow_inf_nan=False,strict=True)
    cost_status:Literal['partial','unknown']
    uncertain:bool=Field(strict=True)

    @model_validator(mode='after')
    def bounds(self):
        if self.new_estimated_usd+self.reserved_usd>.250000001 or (self.uncertain_usd>0 and not self.uncertain):raise ValueError('Invalid usage')
        return self


class RunWarning(ClosedResponse):
    code:WarningCode
    message:str=Field(min_length=1,max_length=300,strict=True)
    stage:StageName|None


class RunProgress(ClosedResponse):
    current_stages:list[StageName]=Field(max_length=2)
    completed_stages:list[StageName]=Field(max_length=18)
    stage_count:Literal[17,18]
    last_event_seq:int=Field(ge=0,le=500,strict=True)

    @model_validator(mode='after')
    def distinct(self):
        if len(set(self.current_stages))!=len(self.current_stages) or len(set(self.completed_stages))!=len(self.completed_stages) or set(self.current_stages)&set(self.completed_stages):raise ValueError('Invalid stage state')
        if len(self.current_stages)==2 and set(self.current_stages)!={'retrieve_dense','retrieve_lexical'}:raise ValueError('Invalid parallel stages')
        return self


class RunError(ClosedResponse):
    code:ErrorCode
    retryable:bool=Field(strict=True)


class RunTrace(ClosedResponse):
    id:UUID
    delivery_status:Literal['disabled','pending','submitted','failed']


class RunView(ClosedResponse):
    run_id:UUID
    schema_version:Literal['m11-run-v1']
    status:RunStatus
    answer_status:AnswerStatus
    created_at:datetime
    execution_started_at:datetime|None
    finished_at:datetime|None
    deadline_at:datetime|None
    execution_ms:int=Field(ge=0,le=120000,strict=True)
    remaining_ms:int=Field(ge=0,le=120000,strict=True)
    queued_ms:int=Field(ge=0,le=2147483647,strict=True)
    cancel_requested_at:datetime|None
    profile_id:ProfileId
    external_context: ExternalContext | None = None
    configuration_hash:Hash=Field(pattern=r'^[0-9a-f]{64}$')
    query_hash:Hash=Field(pattern=r'^[0-9a-f]{64}$')
    corpus_snapshot_id:UUID
    evidence_registry_snapshot_id:UUID
    registry_revision:int=Field(ge=0,strict=True)
    filter_hash:Hash=Field(pattern=r'^[0-9a-f]{64}$')
    search_id:UUID|None
    context_id:UUID|None
    draft_id:UUID|None
    assessment_id:UUID|None
    graph_result_ids:list[UUID]=Field(max_length=3)
    draft_url:str|None
    evidence_url:str
    overlap_url:str
    progress:RunProgress
    warnings:list[RunWarning]=Field(max_length=32)
    limitations:list[LimitationCode]=Field(max_length=32)
    usage:RunUsage
    resume_allowed:bool=Field(strict=True)
    resume_count:int=Field(ge=0,le=2,strict=True)
    error:RunError|None
    trace:RunTrace

    @model_validator(mode='after')
    def relationships(self):
        if self.progress.stage_count != (18 if self.profile_id == ENRICHED else 17):
            raise ValueError('Invalid profile stage count')
        if self.external_context and (self.profile_id != ENRICHED or self.external_context.run_id != str(self.run_id)):
            raise ValueError('Foreign external context')
        terminal=self.status in {'completed','insufficient','degraded','failed','cancelled'}
        if terminal!=(self.finished_at is not None):raise ValueError('Invalid terminal time')
        if (self.execution_started_at is None)!=(self.deadline_at is None):raise ValueError('Invalid deadline')
        dates=[self.created_at,self.execution_started_at,self.finished_at,self.deadline_at,self.cancel_requested_at]
        if any(value is not None and (value.tzinfo is None or value.utcoffset()!=timezone.utc.utcoffset(value)) for value in dates):raise ValueError('Invalid timestamp')
        if self.execution_started_at and (self.execution_started_at<self.created_at or (self.deadline_at-self.execution_started_at).total_seconds()!=120):raise ValueError('Invalid deadline')
        if self.finished_at and self.finished_at<(self.execution_started_at or self.created_at):raise ValueError('Invalid finish time')
        if len(set(self.graph_result_ids))!=len(self.graph_result_ids) or len(set(self.limitations))!=len(self.limitations):raise ValueError('Duplicate references')
        if self.draft_url!=(f'/api/v1/evidence-drafts/{self.draft_id}' if self.draft_id else None) or self.evidence_url!=f'/api/v1/runs/{self.run_id}/evidence' or self.overlap_url!=f'/api/v1/runs/{self.run_id}/overlap':raise ValueError('Invalid URL')
        if self.resume_allowed and (self.status!='interrupted' or self.usage.uncertain or not self.remaining_ms or self.resume_count>=2):raise ValueError('Invalid resume')
        if self.status in ('completed','degraded') and self.answer_status not in ('supported','partial'):raise ValueError('Invalid answer')
        if self.status=='insufficient' and self.answer_status!='insufficient':raise ValueError('Invalid answer')
        if self.status=='failed' and self.error is None:raise ValueError('Missing error')
        return self


class RunEvent(ClosedResponse):
    run_id:UUID
    seq:int=Field(ge=1,le=500,strict=True)
    type:Literal['stage_started','stage_completed','warning','budget_update','completed','failed','cancelled']
    occurred_at:datetime
    status:RunStatus
    stage:StageName|None
    stage_status:Literal['pending','running','succeeded','skipped','failed','cancelled']|None
    code:ErrorCode|WarningCode|SkipCode|None
    summary:str=Field(max_length=300,strict=True)
    usage:RunUsage|None

    @model_validator(mode='after')
    def relationships(self):
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset()!=timezone.utc.utcoffset(self.occurred_at):raise ValueError('Invalid timestamp')
        if self.type=='stage_started' and (self.stage is None or self.stage_status!='running'):raise ValueError('Invalid stage event')
        if self.type=='stage_completed' and (self.stage is None or self.stage_status not in ('succeeded','skipped')):raise ValueError('Invalid stage event')
        if self.type=='completed' and self.status not in ('completed','insufficient','degraded'):raise ValueError('Invalid terminal event')
        if self.type in ('failed','cancelled') and self.status!=self.type:raise ValueError('Invalid terminal event')
        return self
