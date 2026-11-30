"""Canonical, closed filters shared by both hybrid retrieval branches.

SQL predicates consume the pinned projection returned by ``project_metadata``.
Values are parameters; callers cannot choose a column or inject SQL expressions.
"""
from typing import Annotated, Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ingestion.contracts import REVIEWED_LISTS, annotation_value, reject_secrets


SourceType = Literal["primary_research", "review", "abstract", "supplement"]
_SOURCE_TYPES = frozenset({"primary_research", "review", "abstract", "supplement"})
BoundedString = Annotated[str, Field(min_length=1, max_length=100)]


def _normalized_string(value: str) -> str:
    return annotation_value(value).casefold()


class FilterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    year_min: int | None = Field(default=None, ge=1600, le=2200)
    year_max: int | None = Field(default=None, ge=1600, le=2200)
    source_types: list[SourceType] = Field(default_factory=list, max_length=20)
    full_text_only: bool = False
    human_status: Literal["human", "nonhuman"] | None = None
    target_ids: list[BoundedString] = Field(default_factory=list, max_length=20)
    phenotype_ids: list[BoundedString] = Field(default_factory=list, max_length=20)
    ancestries: list[BoundedString] = Field(default_factory=list, max_length=20)
    # Omit inactive M16 filters from the canonical form used in frozen run hashes.
    variant_ids: list[BoundedString] = Field(default_factory=list, max_length=20, exclude_if=lambda values: not values)
    study_types: list[BoundedString] = Field(default_factory=list, max_length=20, exclude_if=lambda values: not values)
    include_unknown: bool = False

    @field_validator("source_types")
    @classmethod
    def canonical_source_types(cls, value):
        return sorted(set(value))

    @field_validator(*REVIEWED_LISTS)
    @classmethod
    def canonical_values(cls, value):
        return sorted({_normalized_string(part) for part in value})

    @model_validator(mode="after")
    def ordered_years(self):
        if self.year_min is not None and self.year_max is not None and self.year_min > self.year_max:
            raise ValueError("Minimum publication year must not exceed maximum year")
        return self


def _project_list(value):
    if not isinstance(value, list) or not value or len(value) > 20:
        return None
    if any(not isinstance(part, str) or not 1 <= len(part) <= 100 for part in value):
        return None
    try:
        return sorted({_normalized_string(part) for part in value})
    except ValueError:
        return None


def _normalize_metadata(metadata: dict) -> dict:
    year = metadata.get("publication_year")
    source_type = metadata.get("source_type")
    human_status = metadata.get("human_status")
    coverage = metadata.get("coverage")
    return {
        "publication_year": year if type(year) is int and 1600 <= year <= 2200 else None,
        "source_type": source_type if isinstance(source_type, str) and source_type in _SOURCE_TYPES else None,
        "coverage": coverage if coverage in ("full_text", "abstract_only") else None,
        "human_status": human_status if human_status in ("human", "nonhuman") else None,
        **{field: _project_list(metadata.get(field)) for field in REVIEWED_LISTS},
    }


def project_metadata(item: dict) -> dict:
    """Project reviewed metadata and coverage from the exact pinned member."""
    projection = _normalize_metadata({**item["metadata"], "coverage": item["member"]["coverage"]})
    # Unchanged sources must still match their immutable pre-M16 lexical rows.
    for field in ("variant_ids", "study_types"):
        if projection[field] is None:
            del projection[field]
    return projection


def _constraint_results(metadata: dict, spec: FilterSpec) -> list[bool | None]:
    """None means a restrictive constraint needs unknown metadata."""
    results = []
    year = metadata["publication_year"]
    if spec.year_min is not None:
        results.append(None if year is None else year >= spec.year_min)
    if spec.year_max is not None:
        results.append(None if year is None else year <= spec.year_max)
    if spec.source_types:
        value = metadata["source_type"]
        results.append(None if value is None else value in spec.source_types)
    if spec.full_text_only:
        # Coverage never receives the include_unknown exception.
        results.append(metadata["coverage"] == "full_text")
    if spec.human_status is not None:
        value = metadata["human_status"]
        results.append(None if value is None else value == spec.human_status)
    for field in REVIEWED_LISTS:
        requested = getattr(spec, field)
        if requested:
            value = metadata.get(field)
            results.append(None if value is None else bool(set(value).intersection(requested)))
    return results


