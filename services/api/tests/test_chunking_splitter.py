"""Illustrative — not research evidence. Exact provenance and token-budget checks."""
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID, uuid5, NAMESPACE_URL

import pytest

from app.ingestion.responses import SourceSpan

WORKSPACE = UUID('00000000-0000-0000-0000-000000000001')
DOCUMENT = UUID('00000000-0000-0000-0000-000000000002')
VERSION = UUID('00000000-0000-0000-0000-000000000003')
STAMP = datetime(2026, 10, 31, tzinfo=timezone.utc)


def span(text, index=0, section=('Results',), **kwargs):
    return SourceSpan(id=uuid5(NAMESPACE_URL, f'illustrative-span-{index}'), workspace_id=WORKSPACE,
        document_version_id=VERSION, parsed_artifact_hash='a' * 64, section_path=list(section),
        char_start=0, char_end=len(text), raw_text=text, normalized_text=text,
        normalized_text_hash=sha256(text.encode()).hexdigest(), **kwargs)


def split(spans, **kwargs):
    from app.chunking.contracts import ChunkConfig
    from app.chunking.splitter import split_source
    return split_source(workspace_id=WORKSPACE, document_id=DOCUMENT, document_version_id=VERSION,
        parsed_artifact_hash='a' * 64, parser_version='illustrative-parser-v1',
        title='Illustrative — not research evidence.', spans=spans, warnings=kwargs.pop('warnings', []),
        coverage='full_text', config=ChunkConfig(**kwargs), created_at=STAMP)


def assert_provenance(spans, chunks, excluded=()):
    sources = {s.id: s for s in spans}
    covered = {s.id: set() for s in spans if s.id not in excluded}
    for chunk in chunks:
        assigned = [False] * len(chunk.text)
        for mapping in chunk.span_mappings:
            source = sources[mapping.source_span_id]
            assert chunk.text[mapping.chunk_start:mapping.chunk_end] == source.raw_text[mapping.source_start:mapping.source_end]
            assert mapping.chunk_end - mapping.chunk_start == mapping.source_end - mapping.source_start
            for i in range(mapping.chunk_start, mapping.chunk_end):
                assert not assigned[i]
                assigned[i] = True
            covered[source.id].update(range(mapping.source_start, mapping.source_end))
        for generated in chunk.generated_ranges:
            assert chunk.text[generated.chunk_start:generated.chunk_end].isspace()
            for i in range(generated.chunk_start, generated.chunk_end):
                assert not assigned[i]
                assigned[i] = True
        assert all(assigned)
    assert all(covered[sid] == set(range(len(sources[sid].raw_text))) for sid in covered)


def test_exact_counts_complete_coverage_overlap_and_separate_embedding_input():
    import tiktoken
    encoding = tiktoken.get_encoding('cl100k_base')
    text = ('Alpha beta result. Repeated text preserves source positions.\n\n' * 180)
    sources = [span(text)]
    result, chunks = split(sources)
    assert len(chunks) >= 3
    assert_provenance(sources, chunks)
    assert all(c.token_count == len(encoding.encode_ordinary(c.text)) <= 500 for c in chunks)
    assert chunks[0].overlap_token_count == 0
    assert all(0 < c.overlap_token_count <= 75 for c in chunks[1:])
    for chunk in chunks:
        overlap = ''.join(chunk.text[m.chunk_start:m.chunk_end] for m in chunk.span_mappings if m.role == 'overlap')
        # This fixture has no inserted separators inside the overlap.
        assert chunk.overlap_token_count == len(encoding.encode_ordinary(overlap))
        assert chunk.text_hash == sha256(chunk.text.encode()).hexdigest()
        assert chunk.embedding_input_token_count == len(encoding.encode_ordinary(chunk.embedding_input))
        assert chunk.embedding_input_hash == sha256(chunk.embedding_input.encode()).hexdigest()
        assert chunk.embedding_input.endswith(chunk.text)
    assert result.total_text_tokens == sum(c.token_count for c in chunks)
    assert result.indexing_status == 'not_started'


def test_short_sections_resumed_parent_and_caption_boundaries_do_not_share_overlap():
    sources = [span('Parent before. ' * 30, 0), span('Child. ' * 40, 1, ('Results', 'Child')),
        span('Parent after. ' * 30, 2), span('Caption text.', 3, kind='caption', table_id='T1'),
        span('Short.', 4, ('Summary',))]
    _, chunks = split(sources)
    assert len(chunks) == 5
    assert all(c.overlap_token_count == 0 for c in chunks)
    assert chunks[-1].text == 'Short.'
    assert all(len({m.source_span_id for m in c.span_mappings}) == 1 for c in chunks)
    assert_provenance(sources, chunks)


