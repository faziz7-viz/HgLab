"""Token-measured recursive boundaries with carried source-coordinate provenance.

Tokenization is local. Token-byte decoding and text.find are deliberately absent:
all emitted text is sliced in Unicode code points from the original source spans.
"""
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
import re
from uuid import NAMESPACE_URL, UUID, uuid5

import tiktoken

from app.ingestion.contracts import IngestionError
from app.ingestion.responses import SourceSpan
from .contracts import Chunk, ChunkConfig, ChunkSet, ExcludedSpan, GeneratedRange, SpanMapping

MAX_EMBEDDING_INPUT_TOKENS = 8191


@lru_cache(maxsize=1)
def _encoding():
    if tiktoken.__version__ != '0.14.0':
        raise IngestionError('CHUNK_UNAVAILABLE')
    return tiktoken.get_encoding('cl100k_base')


def count_tokens(text: str) -> int:
    # Literal special-token strings in untrusted papers remain ordinary text.
    return len(_encoding().encode_ordinary(text))


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def _hash(text: str) -> str:
    return sha256(text.encode('utf-8')).hexdigest()


def config_hash(config: ChunkConfig) -> str:
    return _hash(_canonical(config.model_dump()))


@dataclass(frozen=True)
class _Piece:
    start: int
    end: int
    span: SourceSpan | None


def _run_text(spans):
    parts, pieces, offset = [], [], 0
    for span in spans:
        if parts:
            parts.append('\n\n')
            pieces.append(_Piece(offset, offset + 2, None))
            offset += 2
        parts.append(span.raw_text)
        pieces.append(_Piece(offset, offset + len(span.raw_text), span))
        offset += len(span.raw_text)
    return ''.join(parts), pieces


def _fitting_end(text, start, limit):
    """Return a verified fitting prefix; never assume token counts are additive.

    BPE prefix counts can be nonmonotonic. Binary narrowing is only an efficiency
    heuristic and need not find the longest prefix. The returned raw substring is
    always remeasured, so a missed larger fit changes fullness, never the bound.
    """
    low, high = start, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if count_tokens(text[start:middle]) <= limit:
            low = middle
        else:
            high = middle - 1
    while low > start and count_tokens(text[start:low]) > limit:
        low -= 1
    return low


def _preferred_end(text, boundaries, start, fresh_start, limit):
    upper = _fitting_end(text, start, limit)
    if upper == len(text):
        return upper
    # Recursively relax paragraph -> sentence -> word -> code-point boundary.
    def choose(level):
        if level == len(boundaries):
            return upper
        points = boundaries[level]
        index = bisect_right(points, upper) - 1
        while index >= 0 and points[index] > fresh_start:
            end = points[index]
            if count_tokens(text[start:end]) <= limit:
                return end
            index -= 1
        return choose(level + 1)
    return choose(0)


def _overlap_start(text, start, end, limit):
    if not limit:
        return end
    low, high = start, end
    while low < high:
        middle = (low + high) // 2
        if count_tokens(text[middle:end]) <= limit:
            high = middle
        else:
            low = middle + 1
    while low < end and count_tokens(text[low:end]) > limit:
        low += 1
    return low


def _mapped_slice(pieces, start, end, overlap_end):
    mappings, generated = [], []
    for piece in pieces:
        left, right = max(piece.start, start), min(piece.end, end)
        if left >= right:
            continue
        if piece.span is None:
            generated.append(GeneratedRange(chunk_start=left-start, chunk_end=right-start))
            continue
        cuts = [left] + ([overlap_end] if left < overlap_end < right else []) + [right]
        for a, b in zip(cuts, cuts[1:]):
            mappings.append(SpanMapping(source_span_id=piece.span.id, chunk_start=a-start,
                chunk_end=b-start, source_start=a-piece.start, source_end=b-piece.start,
                role='overlap' if b <= overlap_end else 'body'))
    return mappings, generated


def _narrative(spans, config):
    text, pieces = _run_text(spans)
    boundaries = [[m.end() for m in re.finditer(pattern, text)] for pattern in
        (r'\n[ \t\r]*\n(?:[ \t\r]*\n)*', r'[.!?。！？](?:[\"\u201d\u2019)]*)\s+', r'\s+')]
    start = fresh_start = 0
    while fresh_start < len(text):
        # Admit at least one new code point even when a full overlap is costly.
        while start < fresh_start and count_tokens(text[start:fresh_start+1]) > config.max_tokens:
            start += 1
        end = _preferred_end(text, boundaries, start, fresh_start, config.max_tokens)
        if end <= fresh_start:
            # At >=100 tokens a valid single Unicode scalar always fits.
            raise IngestionError('CHUNK_SOURCE_INVALID')
        mappings, generated = _mapped_slice(pieces, start, end, fresh_start)
        yield dict(text=text[start:end], span_mappings=mappings, generated_ranges=generated,
            overlap_token_count=count_tokens(text[start:fresh_start]), repeated_header_token_count=0)
        if end == len(text):
            break
        start, fresh_start = _overlap_start(text, start, end, config.overlap_tokens), end


