"""Deterministic M04 fixture shared with smoke checks; never scientific evidence."""
from hashlib import sha256
import json
from pathlib import Path

from app.ingestion.contracts import ParsedSource, ParsedSpan, SourceMetadata

FIXTURE_PATH = Path(__file__).parent / 'fixtures' / 'chunk_boundaries.json'


def load_boundary_fixture_spec() -> dict:
    return json.loads(FIXTURE_PATH.read_text())


def load_boundary_fixture() -> ParsedSource:
    fixture = load_boundary_fixture_spec()
    spans, parts, offset = [], [], 0
    for item in fixture['spans']:
        if parts:
            offset += 2
        raw = item['raw_text']
        normalized = ' '.join(raw.split())
        spans.append(ParsedSpan(**item, char_start=offset, char_end=offset+len(raw),
            normalized_text=normalized, normalized_text_hash=sha256(normalized.encode()).hexdigest()))
        parts.append(raw)
        offset += len(raw)
    raw = '\n\n'.join(parts)
    return ParsedSource(metadata=SourceMetadata(title=fixture['label'], source_type='unknown'),
        coverage='full_text', raw_text=raw, normalized_text=' '.join(raw.split()),
        spans=spans, warnings=fixture['warnings'])
