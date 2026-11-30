"""Validate pinned sources, build local token snapshots, and inspect provenance."""
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID

from pydantic import ValidationError

from app.ingestion.artifacts import ArtifactStore
from app.ingestion.contracts import IngestionError, PUBLICATION_NOTICES
from app.ingestion.responses import SourceSpan

from .contracts import Chunk, ChunkConfig, ChunkSet
from .splitter import config_hash, count_tokens, split_source
from .store import ChunkingStore

MAX_CHARACTERS = 2_000_000
MAX_SPANS = 5000
MAX_CHUNKS = 5000


def invalid_source():
    raise IngestionError("CHUNK_SOURCE_INVALID")


class ChunkingService:
    def __init__(self, settings):
        self.settings = settings
        self.store = ChunkingStore(settings)
        self.artifacts = ArtifactStore(settings.artifact_dir)

    def _source(self, c, document_id, version_id, *, eligible=False):
        row = self.store.version(c, document_id, version_id)
        version = row["payload"]
        if eligible:
            rights = version.get("rights", {})
            provenance_rights = version.get("metadata_provenance", {}).get("rights") or {}
            if (version.get("parse_status") != "parsed" or version.get("access_level") not in {"full_text", "abstract_only"}
                or version.get("rights_status") != "recorded" or rights.get("reuse_permitted") is not True
                or not rights.get("evidence_url") or rights.get("license_label") in (None, "", "Unknown")
                or provenance_rights.get("status") == "review_required"
                or version.get("metadata", {}).get("publication_status") in PUBLICATION_NOTICES
                or row["current_metadata"].get("publication_status") in PUBLICATION_NOTICES
                or row["current_state"] == "quarantined"):
                raise IngestionError("CHUNK_NOT_ELIGIBLE")
        if (version.get("id") != str(row["id"]) or version.get("workspace_id") != str(self.settings.workspace_id)
            or version.get("document_id") != str(row["document_id"]) or version.get("parser_version") != row["parser_version"]):
            invalid_source()
        digest = version.get("parsed_artifact_hash")
        if digest != version.get("raw_text_hash"):
            invalid_source()
        try:
            # UTF-8 needs at most four bytes per code point; bound the read before
            # decoding so a malformed artifact cannot allocate without limit.
            with self.artifacts.path(digest).open("rb") as handle:
                data = handle.read(MAX_CHARACTERS * 4 + 1)
            if len(data) > MAX_CHARACTERS * 4:
                raise IngestionError("CHUNK_LIMIT_EXCEEDED")
            if sha256(data).hexdigest() != digest:
                invalid_source()
            raw = data.decode("utf-8")
        except (OSError, UnicodeError):
            invalid_source()
        except IngestionError as error:
            if error.code in {"CHUNK_LIMIT_EXCEEDED", "CHUNK_SOURCE_INVALID"}:
                raise
            invalid_source()
        if len(raw) > MAX_CHARACTERS:
            raise IngestionError("CHUNK_LIMIT_EXCEEDED")
        rows = self.store.source_rows(c, version_id)
        if len(rows) > MAX_SPANS:
            raise IngestionError("CHUNK_LIMIT_EXCEEDED")
        spans = []
        previous_end = 0
        for ordinal, span_row in enumerate(rows):
            try:
                span = SourceSpan.model_validate(span_row["payload"])
            except (ValidationError, TypeError):
                invalid_source()
            if (span.id != span_row["id"] or span.workspace_id != self.settings.workspace_id
                or span.document_version_id != row["id"] or span.parsed_artifact_hash != digest
                or span_row["ordinal"] != ordinal or span.char_start < previous_end
                or raw[previous_end:span.char_start].strip()
                or span.char_end > len(raw) or span.char_start >= span.char_end
                or raw[span.char_start:span.char_end] != span.raw_text
                or sha256(span.normalized_text.encode()).hexdigest() != span.normalized_text_hash):
                invalid_source()
            previous_end = span.char_end
            spans.append(span)
        if not spans or not raw or raw[previous_end:].strip():
            invalid_source()
        return version, spans

    def _validate_chunk(self, chunk, chunk_set, spans):
        by_id = {span.id:span for span in spans}
        if (chunk.workspace_id != chunk_set.workspace_id or chunk.document_id != chunk_set.document_id
            or chunk.document_version_id != chunk_set.document_version_id or chunk.chunk_set_id != chunk_set.id
            or chunk.config_hash != chunk_set.config_hash or chunk.parser_version != chunk_set.parser_version
            or chunk.splitter_version != chunk_set.config.splitter_version or not chunk.text
            or chunk.token_count != count_tokens(chunk.text) or chunk.token_count > chunk_set.config.max_tokens
            or chunk.overlap_token_count > chunk_set.config.overlap_tokens
            or chunk.repeated_header_token_count > chunk_set.config.overlap_tokens
            or chunk.embedding_input_token_count != count_tokens(chunk.embedding_input)
            or sha256(chunk.text.encode()).hexdigest() != chunk.text_hash
            or sha256(chunk.embedding_input.encode()).hexdigest() != chunk.embedding_input_hash):
            invalid_source()
        intervals = []
        for mapping in chunk.span_mappings:
            span = by_id.get(mapping.source_span_id)
            if (span is None or span.section_path != chunk.section_path
                or not 0 <= mapping.source_start < mapping.source_end <= len(span.raw_text)
                or not 0 <= mapping.chunk_start < mapping.chunk_end <= len(chunk.text)
                or span.raw_text[mapping.source_start:mapping.source_end] != chunk.text[mapping.chunk_start:mapping.chunk_end]):
                invalid_source()
            intervals.append((mapping.chunk_start,mapping.chunk_end))
        for generated in chunk.generated_ranges:
            if (not 0 <= generated.chunk_start < generated.chunk_end <= len(chunk.text)
                or not chunk.text[generated.chunk_start:generated.chunk_end].isspace()):
                invalid_source()
            intervals.append((generated.chunk_start,generated.chunk_end))
        end = 0
        for start, next_end in sorted(intervals):
            if start != end:
                invalid_source()
            end = next_end
        if end != len(chunk.text) or not chunk.span_mappings:
            invalid_source()

    def _validate_set(self, chunk_set, chunks, version, spans, config):
        if len(chunks) > MAX_CHUNKS:
            raise IngestionError("CHUNK_LIMIT_EXCEEDED")
        if (chunk_set.workspace_id != self.settings.workspace_id or str(chunk_set.document_id) != version["document_id"]
            or str(chunk_set.document_version_id) != version["id"] or chunk_set.parsed_artifact_hash != version["parsed_artifact_hash"]
            or chunk_set.parser_version != version["parser_version"] or chunk_set.config != config
            or chunk_set.config_hash != config_hash(config) or chunk_set.chunk_count != len(chunks)
            or chunk_set.coverage != version["access_level"]
            or chunk_set.total_text_tokens != sum(chunk.token_count for chunk in chunks)
            or chunk_set.total_embedding_input_tokens != sum(chunk.embedding_input_token_count for chunk in chunks)
            or chunk_set.total_overlap_tokens != sum(chunk.overlap_token_count + chunk.repeated_header_token_count for chunk in chunks)):
            invalid_source()
        by_id = {span.id:span for span in spans}
        excluded = {item.source_span_id for item in chunk_set.exclusions}
        if len(excluded) != len(chunk_set.exclusions):
            invalid_source()
        for exclusion in chunk_set.exclusions:
            source = by_id.get(exclusion.source_span_id)
            if source is None or exclusion.section_path != source.section_path or exclusion.table_id != source.table_id:
                invalid_source()
        coverage = {span.id:[] for span in spans if span.id not in excluded}
        for ordinal, chunk in enumerate(chunks):
            if chunk.ordinal != ordinal:
                invalid_source()
            self._validate_chunk(chunk,chunk_set,spans)
            for mapping in chunk.span_mappings:
                if mapping.source_span_id in excluded:
                    invalid_source()
                coverage[mapping.source_span_id].append((mapping.source_start,mapping.source_end))
        # Narrative overlap and repeated headers may revisit source positions,
        # but every included character must occur at least once.
        for source_id, intervals in coverage.items():
            end = 0
            for start, next_end in sorted(intervals):
                if start > end:
                    invalid_source()
                end = max(end,next_end)
            if end != len(by_id[source_id].raw_text):
                invalid_source()

    def build(self, document_id, version_id, config):
        try:
            config = ChunkConfig.model_validate(config)
        except ValidationError:
            raise IngestionError("INVALID_REQUEST") from None
        with self.store.connect() as c:
            self.store.lock(c,version_id)
            version,spans = self._source(c,document_id,version_id,eligible=True)
            previous = self.store.existing(c,version_id,config_hash(config))
            if previous:
                return {"chunk_set":previous,"reused":True}
            try:
                chunk_set,chunks = split_source(workspace_id=self.settings.workspace_id, document_id=UUID(version["document_id"]),
                    document_version_id=UUID(version["id"]), parsed_artifact_hash=version["parsed_artifact_hash"],
                    parser_version=version["parser_version"], title=version.get("metadata",{}).get("title") or "Untitled source",
                    spans=spans,warnings=version.get("warnings",[]),coverage=version["access_level"], config=config,
                    created_at=datetime.now(timezone.utc))
                self._validate_set(chunk_set,chunks,version,spans,config)
            except ValidationError:
                invalid_source()
            self.store.publish(c,chunk_set,chunks)
            return {"chunk_set":chunk_set.model_dump(mode="json"),"reused":False}

    def list_sets(self, document_id, version_id):
        return self.store.list_sets(document_id,version_id)

    def list_chunks(self, set_id, cursor=0, limit=20):
        if type(cursor) is not int or type(limit) is not int or not 0 <= cursor <= MAX_CHUNKS or not 1 <= limit <= 100:
            raise IngestionError("INVALID_REQUEST")
        return self.store.list_chunks(set_id,cursor,limit)

    def detail(self, chunk_id):
        with self.store.connect() as c:
            row = self.store.chunk(c,chunk_id)
            try:
                chunk = Chunk.model_validate(row["payload"])
                chunk_set = ChunkSet.model_validate(row["chunk_set"])
            except ValidationError:
                invalid_source()
            version,spans = self._source(c,chunk.document_id,chunk.document_version_id)
            if chunk_set.parsed_artifact_hash != version["parsed_artifact_hash"]:
                invalid_source()
            self._validate_chunk(chunk,chunk_set,spans)
            by_id = {span.id:span for span in spans}
            excerpts = []
            for mapping in chunk.span_mappings:
                span = by_id[mapping.source_span_id]
                start,end = mapping.source_start,mapping.source_end
                context_start = max(0,start-120)
                excerpts.append({"source_span_id":str(span.id),"source_start":start,"source_end":end,
                    "artifact_start":span.char_start+start,"artifact_end":span.char_start+end,
                    "text":span.raw_text[start:end],"context_text":span.raw_text[context_start:min(len(span.raw_text),end+120)],
                    "context_start":context_start,"source_length":len(span.raw_text),"kind":span.kind,
                    "paragraph_id":span.paragraph_id,"page_label":span.page_label,"table_id":span.table_id,"section_path":span.section_path})
            return {"chunk":chunk.model_dump(mode="json"),"source_excerpts":excerpts}
