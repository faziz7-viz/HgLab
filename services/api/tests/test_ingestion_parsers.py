from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.ingestion.contracts import IngestionError

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_article.xml"


def synthetic_pdf(text=None, encrypted=False):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    if text:
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("synthetic-password")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_jats_preserves_metadata_nested_sections_and_exact_raw_offsets():
    from app.ingestion.parsers import parse_source
    parsed = parse_source(FIXTURE.read_bytes(), "application/xml")
    assert parsed.coverage == "full_text"
    assert parsed.metadata.title == "Synthetic gene paper"
    assert parsed.metadata.authors == ["Ada Example"]
    assert parsed.metadata.doi == "10.1234/synthetic"
    assert parsed.metadata.pmcid == "PMC123456"
    assert parsed.metadata.publication_year == 2025
    assert parsed.license_url == "https://creativecommons.org/licenses/by/4.0/"
    paragraph = next(s for s in parsed.spans if s.paragraph_id == "Par19")
    assert paragraph.section_path == ["Results"]
    assert paragraph.raw_text == "Alpha  beta result."
    assert paragraph.normalized_text == "Alpha beta result."
    assert next(s for s in parsed.spans if s.paragraph_id == "Par20").section_path == ["Results", "Subgroup"]
    assert next(s for s in parsed.spans if s.paragraph_id == "Abs1").section_path == ["Abstract", "Background"]
    for span in parsed.spans:
        assert parsed.raw_text[span.char_start:span.char_end] == span.raw_text
    assert parsed.raw_text != parsed.normalized_text


def test_tables_keep_rows_caption_and_explicit_complex_warning_without_fetching_supplements():
    from app.ingestion.parsers import parse_source
    parsed = parse_source(FIXTURE.read_bytes(), "application/xml")
    table = next(s for s in parsed.spans if s.table_id == "Tab1" and s.kind == "table")
    assert table.table_rows == [["Group", "Value (units)"], ["A", "3"]]
    assert any(s.kind == "caption" and "Synthetic table." in s.raw_text for s in parsed.spans)
    assert any(s.kind == "caption" and s.raw_text == "Synthetic figure\nCaption text." for s in parsed.spans)
    assert "complex_table:Tab2:quantitative_extraction_excluded" in parsed.warnings
    assert parsed.supplements[0].href == "synthetic-supplement.pdf"
    assert parsed.supplements[0].acquired is False


def test_abstract_only_is_never_claimed_as_full_text():
    from app.ingestion.parsers import parse_source
    parsed = parse_source(b"<article><front><article-meta><abstract><p>Synthetic abstract.</p></abstract></article-meta></front></article>", "application/xml")
    assert parsed.coverage == "abstract_only"


def test_inline_markup_keeps_source_whitespace_between_words():
    from app.ingestion.parsers import parse_source
    parsed = parse_source(b"<article><body><p>Alpha<italic> beta </italic>result.</p></body></article>", "application/xml")
    assert parsed.spans[0].raw_text == "Alpha beta result."


def test_table_embedded_in_paragraph_stays_structured_between_surrounding_text():
    from app.ingestion.parsers import parse_source
    data = b'''<article><body><sec><title>Results</title><p id="p1">Before <italic>the table</italic>.
      <table-wrap id="T1"><caption><p>Illustrative measurements.</p></caption>
      <table><tr><th>Group</th><th>Value</th></tr><tr><td>A</td><td>30</td></tr></table></table-wrap>
      After the table.</p></sec></body></article>'''
    parsed = parse_source(data, "application/xml")
    table = next((span for span in parsed.spans if span.kind == "table"), None)
    assert table is not None
    assert table.table_rows == [["Group", "Value"], ["A", "30"]]
    assert [span.raw_text for span in parsed.spans] == [
        "Results", "Before the table.", "Illustrative measurements.", "Group\tValue\nA\t30", "After the table.",
    ]
    assert table.table_id == "T1" and table.section_path == ["Results"]
    assert all(parsed.raw_text[span.char_start:span.char_end] == span.raw_text for span in parsed.spans)