@pytest.mark.parametrize('text', ['  leading\tspace\n' + '🧬 e\u0301 漢字 <|endoftext|> ' * 180 + '\n ', 'x' * 15000, 'a\n\n' * 300, '🧬' * 600])
def test_unicode_special_strings_unbroken_words_and_whitespace_reconstruct(text):
    sources = [span(text)]
    assert sources[0].raw_text == text
    _, chunks = split(sources, max_tokens=100, overlap_tokens=20)
    import tiktoken
    encoding = tiktoken.get_encoding('cl100k_base')
    assert all(len(encoding.encode_ordinary(c.text)) <= 100 for c in chunks)
    assert all(c.overlap_token_count <= 20 for c in chunks)
    assert_provenance(sources, chunks)


def test_independent_spans_have_explicit_generated_separators():
    sources = [span('First paragraph.\n', 0), span('  Second paragraph.', 1)]
    _, chunks = split(sources)
    assert chunks[0].text == 'First paragraph.\n\n\n  Second paragraph.'
    assert len(chunks[0].generated_ranges) == 1
    assert_provenance(sources, chunks)


def test_prefer_paragraph_then_sentence_boundaries_before_word_fallback():
    paragraph = 'First sentence. ' * 16 + '\n\n'
    sentence = 'Second sentence with more words. '
    sources = [span(paragraph + sentence * 35)]
    _, chunks = split(sources, max_tokens=100, overlap_tokens=0)
    assert chunks[0].text == paragraph
    assert chunks[1].text.endswith('. ')
    assert_provenance(sources, chunks)


def test_exact_limit_and_final_short_chunk_never_emit_only_overlap():
    import tiktoken
    encoding = tiktoken.get_encoding('cl100k_base')
    exact = 'word ' * 99 + 'word'
    assert len(encoding.encode_ordinary(exact)) == 100
    _, chunks = split([span(exact)], max_tokens=100, overlap_tokens=75)
    assert len(chunks) == 1 and chunks[0].token_count == 100
    sources = [span(exact + ' tail')]
    _, chunks = split(sources, max_tokens=100, overlap_tokens=75)
    assert len(chunks) == 2
    assert any(m.role == 'body' and m.source_end == len(sources[0].raw_text) for m in chunks[-1].span_mappings)
    assert_provenance(sources, chunks)


def test_ids_are_repeatable_but_config_change_preserves_distinct_sets():
    sources = [span('Repeat these illustrative words. ' * 400)]
    baseline, chunks = split(sources)
    repeated, again = split(sources)
    assert baseline.id == repeated.id
    assert [c.id for c in chunks] == [c.id for c in again]
    for size, overlap in [(300, 50), (800, 100)]:
        variant, other = split(sources, max_tokens=size, overlap_tokens=overlap)
        assert variant.id != baseline.id and variant.config_hash != baseline.config_hash
        assert all(c.token_count <= size and c.overlap_token_count <= overlap for c in other)
        assert_provenance(sources, other)


def test_safe_tables_split_complete_rows_and_repeat_noncontiguous_headers():
    rows = [['Group', 'Value (mmol/L)']] + [[f'Illustrative row {i}', str(i)] for i in range(70)]
    text = '\n'.join('\t'.join(row) for row in rows)
    sources = [span(text, kind='table', table_id='safe', table_rows=rows, table_header_rows=1)]
    result, chunks = split(sources, max_tokens=100, overlap_tokens=20)
    assert len(chunks) > 2 and not result.exclusions
    assert all(c.kind == 'table' and c.quantitative_extraction_eligible for c in chunks)
    assert chunks[0].repeated_header_token_count == 0
    assert all(0 < c.repeated_header_token_count <= 20 for c in chunks[1:])
    for chunk in chunks:
        assert chunk.text.startswith('Group\tValue (mmol/L)\n')
        assert chunk.token_count <= 100
        assert chunk.span_mappings[0].role == 'table_header'
        assert all(m.role == 'table_row' for m in chunk.span_mappings[1:])
    assert chunks[1].span_mappings[1].source_start > chunks[1].span_mappings[0].source_end
    assert_provenance(sources, chunks)