def matches_metadata(metadata: dict, spec: FilterSpec) -> bool:
    results = _constraint_results(_normalize_metadata(metadata), spec)
    return all(result is True or (result is None and spec.include_unknown) for result in results)


def scope_counts(items: list[dict], spec: FilterSpec) -> dict:
    documents, chunks = set(), set()
    eligible_documents, eligible_chunks = set(), set()
    unknown_documents, unknown_chunks = set(), set()
    for item in items:
        document_id = str(item["member"]["document_id"])
        chunk_id = str(item["chunk"]["id"])
        documents.add(document_id)
        chunks.add(chunk_id)
        results = _constraint_results(project_metadata(item), spec)
        if all(result is True or (result is None and spec.include_unknown) for result in results):
            eligible_documents.add(document_id)
            eligible_chunks.add(chunk_id)
        elif not any(result is False for result in results) and any(result is None for result in results):
            unknown_documents.add(document_id)
            unknown_chunks.add(chunk_id)
    return {
        "total_documents": len(documents), "total_chunks": len(chunks),
        "eligible_documents": len(eligible_documents), "eligible_chunks": len(eligible_chunks),
        "excluded_unknown_documents": len(unknown_documents), "excluded_unknown_chunks": len(unknown_chunks),
    }


# These expressions handle null/missing and legacy unknown/empty values. The
# lexical store persists canonical projection values, including casefolded lists.
_SQL_YEAR = (
    "(CASE WHEN jsonb_typeof(metadata->'publication_year') = 'number' "
    "AND metadata->>'publication_year' ~ '^[0-9]{4}$' "
    "THEN CASE WHEN (metadata->>'publication_year')::int BETWEEN 1600 AND 2200 "
    "THEN (metadata->>'publication_year')::int END END)"
)
_SQL_SOURCE = (
    "(CASE WHEN metadata->>'source_type' IN "
    "('primary_research','review','abstract','supplement') "
    "THEN metadata->>'source_type' END)"
)
_SQL_HUMAN = (
    "(CASE WHEN metadata->>'human_status' IN ('human','nonhuman') "
    "THEN metadata->>'human_status' END)"
)
_SQL_LISTS = {
    field: (
        f"(CASE WHEN jsonb_typeof(metadata->'{field}') = 'array' "
        f"THEN CASE WHEN jsonb_array_length(metadata->'{field}') > 0 "
        f"THEN metadata->'{field}' END END)"
    )
    for field in REVIEWED_LISTS
}


def compile_sql(spec: FilterSpec) -> tuple[str, list]:
    predicates, parameters = [], []

    def add(expression, operator, value, *, allow_unknown=True):
        predicate = (f"{expression} = ANY(%s)" if operator == "= ANY"
                     else f"{expression} {operator} %s")
        if allow_unknown and spec.include_unknown:
            predicate = f"({predicate} OR {expression} IS NULL)"
        predicates.append(f"({predicate})")
        parameters.append(value)

    if spec.year_min is not None:
        add(_SQL_YEAR, ">=", spec.year_min)
    if spec.year_max is not None:
        add(_SQL_YEAR, "<=", spec.year_max)
    if spec.source_types:
        add(_SQL_SOURCE, "= ANY", spec.source_types)
    if spec.full_text_only:
        add("metadata->>'coverage'", "=", "full_text", allow_unknown=False)
    if spec.human_status is not None:
        add(_SQL_HUMAN, "=", spec.human_status)
    for field in REVIEWED_LISTS:
        requested = getattr(spec, field)
        if requested:
            add(_SQL_LISTS[field], "?|", requested)
    return " AND ".join(predicates) if predicates else "TRUE", parameters


def _scope_id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError("Invalid scope identifier")
    reject_secrets(value)
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError("Invalid scope identifier")
    return value


def _scope_ids(values, maximum):
    if not isinstance(values, list) or not 1 <= len(values) <= maximum:
        raise ValueError("Scope must be nonempty and bounded")
    return sorted({_scope_id(value) for value in values})


def compile_pinecone(workspace_id: str, generation_id: str, version_ids: list[str], chunk_ids: list[str]) -> dict:
    return {
        "workspace_id": {"$eq": _scope_id(workspace_id)},
        "generation_id": {"$eq": _scope_id(generation_id)},
        "version_id": {"$in": _scope_ids(version_ids, 20)},
        "eligibility_state": {"$eq": "eligible"},
        "chunk_id": {"$in": _scope_ids(chunk_ids, 5000)},
    }