def test_table_footnotes_retain_units_and_link_to_the_parent_table():
    from app.ingestion.parsers import parse_source
    data = b'''<article><body><p>Illustrative readable text.</p><table-wrap id="T1">
      <table><tr><th>Value</th></tr><tr><td>30</td></tr></table>
      <table-wrap-foot><fn id="note-a"><label>a</label><p>Values are mmol/L, not mg/dL.</p></fn></table-wrap-foot>
      </table-wrap></body></article>'''
    parsed = parse_source(data, "application/xml")
    note = next((span for span in parsed.spans if "Values are mmol/L" in span.raw_text), None)
    assert note is not None
    assert note.table_id == "T1"
    assert "not mg/dL" in note.raw_text
    assert parsed.raw_text[note.char_start:note.char_end] == note.raw_text


@pytest.mark.parametrize("data,media,code", [(b"<!DOCTYPE article [<!ENTITY x SYSTEM 'file:///etc/passwd'>]><article>&x;</article>", "application/xml", "PARSE_FAILED"), (b"<article>", "application/xml", "PARSE_FAILED"), (b"<html>executable</html>", "application/xml", "UNSUPPORTED_TYPE"), (b"MZ executable", "application/pdf", "UNSUPPORTED_TYPE"), (b"<article><body><p>sk-proj-" + b"A" * 40 + b"</p></body></article>", "application/xml", "SECRET_CONTENT")])
def test_untrusted_or_invalid_sources_fail_with_safe_errors(data, media, code):
    from app.ingestion.parsers import parse_source
    with pytest.raises(IngestionError, match=code):
        parse_source(data, media)


def test_pdf_extracts_text_with_page_locators_and_rejects_blank_or_encrypted():
    from app.ingestion.parsers import parse_source
    parsed = parse_source(synthetic_pdf("Synthetic readable public text."), "application/pdf")
    assert parsed.spans[0].page_label == "1"
    assert parsed.spans[0].locator_quality == "page"
    assert "Synthetic readable public text." in parsed.raw_text
    for data in [synthetic_pdf(), synthetic_pdf("Synthetic text", encrypted=True)]:
        with pytest.raises(IngestionError, match="UNREADABLE_SOURCE"):
            parse_source(data, "application/pdf")


def test_parser_subprocess_returns_validated_spans_and_safe_failures(tmp_path):
    from app.ingestion.parse_worker import parse_isolated
    path = tmp_path / "artifact"
    path.write_bytes(FIXTURE.read_bytes())
    parsed = parse_isolated(path, "application/xml")
    assert parsed.metadata.title == "Synthetic gene paper"
    path.write_bytes(b"<article>")
    with pytest.raises(IngestionError, match="PARSE_FAILED"):
        parse_isolated(path, "application/xml")


def test_secret_in_metadata_is_rejected_before_metadata_validation():
    from app.ingestion.parsers import parse_source
    data = b"<article><front><article-meta><title-group><article-title>sk-proj-" + b"B" * 40 + b"</article-title></title-group></article-meta></front><body><p>Synthetic public text.</p></body></article>"
    with pytest.raises(IngestionError, match="SECRET_CONTENT"):
        parse_source(data, "application/xml")


def test_parser_subprocess_timeout_is_safe_and_bounded(tmp_path, monkeypatch):
    from app.ingestion import parse_worker
    path = tmp_path / "artifact"
    path.write_bytes(FIXTURE.read_bytes())
    monkeypatch.setattr(parse_worker, "PARSE_TIMEOUT_SECONDS", 0.00001)
    with pytest.raises(IngestionError, match="PARSE_FAILED"):
        parse_worker.parse_isolated(path, "application/xml")


def test_parser_subprocess_memory_budget_is_enforced(tmp_path, monkeypatch):
    from app.ingestion import parse_worker
    path = tmp_path / "artifact"
    path.write_bytes(FIXTURE.read_bytes())
    monkeypatch.setattr(parse_worker, "MEMORY_BYTES", 1)
    with pytest.raises(IngestionError, match="PARSE_FAILED"):
        parse_worker.parse_isolated(path, "application/xml")