def _table_groups(span, config, warnings):
    """Return complete row groups, or one explicit whole-span exclusion reason."""
    rows, headers = span.table_rows, span.table_header_rows
    if any(w.startswith(f'complex_table:{span.table_id}:') or w.startswith(f'table_unreadable:{span.table_id}') for w in warnings):
        return [], 'complex_table_requires_review'
    if not rows or headers is None or not 0 < headers < len(rows):
        return [], 'explicit_leading_table_headers_required'
    if not span.table_id or not rows[0] or len({len(row) for row in rows}) != 1:
        return [], 'table_structure_requires_review'
    row_texts = ['\t'.join(row) for row in rows]
    if '\n'.join(row_texts) != span.raw_text:
        return [], 'table_text_structure_mismatch'
    # Literal tabs/newlines within cells make the flattened row representation
    # ambiguous, even when the original list dimensions happen to agree.
    if any('\n' in cell or '\r' in cell or '\t' in cell for row in rows for cell in row):
        return [], 'multiline_table_cells_require_review'
    offsets, offset = [], 0
    for index, row in enumerate(row_texts):
        offsets.append((offset, offset + len(row) + (index < len(rows) - 1)))
        offset = offsets[-1][1]
    header_end = offsets[headers - 1][1]
    header_text = span.raw_text[:header_end]
    header_tokens = count_tokens(header_text)
    if any(count_tokens(header_text + span.raw_text[a:b]) > config.max_tokens for a, b in offsets[headers:]):
        return [], 'table_row_with_headers_exceeds_token_budget'
    groups, first = [], headers
    while first < len(rows):
        last = first + 1
        while last < len(rows) and count_tokens(header_text + span.raw_text[offsets[first][0]:offsets[last][1]]) <= config.max_tokens:
            last += 1
        groups.append((first, last))
        first = last
    if len(groups) > 1 and header_tokens > config.overlap_tokens:
        return [], 'repeated_table_headers_exceed_overlap_budget'
    output = []
    for ordinal, (first, last) in enumerate(groups):
        body_start, body_end = offsets[first][0], offsets[last-1][1]
        mappings = [SpanMapping(source_span_id=span.id, chunk_start=0, chunk_end=header_end,
            source_start=0, source_end=header_end, role='table_header')]
        for a, b in offsets[first:last]:
            mappings.append(SpanMapping(source_span_id=span.id, chunk_start=header_end+a-body_start,
                chunk_end=header_end+b-body_start, source_start=a, source_end=b, role='table_row'))
        output.append(dict(text=header_text+span.raw_text[body_start:body_end], span_mappings=mappings,
            generated_ranges=[], overlap_token_count=0, repeated_header_token_count=header_tokens if ordinal else 0))
    return output, None