@pytest.mark.parametrize('case', ['legacy', 'complex', 'huge_row', 'header_overlap', 'malformed'])
def test_unsafe_tables_excluded_and_linked_caption_footnote_guarded(case):
    rows = [['Group', 'Value']] + [['A', '1']] * 80
    headers = 1
    warnings = []
    if case == 'legacy': headers = None
    if case == 'complex': warnings = ['complex_table:T1:quantitative_extraction_excluded']
    if case == 'huge_row': rows[1] = ['A', 'long ' * 150]
    if case == 'header_overlap': rows[0] = ['long header ' * 15, 'Value']
    text = '\n'.join('\t'.join(row) for row in rows)
    if case == 'malformed': text += ' mismatch'
    sources = [span('Illustrative caption.', 0, kind='caption', table_id='T1'),
        span(text, 1, kind='table', table_id='T1', table_rows=rows, table_header_rows=headers),
        span('Units require the linked footnote.', 2, table_id='T1')]
    result, chunks = split(sources, warnings=warnings, max_tokens=100, overlap_tokens=20)
    assert len(result.exclusions) == 1
    assert result.exclusions[0].source_span_id == sources[1].id
    assert all(c.kind != 'table' and not c.quantitative_extraction_eligible and c.warnings for c in chunks)
    assert all(c.table_id == 'T1' for c in chunks)
    assert_provenance(sources, chunks, excluded={sources[1].id})


@pytest.mark.parametrize('config', [{'max_tokens': 99}, {'max_tokens': 1001}, {'overlap_tokens': -1}, {'max_tokens': 100, 'overlap_tokens': 100}, {'max_tokens': True}, {'max_tokens': 500.0}, {'tokenizer': 'other'}])
def test_invalid_config_is_rejected(config):
    from app.chunking.contracts import ChunkConfig
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ChunkConfig(**config)


def test_shared_labeled_fixture_exposes_semantic_boundary_limit_across_saved_configs():
    from chunk_fixture import load_boundary_fixture, load_boundary_fixture_spec
    parsed = load_boundary_fixture()
    spec = load_boundary_fixture_spec()
    assert spec['label'] == 'Illustrative — not research evidence.'
    sources = [SourceSpan(**s.model_dump(), id=uuid5(NAMESPACE_URL, f'boundary-{i}'), workspace_id=WORKSPACE,
        document_version_id=VERSION, parsed_artifact_hash='a'*64) for i, s in enumerate(parsed.spans)]
    set_ids = set()
    for size, overlap in [(300, 50), (500, 75), (800, 100)]:
        result, chunks = split(sources, warnings=parsed.warnings, max_tokens=size, overlap_tokens=overlap)
        set_ids.add(result.id)
        assert result.exclusions
        assert_provenance(sources, chunks, excluded={e.source_span_id for e in result.exclusions})
        assert all(c.token_count <= size for c in chunks)
        assert not any(all(marker in c.text for marker in spec['semantic_boundary']['markers']) for c in chunks)
        if size == 500:
            assert len([c for c in chunks if c.section_path == ['Long section']]) >= 3
            assert len([c for c in chunks if c.section_path == ['Short section']]) == 1
    assert len(set_ids) == 3


def test_invalid_span_identity_unicode_and_excessive_heading_context_fail_explicitly():
    from app.ingestion.contracts import IngestionError
    sources = [span('Illustrative text.')]
    wrong = sources[0].model_copy(update={'char_end': 1})
    with pytest.raises(IngestionError, match='CHUNK_SOURCE_INVALID'):
        split([wrong])
    wrong = sources[0].model_copy(update={'raw_text': '\ud800', 'char_end': 1})
    with pytest.raises(IngestionError, match='CHUNK_SOURCE_INVALID'):
        split([wrong])
    with pytest.raises(IngestionError, match='CHUNK_SOURCE_INVALID'):
        split([span('Small body.', section=('context ' * 9000,))])


def test_caption_and_units_remain_guarded_when_unreadable_table_has_no_source_span():
    sources = [span('Illustrative unreadable table caption.', 0, kind='caption', table_id='T1'),
        span('Units: mmol/L; the table could not be reconstructed.', 1, table_id='T1')]
    _, chunks = split(sources, warnings=['table_unreadable:T1'])
    assert all(not c.quantitative_extraction_eligible for c in chunks)
    assert all('linked_table_requires_review:quantitative_extraction_excluded' in c.warnings for c in chunks)