def test_repeated_supplement_link_is_one_unacquired_relationship():
    from app.ingestion.parsers import parse_source
    xml=b'<article><body><p>Illustrative source text only, not research evidence.</p><supplementary-material href="appendix.docx"/><supplementary-material href="appendix.docx"/></body></article>'
    parsed=parse_source(xml,'application/xml')
    assert len(parsed.supplements)==1 and not parsed.supplements[0].acquired


def test_explicit_leading_header_rows_are_recorded_without_guessing_old_unknown_tables():
    from app.ingestion.parsers import parse_source
    from app.ingestion.contracts import ParsedSpan
    parsed = parse_source(FIXTURE.read_bytes(), 'application/xml')
    table = next(s for s in parsed.spans if s.kind == 'table' and s.table_id == 'Tab1')
    assert table.table_header_rows == 1
    legacy = table.model_dump(exclude={'table_header_rows'})
    assert ParsedSpan.model_validate(legacy).table_header_rows is None
    assert parsed.parser_version != 'm03-parser-v1.1'
    parsed.parser_version = 'm03-parser-v1.1'
    assert parsed.model_dump()['parser_version'] == 'm03-parser-v1.1'


def test_header_count_uses_only_explicit_leading_rows_not_body_row_labels():
    from app.ingestion.parsers import parse_source
    xml = b'''<article><body><p>Illustrative readable paragraph.</p><table-wrap id="T1"><table>
        <tr><th>Group</th><th>Value</th></tr><tr><th>A</th><td>1</td></tr>
        </table></table-wrap><table-wrap id="T2"><table>
        <tr><td>Group</td><td>Value</td></tr><tr><td>A</td><td>1</td></tr>
        </table></table-wrap></body></article>'''
    tables = [s for s in parse_source(xml, 'application/xml').spans if s.kind == 'table']
    assert tables[0].table_header_rows == 1
    assert tables[1].table_header_rows is None


def test_nested_table_with_rectangular_flattened_rows_is_excluded_from_numeric_chunks():
    """Illustrative — not research evidence. Nested cells are not ordinary rows."""
    from datetime import datetime, timezone
    from hashlib import sha256
    from uuid import uuid4

    from app.chunking.contracts import ChunkConfig
    from app.chunking.splitter import split_source
    from app.ingestion.parsers import parse_source
    from app.ingestion.responses import SourceSpan

    xml = b'''<article><body><p>Illustrative source paragraph.</p><table-wrap id="nested">
      <caption><p>Illustrative nested table.</p></caption>
      <table><thead><tr><th>Group</th><th>Value</th></tr></thead><tbody>
        <tr><td>Outer row</td><td><table><tr><td>Nested value</td><td>120</td></tr></table></td></tr>
      </tbody></table>
      <table-wrap-foot><p>Illustrative units require the nested layout.</p></table-wrap-foot>
      </table-wrap></body></article>'''
    parsed = parse_source(xml, 'application/xml')
    table = next(s for s in parsed.spans if s.kind == 'table')
    assert len({len(row) for row in table.table_rows}) == 1  # rectangular does not establish safety
    assert 'complex_table:nested:quantitative_extraction_excluded' in parsed.warnings
    workspace, document, version = uuid4(), uuid4(), uuid4()
    digest = sha256(parsed.raw_text.encode()).hexdigest()
    spans = [SourceSpan(**s.model_dump(), id=uuid4(), workspace_id=workspace,
        document_version_id=version, parsed_artifact_hash=digest) for s in parsed.spans]
    result, chunks = split_source(workspace_id=workspace, document_id=document, document_version_id=version,
        parsed_artifact_hash=digest, parser_version=parsed.parser_version, title='Illustrative — not research evidence.',
        spans=spans, warnings=parsed.warnings, coverage=parsed.coverage, config=ChunkConfig(),
        created_at=datetime.now(timezone.utc))
    assert any(e.table_id == 'nested' and e.reason == 'complex_table_requires_review' for e in result.exclusions)
    linked = [c for c in chunks if c.table_id == 'nested']
    assert len(linked) == 2  # caption and footnote remain available for review
    assert all(not c.quantitative_extraction_eligible for c in linked)
    assert not any(c.kind == 'table' for c in chunks)