def split_source(*, workspace_id: UUID, document_id: UUID, document_version_id: UUID,
    parsed_artifact_hash: str, parser_version: str, title: str, spans: list[SourceSpan],
    warnings: list[str], coverage, config: ChunkConfig, created_at: datetime) -> tuple[ChunkSet, list[Chunk]]:
    if coverage not in ('full_text', 'abstract_only'):
        raise IngestionError('CHUNK_NOT_ELIGIBLE')
    if len(spans) > 5000 or sum(len(s.raw_text) for s in spans) > 2_000_000:
        raise IngestionError('CHUNK_LIMIT_EXCEEDED')
    if created_at.tzinfo is None or len({s.id for s in spans}) != len(spans):
        raise IngestionError('CHUNK_SOURCE_INVALID')
    for span in spans:
        if (span.workspace_id != workspace_id or span.document_version_id != document_version_id
            or span.parsed_artifact_hash != parsed_artifact_hash or span.char_end-span.char_start != len(span.raw_text)):
            raise IngestionError('CHUNK_SOURCE_INVALID')
        try:
            span.raw_text.encode('utf-8', errors='strict')
        except UnicodeError:
            raise IngestionError('CHUNK_SOURCE_INVALID') from None
    config_digest = config_hash(config)
    identity = dict(workspace_id=str(workspace_id), document_id=str(document_id), document_version_id=str(document_version_id),
        parsed_artifact_hash=parsed_artifact_hash, parser_version=parser_version, config_hash=config_digest,
        title=title, coverage=coverage, warnings=warnings, spans=[s.model_dump(mode='json') for s in spans])
    try:
        set_id = uuid5(NAMESPACE_URL, 'm04-chunk-set:' + _hash(_canonical(identity)))
    except UnicodeError:
        raise IngestionError('CHUNK_SOURCE_INVALID') from None
    chunks, exclusions, table_outputs = [], [], {}
    table_ids = {span.table_id for span in spans if span.kind == 'table'}
    # Unreadable tables can leave only a caption/footnote, with no table span.
    # Those linked fragments still inherit the quantitative restriction.
    restricted_tables = {span.table_id for span in spans if span.table_id and span.table_id not in table_ids}
    for span in spans:
        if span.kind == 'table':
            output, reason = _table_groups(span, config, warnings)
            table_outputs[span.id] = output
            if reason:
                restricted_tables.add(span.table_id)
                exclusions.append(ExcludedSpan(source_span_id=span.id, section_path=span.section_path, table_id=span.table_id, reason=reason))

    def publish(source, output, kind):
        text = output['text']
        token_count = count_tokens(text)
        if not text or token_count > config.max_tokens:
            raise IngestionError('CHUNK_SOURCE_INVALID')
        context = [f'Title: {title}'] if title else []
        if source.section_path:
            context.append('Section: ' + ' > '.join(source.section_path))
        embedding_input = '\n'.join(context) + ('\n\n' if context else '') + text
        embedding_count = count_tokens(embedding_input)
        if embedding_count > MAX_EMBEDDING_INPUT_TOKENS:
            raise IngestionError('CHUNK_SOURCE_INVALID')
        restricted = source.table_id in restricted_tables if source.table_id else False
        pdf_layout = 'pdf_layout_not_reconstructed:tables_require_review' in warnings
        cautions = []
        if source.table_id:
            cautions.append('linked_table_context:consult_caption_and_footnotes')
        if restricted:
            cautions.append('linked_table_requires_review:quantitative_extraction_excluded')
        if pdf_layout:
            cautions.append('pdf_layout_not_reconstructed:quantitative_extraction_requires_review')
        ordinal = len(chunks)
        chunk_id = uuid5(set_id, _canonical(dict(ordinal=ordinal, text_hash=_hash(text),
            mappings=[m.model_dump(mode='json') for m in output['span_mappings']])))
        chunks.append(Chunk(id=chunk_id, workspace_id=workspace_id, document_id=document_id,
            document_version_id=document_version_id, chunk_set_id=set_id, ordinal=ordinal,
            kind=kind, section_path=source.section_path, table_id=source.table_id,
            token_count=token_count, text_hash=_hash(text), embedding_input=embedding_input,
            embedding_input_hash=_hash(embedding_input), embedding_input_token_count=embedding_count,
            config_hash=config_digest, parser_version=parser_version, splitter_version=config.splitter_version,
            quantitative_extraction_eligible=not (restricted or pdf_layout), warnings=cautions, **output))
        if len(chunks) > 5000:
            raise IngestionError('CHUNK_LIMIT_EXCEEDED')

    pending = []
    def flush():
        if pending:
            for output in _narrative(pending, config):
                publish(pending[0], output, 'text')
            pending.clear()

    for span in spans:
        if span.kind == 'table':
            flush()
            for output in table_outputs[span.id]:
                publish(span, output, 'table')
        elif span.kind == 'caption' or span.table_id:
            flush()
            if span.raw_text:
                for output in _narrative([span], config):
                    publish(span, output, 'caption' if span.kind == 'caption' else 'text')
        elif span.raw_text:
            if pending and span.section_path != pending[0].section_path:
                flush()
            pending.append(span)
    flush()
    result = ChunkSet(id=set_id, workspace_id=workspace_id, document_id=document_id,
        document_version_id=document_version_id, parsed_artifact_hash=parsed_artifact_hash,
        config=config, config_hash=config_digest, parser_version=parser_version,
        created_at=created_at.astimezone(timezone.utc), chunk_count=len(chunks),
        total_text_tokens=sum(c.token_count for c in chunks),
        total_embedding_input_tokens=sum(c.embedding_input_token_count for c in chunks),
        total_overlap_tokens=sum(c.overlap_token_count+c.repeated_header_token_count for c in chunks),
        exclusions=exclusions, warnings=list(dict.fromkeys(warnings)), coverage=coverage)
    return result, chunks
