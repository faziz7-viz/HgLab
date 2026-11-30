"""Public, hash-bound projection of a single scoped Open Targets attempt."""
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re
import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.ingestion.contracts import reject_secrets
from app.integrations.open_targets import contracts as ot

PAPER = 'papers-m11-v1'
ENRICHED = 'papers-opentargets-m15-v1'
ProfileId = Literal['papers-m11-v1', 'papers-opentargets-m15-v1']
CONTRACT_SHA256 = sha256(Path(ot.__file__).with_name('contract.v1.json').read_bytes()).hexdigest()


def checked(validator):
    def validate(value):
        try:
            return validator(value)
        except ot.MCPError:
            raise ValueError('Invalid external scope') from None
    return AfterValidator(validate)


def canonical_id(value):
    if str(UUID(value)) != value:
        raise ValueError('Invalid identity')
    return value


def safe(value):
    reject_secrets(value)
    if not value.isprintable():
        raise ValueError('Unsafe literal')
    return value


Id = Annotated[str, AfterValidator(canonical_id)]
Hash = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
Identifier = Annotated[str, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}$'), AfterValidator(safe)]
Target = Annotated[str, checked(ot.validate_target_id)]
Phenotype = Annotated[str, checked(ot.validate_phenotype_id)]
Label = Annotated[str, checked(ot.validate_label)]
LiteralLabel = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(safe)]


class Closed(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True, allow_inf_nan=False)


class ExternalScope(Closed):
    target_label: Label
    phenotype_label: Label
    selected_target_id: Target | None = None
    selected_phenotype_id: Phenotype | None = None

    @model_validator(mode='after')
    def distinct(self):
        if self.target_label == self.phenotype_label:
            raise ValueError('Distinct external scope labels required')
        return self


class Citation(Closed):
    field: Literal['id','label','datasourceId','datatypeId','score','target.id','disease.id','literature','release_if_supplied']
    pointer: Annotated[str, Field(pattern=r'^/result/structuredContent/', max_length=512), AfterValidator(safe)]
    exchange_index: int = Field(ge=1, le=9)
    raw_sha256: Hash
    value_sha256: Hash


class Entity(Closed):
    id: Target | Phenotype
    label: LiteralLabel | None
    provenance: list[Citation] = Field(min_length=1, max_length=2)


class Selected(Entity):
    selection: Literal['explicit_operator','unique_exact_label']


class Candidates(Closed):
    targets: list[Entity] = Field(max_length=3)
    diseases: list[Entity] = Field(max_length=3)


class Publication(Closed):
    identifier: Identifier | None
    status: Literal['matched','unmatched','missing','unsupported','ambiguous']
    document_id: Id | None
    metadata_revision_id: Id | None
    study_ids: list[Id] = Field(max_length=200)

    @model_validator(mode='after')
    def identity(self):
        matched = self.status == 'matched'
        if (self.document_id is not None) != matched or (self.metadata_revision_id is not None) != matched:
            raise ValueError('Invalid publication match')
        if (not matched and self.study_ids) or (self.identifier is None) != (self.status == 'missing'):
            raise ValueError('Invalid publication identity')
        numeric=self.identifier is not None and re.fullmatch(r'[0-9]{1,12}',self.identifier) is not None
        if numeric != (self.status in ('matched','ambiguous','unmatched')) or len(set(self.study_ids))!=len(self.study_ids):
            raise ValueError('Invalid PMID or duplicate study')
        return self


class Record(Closed):
    id: Identifier
    datasource_id: Identifier
    datatype_id: Identifier
    score: Annotated[int | float, Field(ge=0,le=1)]
    target_id: Target
    phenotype_id: Phenotype
    literature: list[Identifier] | None = Field(max_length=20)
    provenance: list[Citation] = Field(min_length=7,max_length=7)
    publications: list[Publication] = Field(min_length=1,max_length=20)


