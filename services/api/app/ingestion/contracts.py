import re
import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_BYTES = 25 * 1024 * 1024
PARSER_VERSION = "m04-parser-v1"
Coverage = Literal["full_text", "abstract_only", "metadata_only"]
SECRET = re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}|lsv2_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|M0[13]_FAKE_SECRET_DO_NOT_SEND")


def reject_secrets(value):
    if isinstance(value, str) and (SECRET.search(value) or "\x00" in value):
        raise ValueError("Secret-looking or invalid content is not accepted")
    if isinstance(value, dict):
        for key, item in value.items():
            reject_secrets(key)
            reject_secrets(item)
    if isinstance(value, list):
        for item in value:
            reject_secrets(item)
    return value


def public_url(value: str | None):
    if value is None:
        return value
    reject_secrets(value)
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError()
    except ValueError:
        raise ValueError("Use a public HTTPS source URL without credentials") from None
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def secret_check(cls, value):
        return reject_secrets(value)


class SourceMetadata(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=1000)
    authors: list[str] = Field(default_factory=list, max_length=150)
    publication_year: int | None = Field(default=None, ge=1600, le=2200)
    doi: str | None = Field(default=None, max_length=200)
    pmid: str | None = Field(default=None, pattern=r"^[0-9]{1,12}$")
    pmcid: str | None = None
    canonical_url: str | None = Field(default=None, max_length=2000)
    source_type: Literal["primary_research", "review", "abstract", "supplement", "unknown"] = "unknown"
    publication_status: Literal["not_checked", "no_notice_in_checked_record", "correction_notice", "retraction_notice", "expression_of_concern"] = "not_checked"
    status_checked_at: datetime | None = None
    status_check_note: str | None = Field(default=None, max_length=1500)

    @field_validator("doi", mode="before")
    @classmethod
    def normalize_doi(cls, value):
        if value is None:
            return None
        value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", str(value).strip(), flags=re.I).lower()
        if not re.fullmatch(r"10\.\d{4,9}/[^\s]+", value):
            raise ValueError("Invalid DOI")
        return value

    @field_validator("pmcid", mode="before")
    @classmethod
    def normalize_pmcid(cls, value):
        if value is None:
            return None
        value = str(value).strip().upper()
        if not re.fullmatch(r"PMC\d+", value):
            raise ValueError("Invalid PMCID")
        return value

    @field_validator("canonical_url")
    @classmethod
    def valid_url(cls, value):
        return public_url(value)


# Automatic imports may escalate the effective notice. Only an explicit correction can clear or downgrade it.
PUBLICATION_NOTICES = {"correction_notice": 1, "expression_of_concern": 2, "retraction_notice": 3}
REVIEWED_LISTS = ("target_ids", "phenotype_ids", "ancestries", "variant_ids", "study_types")
Annotation = Annotated[str, Field(min_length=1, max_length=100)]


def annotation_value(value: str) -> str:
    reject_secrets(value)
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError("Control characters are not accepted")
    if not 1 <= len(value.strip().casefold()) <= 100:
        raise ValueError("Annotation values must contain 1 to 100 characters")
    return value.strip()


class CurrentMetadata(SourceMetadata):
    """Annotations are written only by an explicit metadata correction."""
    human_status: Literal["human", "nonhuman"] | None = None
    target_ids: list[Annotation] = Field(default_factory=list, max_length=20)
    phenotype_ids: list[Annotation] = Field(default_factory=list, max_length=20)
    ancestries: list[Annotation] = Field(default_factory=list, max_length=20)
    variant_ids: list[Annotation] = Field(default_factory=list, max_length=20)
    study_types: list[Annotation] = Field(default_factory=list, max_length=20)

    @field_validator(*REVIEWED_LISTS, mode="before")
    @classmethod
    def validate_annotations(cls, value):
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError("Annotations require a list of strings")
        return [annotation_value(item) for item in value]


class MetadataCorrection(StrictModel):
    expected_metadata_revision_id: UUID
    reason: str = Field(min_length=1, max_length=1000)
    metadata: CurrentMetadata

    @field_validator("metadata", mode="before")
    @classmethod
    def require_replacement(cls, value):
        if not isinstance(value, dict) or set(value) != set(CurrentMetadata.model_fields):
            raise ValueError("Supply the complete current metadata")
        return value


class Rights(StrictModel):
    license_label: str = Field(default="Unknown", max_length=200)
    license_url: str | None = Field(default=None, max_length=2000)
    evidence_url: str | None = Field(default=None, max_length=2000)
    statement: str = Field(default="", max_length=2000)
    reuse_permitted: bool = False

    @field_validator("license_url", "evidence_url")
    @classmethod
    def valid_url(cls, value):
        return public_url(value)


class LookupInput(StrictModel):
    url: str = Field(min_length=1, max_length=2000)


class ImportInput(StrictModel):
    lookup_id: UUID | None = None
    kind: Literal["url", "upload", "abstract", "identifier", "preset"]
    source_url: str | None = Field(default=None, max_length=2000)
    metadata: SourceMetadata = Field(default_factory=SourceMetadata)
    rights: Rights = Field(default_factory=Rights)
    public_confirmed: bool = False
    abstract_text: str | None = Field(default=None, max_length=100000)
    preset_id: Literal["hsd17b13-first"] | None = None

    @field_validator("source_url")
    @classmethod
    def valid_url(cls, value):
        return public_url(value)

    @model_validator(mode="after")
    def valid_intake(self):
        if self.kind == "preset":
            if self.preset_id is None:
                raise ValueError("Choose the known source preset")
            return self
        if self.kind == "identifier":
            if not any((self.metadata.doi, self.metadata.pmid, self.metadata.pmcid)) or self.abstract_text:
                raise ValueError("Identifier-only intake requires an identifier and no source text")
            return self
        if not self.public_confirmed or not self.rights.reuse_permitted or not self.rights.evidence_url or self.rights.license_label == "Unknown":
            raise ValueError("Confirm public research content and record permitted reuse evidence")
        if not self.source_url:
            raise ValueError("Record the public source URL")
        if self.kind == "abstract" and not self.abstract_text:
            raise ValueError("An abstract-only record needs the actual abstract")
        if self.kind != "abstract" and self.abstract_text:
            raise ValueError("Abstract text is only allowed for abstract-only intake")
        return self


class ParsedSpan(StrictModel):
    # Source offsets refer to these exact strings, including edge whitespace.
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=False)
    section_path: list[str]
    kind: Literal["paragraph", "abstract", "caption", "table", "heading"] = "paragraph"
    paragraph_id: str | None = None
    page_label: str | None = None
    table_id: str | None = None
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    raw_text: str
    normalized_text: str
    normalized_text_hash: str
    locator_quality: Literal["section_paragraph", "page", "abstract", "metadata_only"] = "section_paragraph"
    table_rows: list[list[str]] | None = None
    table_header_rows: int | None = Field(default=None, ge=0, strict=True)


class Supplement(StrictModel):
    label: str
    href: str
    acquired: Literal[False] = False


class ParsedSource(StrictModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=False)
    metadata: SourceMetadata = Field(default_factory=SourceMetadata)
    license_label: str | None = None
    license_url: str | None = None
    coverage: Coverage
    raw_text: str
    normalized_text: str
    spans: list[ParsedSpan] = Field(default_factory=list, max_length=5000)
    warnings: list[str] = Field(default_factory=list)
    supplements: list[Supplement] = Field(default_factory=list)
    parser_version: str = PARSER_VERSION


class IngestionError(Exception):
    def __init__(self, code: str, retryable: bool = False):
        self.code = code
        self.retryable = retryable
        super().__init__(code)
