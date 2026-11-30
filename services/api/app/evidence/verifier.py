"""Deterministic checks; a semantic verdict is an independent required input.

All positions are Unicode code point offsets, end exclusive. Callers must supply
only mappings from the revalidated selected context, never model metadata.
"""
import re
from decimal import Decimal, InvalidOperation

CHECKER_VERSION = 'm08-v4'

_NUMBER = re.compile(r'(?<![\w.])[-+−]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?%?(?!\w|\.\d)')
_COUNT = re.compile(r'\b(?:independent|distinct|unique|total|combined|pooled|across)\b.{0,80}\b(?:stud(?:y|ies)|cohorts?|analys(?:is|es)|participants?|patients?|individuals?|subjects?)\b|\b(?:stud(?:y|ies)|cohorts?|analys(?:is|es)|participants?|patients?|individuals?|subjects?)\b.{0,80}\b(?:independent|distinct|unique|total|combined|pooled)\b', re.I)


_STUDY_IDENTITY = re.compile(r'\b(?:stud(?:y|ies)|cohorts?|analys(?:is|es)|trials?)\b|\b(?:another|additional|separate|different|other)\b.{0,40}\b(?:papers?|articles?|publications?|reports?|experiments?)\b', re.I)
_COUNT_TERM = re.compile(r'\b(?:stud(?:y|ies)|cohorts?|analys(?:is|es)|participants?|patients?|individuals?|subjects?)\b', re.I)
_COUNT_WORD = re.compile(r'\b(?:both|pair|couple|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|several|multiple|many|dozens?)\b', re.I)

def locate(mapping, chunk_id, span_id, start, end, quote):
    try:
        if type(start) is not int or type(end) is not int or not isinstance(quote, str) or not quote:
            return False
        if chunk_id != mapping['chunk_id'] or span_id != mapping['source_span_id']:
            return False
        a, b = mapping['source_start'], mapping['source_end']
        ca, cb = mapping['chunk_start'], mapping['chunk_end']
        if not (0 <= a <= start < end <= b and 0 <= ca < cb <= len(mapping['chunk_text'])):
            return False
        if b > len(mapping['span_text']) or b - a != cb - ca:
            return False
        return (mapping['span_text'][start:end] == quote and
                mapping['chunk_text'][ca + start - a:ca + end - a] == quote)
    except (KeyError, TypeError, ValueError):
        return False


def _numbers(text):
    values = []
    for match in _NUMBER.finditer(text):
        raw = match.group().replace(',', '').replace('−', '-')
        percent = raw.endswith('%')
        try:
            values.append((Decimal(raw.rstrip('%')), percent))
        except InvalidOperation:
            return None
    return values


def verify_claim(claim, citations, support):
    """Return fixed check codes. citations must already have passed locator checks."""
    checks = []
    if not citations:
        checks.append('evidence_missing')
    wording_passed = bool(citations) and isinstance(claim,str) and bool(claim.strip()) and all(isinstance(citation.get('quote', citation.get('span_text')),str) and claim in citation.get('quote', citation.get('span_text')) for citation in citations)
    checks.append('source_wording_passed' if wording_passed else 'source_wording_failed')
    numbers = _numbers(claim)
    written_number = bool(re.search(r'\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|half|quarter|double|doubled|triple|tripled|twofold|threefold)\b', claim, re.I))
    if numbers or written_number:
        available = []
        safe = bool(citations)
        for citation in citations:
            if not citation.get('quantitative_extraction_eligible', False):
                safe = False
            available.extend(_numbers(citation.get('quote', citation.get('span_text', ''))) or [])
        numeric = safe and any(claim in citation.get('quote', citation.get('span_text', '')) for citation in citations) and all(value in available for value in numbers)
        checks.append('numeric_passed' if numeric else 'numeric_failed')
    else:
        checks.append('numeric_not_applicable')
    if _STUDY_IDENTITY.search(claim) or re.search(r'\bindependen(?:t|ce|tly)\b', claim, re.I) or (_COUNT_TERM.search(claim) and re.search(r'\b(?:disjoint|non[- ]?overlap(?:ping)?|did not overlap|do not overlap|no overlap|without overlap)\b', claim, re.I)) or _COUNT.search(claim) or (_COUNT_TERM.search(claim) and (numbers or _COUNT_WORD.search(claim))):
        checks.append('count_basis_missing')
    if support not in ('supported', 'unsupported', 'unknown'):
        support = 'unknown'
    checks.append('support_' + support)
    valid = wording_passed and support == 'supported' and 'numeric_failed' not in checks and 'count_basis_missing' not in checks
    return {'status':'supported' if valid else 'unresolved', 'checks':checks}


def support_fingerprint(claim, citations):
    """Bind a verdict to the full scientific input, including source changes."""
    from app.retrieval.service import digest
    return digest({'claim':claim, 'citations':citations})