class Release(Closed):
    year: Annotated[str,Field(pattern=r'^[0-9]{2,4}$')]
    month: Annotated[str,Field(pattern=r'^(0?[1-9]|1[0-2])$')]
    iteration: Annotated[str,Field(pattern=r'^[A-Za-z0-9._-]{1,30}$')] | None


class ExternalContext(Closed):
    schema_version: Literal['m15-external-v1']
    id: Id
    run_id: Id
    workspace_id: Id
    source: Literal['Open Targets']
    request: ExternalScope
    target: Selected | None
    phenotype: Selected | None
    candidates: Candidates
    status: Literal['complete','empty','partial','needs_review','schema_changed','auth_required','unavailable']
    complete: bool
    error_code: str | None
    retrieved_at: str | None
    release: Release | None
    release_provenance: Citation | None
    contract_sha256: Hash
    raw_sha256: list[Hash] = Field(max_length=9)
    payload_sha256: Hash
    pages: int = Field(ge=0,le=2)
    reported_total: int | None = Field(ge=0,le=2147483647)
    returned: int = Field(ge=0,le=20)
    excluded_by_filters: int = Field(ge=0,le=20)
    records: list[Record] = Field(max_length=20)
    cost_status: Literal['unknown']

    @model_validator(mode='after')
    def bound(self):
        if len(json.dumps(self.model_dump(),ensure_ascii=False,separators=(',',':')).encode()) > 500_000:
            raise ValueError('External context exceeds wire bound')
        if self.contract_sha256 != CONTRACT_SHA256 or self.payload_sha256 != ot.digest(self.model_dump(exclude={'payload_sha256'})):
            raise ValueError('External context integrity failure')
        if self.error_code is not None and self.error_code not in ot.ERROR_CODES | {'ATTEMPT_INTERRUPTED','PAPER_TIME_RESERVED'}:
            raise ValueError('Unknown external error')
        if self.complete != (self.status in ('complete','empty')) or self.returned != self.excluded_by_filters + len(self.records):
            raise ValueError('External coverage mismatch')
        if self.retrieved_at is not None and datetime.fromisoformat(self.retrieved_at).tzinfo is None:
            raise ValueError('Unbound retrieval time')
        def cite(citations, fields):
            if len(citations) != len(fields) or {c.field for c in citations} != set(fields):
                raise ValueError('Missing field provenance')
            for c in citations:
                if c.exchange_index > len(self.raw_sha256) or self.raw_sha256[c.exchange_index-1] != c.raw_sha256 or c.value_sha256 != ot.digest(fields[c.field]):
                    raise ValueError('Source field mismatch')
        if self.complete and self.reported_total != self.returned or self.reported_total is not None and self.reported_total < self.returned:
            raise ValueError('Invalid reported total')
        if (self.retrieved_at is None) != (not self.raw_sha256) or self.status=='empty' and self.returned:
            raise ValueError('Invalid retrieval coverage')
        if (self.pages==0)!=(self.reported_total is None) or self.returned>10*self.pages or self.complete and self.pages==0:
            raise ValueError('Invalid external page coverage')
        if self.pages and (not self.target or not self.phenotype):
            raise ValueError('Missing queried entities')
        if self.status=='complete' and self.returned==0 or self.complete and self.error_code is not None:
            raise ValueError('Invalid complete status')
        if self.status in ('auth_required','schema_changed','needs_review'):
            expected={'auth_required':{'AUTH_REQUIRED'},'schema_changed':{'SCHEMA_CHANGED'},'needs_review':{'NO_MATCH','AMBIGUOUS_MAPPING'}}
            if self.error_code not in expected[self.status] or self.pages or self.returned:
                raise ValueError('Invalid availability reason')
        if len({r.id for r in self.records}) != len(self.records):
            raise ValueError('Duplicate external records')
        for candidates, selection, explicit, query, validator in (
            (self.candidates.targets,self.target,self.request.selected_target_id,self.request.target_label,ot.validate_target_id),
            (self.candidates.diseases,self.phenotype,self.request.selected_phenotype_id,self.request.phenotype_label,ot.validate_phenotype_id),
        ):
            if len({c.id for c in candidates}) != len(candidates):
                raise ValueError('Duplicate candidate')
            group, label_field = ('targets','approvedSymbol') if validator is ot.validate_target_id else ('diseases','name')
            used_positions=set()
            for ordinal,candidate in enumerate(candidates):
                positions=set()
                for citation in candidate.provenance:
                    if candidate.label is None:
                        escaped=query.replace('~','~0').replace('/','~1')
                        expected=r'/result/structuredContent/'+re.escape(escaped)+r'/([0-2])/id'
                    else:
                        expected=r'/result/structuredContent/data/'+group+r'/([0-2])/'+('id' if citation.field=='id' else label_field)
                    match=re.fullmatch(expected,citation.pointer)
                    expected_exchange=4 if candidate.label is None else 6
                    if not match or citation.exchange_index!=expected_exchange or candidate.label is not None and int(match.group(1))!=ordinal:
                        raise ValueError('Invalid candidate field pointer')
                    positions.add((citation.exchange_index,match.group(1)))
                if len(positions)!=1 or used_positions & positions:
                    raise ValueError('Mixed or reused candidate location')
                used_positions.update(positions)
                try:
                    validator(candidate.id)
                except ot.MCPError:
                    raise ValueError('Foreign candidate type') from None
            if selection is None:
                continue
            source=selection.model_dump(exclude={'selection'})
            if not selection.label or source not in [candidate.model_dump() for candidate in candidates]:
                raise ValueError('Unbound selected entity')
            if explicit:
                if selection.selection!='explicit_operator' or selection.id!=explicit:
                    raise ValueError('Unbound explicit selection')
            elif selection.selection!='unique_exact_label' or len(candidates)!=1 or selection.label.casefold()!=query.casefold():
                raise ValueError('Ambiguous selection')
        for entity in [*self.candidates.targets,*self.candidates.diseases,self.target,self.phenotype]:
            if entity:
                cite(entity.provenance, {'id':entity.id, **({'label':entity.label} if entity.label is not None else {})})
        if (self.release is None)!=(self.release_provenance is None):
            raise ValueError('Missing release or provenance')
        if self.release_provenance and (self.release_provenance.pointer!='/result/structuredContent/data/meta/dataVersion'
                                        or self.release_provenance.exchange_index not in range(6,7+self.pages)):
            raise ValueError('Invalid release pointer')
        if self.release is not None:
            cite([self.release_provenance] if self.release_provenance else [], {'release_if_supplied':self.release.model_dump()})
        for record in self.records:
            if sum(len(p.study_ids) for p in record.publications) > 200:
                raise ValueError('Too many links for the pinned registry')
            if not self.target or not self.phenotype or (self.target.id,self.phenotype.id)!=(record.target_id,record.phenotype_id):
                raise ValueError('Foreign record')
            cite(record.provenance,dict(id=record.id,datasourceId=record.datasource_id,datatypeId=record.datatype_id,
                 score=record.score,literature=record.literature,**{'target.id':record.target_id,'disease.id':record.phenotype_id}))
            positions=set()
            for c in record.provenance:
                expected=r'/result/structuredContent/data/target/evidences/rows/([0-9])/'+re.escape(c.field.replace('.','/'))
                match=re.fullmatch(expected,c.pointer)
                if not match or c.exchange_index not in range(7,7+self.pages):
                    raise ValueError('Invalid record pointer')
                positions.add((c.exchange_index,match.group(1)))
            if len(positions)!=1:
                raise ValueError('Mixed source rows')
            matched=[p.document_id for p in record.publications if p.status=='matched']
            if len(set(matched))!=len(matched) or len(set(record.literature or []))!=len(record.literature or []):
                raise ValueError('Duplicate literature match')
            if [p.identifier for p in record.publications] != (record.literature or [None]):
                raise ValueError('Unbound literature identifiers')
        return self
