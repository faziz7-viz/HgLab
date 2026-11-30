"""Closed provider-only proposals; identifiers are resolved server-side."""
from typing import Literal, Annotated
from pydantic import Field
from app.chunking.contracts import ExactModel

Narrative = Annotated[str, Field(max_length=2000)]

class ProposedMeasure(ExactModel):
    name: str
    source_value: str
    unit: str | None
class ProposedEvidence(ExactModel):
    claim_text: str
    chunk_id: str
    source_span_id: str
    source_start: int | None
    source_end: int | None
    quote: str
    gene_variant: str | None
    phenotype: str | None
    population: str | None
    measures: list[ProposedMeasure]
    limitations: list[Narrative]
class Extraction(ExactModel):
    items: list[ProposedEvidence] = Field(max_length=8)
class ProposedClaim(ExactModel):
    claim_text: str
    evidence_ids: list[str]
    limitations: list[Narrative]
class ProposedConflict(ExactModel):
    claim_indexes: list[Annotated[int, Field(strict=True, ge=0, le=7)]] = Field(max_length=8)
    summary: Narrative
class Draft(ExactModel):
    claims: list[ProposedClaim] = Field(max_length=8)
    limitations: list[Narrative] = Field(max_length=20)
    unanswered_questions: list[Narrative] = Field(max_length=20)
    conflicts: list[ProposedConflict] = Field(max_length=20)
class Verdict(ExactModel):
    claim_id: str
    citation_id: str
    support: Literal['supported','unsupported','unknown']
    rationale: str = Field(max_length=2000)
class Support(ExactModel):
    verdicts: list[Verdict] = Field(max_length=24)
