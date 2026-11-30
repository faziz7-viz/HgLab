"""Closed, bounded public inputs for identity curation."""
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from app.ingestion.contracts import reject_secrets

Text = Annotated[str, Field(min_length=1, max_length=2000)]
Short = Annotated[str, Field(min_length=1, max_length=500)]
Ids = Annotated[list[UUID], Field(max_length=200)]
Strings = Annotated[list[Short], Field(max_length=100)]

class Closed(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

    @model_validator(mode='before')
    @classmethod
    def no_secrets(cls, value):
        return reject_secrets(value)

class Study(Closed):
    label: Short
    design: Short | None
    identity_basis: Text | None
    potential_duplicate_ids: Ids

class DocumentStudy(Closed):
    document_id: UUID
    study_id: UUID

class ReportedSample(Closed):
    cases: Short | None
    controls: Short | None
    total: Short | None
    analyzed_subset: Short | None
    stage: Short | None
    source_assertion_id: UUID

class Effect(Closed):
    measure: Short | None
    value: Short | None
    interval_low: Short | None
    interval_high: Short | None
    interval_level: Short | None
    unit: Short | None
    effect_allele: Short | None
    reference_allele: Short | None
    p_value: Short | None
    model_context: Short | None
    source_assertion_id: UUID

class Analysis(Closed):
    study_id: UUID
    label: Short
    phenotype_original: Short | None
    phenotype_normalized_id: Short | None
    mapping_status: Literal['unmapped', 'reviewed']
    gene_ids: Strings
    variant_ids: Strings
    method: Short | None
    stage: Short | None
    reported_sample: ReportedSample | None
    effect: Effect | None

class Cohort(Closed):
    canonical_name: Short
    aliases: Strings
    resource_identifiers: Strings

class CohortUse(Closed):
    analysis_id: UUID
    cohort_id: UUID
    release: Short | None
    subset_label: Short | None
    recruitment_period: Short | None
    ancestry_reported: Short | None
    inclusion_criteria: Text | None
    reported_sample: ReportedSample | None
    missingness: Strings

class OverlapAssertion(Closed):
    left_cohort_use_id: UUID
    right_cohort_use_id: UUID
    relation: Literal['same_sample', 'subset', 'known_overlap', 'possible_overlap', 'explicitly_disjoint', 'unknown']
    rationale: Text | None
    overlap_n: Annotated[int, Field(ge=0, strict=True)] | None
    denominator_definition: Short | None

    @model_validator(mode='after')
    def distinct_uses(self):
        if self.left_cohort_use_id == self.right_cohort_use_id: raise ValueError('distinct uses required')
        return self

class MetaMembership(Closed):
    parent_analysis_id: UUID
    member_analysis_id: UUID
    rationale: Text | None

    @model_validator(mode='after')
    def distinct_analyses(self):
        if self.parent_analysis_id == self.member_analysis_id: raise ValueError('distinct analyses required')
        return self

DATA = {'study': Study, 'document_study': DocumentStudy, 'analysis': Analysis, 'cohort': Cohort,
        'cohort_use': CohortUse, 'overlap_assertion': OverlapAssertion, 'meta_membership': MetaMembership}

class RecordInput(Closed):
    draft_id: UUID
    record_id: UUID | None
    expected_revision_id: UUID | None
    type: Literal['study', 'document_study', 'analysis', 'cohort', 'cohort_use', 'overlap_assertion', 'meta_membership']
    data: dict
    source_assertion_ids: Annotated[list[UUID], Field(max_length=8)]
    identity_ambiguity: StrictBool

    @model_validator(mode='after')
    def validate_data(self):
        self.data = DATA[self.type].model_validate(self.data).model_dump(mode='json')
        if (self.record_id is None) != (self.expected_revision_id is None): raise ValueError('revision required for edits')
        if len(set(self.source_assertion_ids)) != len(self.source_assertion_ids): raise ValueError('duplicate assertions')
        return self

class AssertionInput(Closed):
    draft_id: UUID
    chunk_id: UUID
    source_span_id: UUID
    quote: Text
    statement: Text

class ReviewInput(Closed):
    draft_id: UUID
    record_id: UUID
    expected_revision_id: UUID
    decision: Literal['accept', 'uncertain', 'reject']
    method: Literal['agent_assessment', 'human_attestation']
    human_attestation: StrictBool
    reason: Text

    @model_validator(mode='after')
    def acknowledgement(self):
        if not self.reason.strip() or (self.method == 'human_attestation' and self.human_attestation is not True):
            raise ValueError('acknowledgement and reason required')
        if self.method == 'agent_assessment' and self.human_attestation: raise ValueError('mismatched acknowledgement')
        return self

class AssessmentInput(Closed):
    draft_id: UUID

class ValidateCountInput(Closed):
    assessment_id: UUID
    text: Annotated[str, Field(max_length=2000)]
    count_summary_ids: Annotated[list[UUID], Field(max_length=6)]
