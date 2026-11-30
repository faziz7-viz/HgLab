"""Resolve client quotes only through canonical selected source mappings."""
from app.retrieval.providers import RetrievalError


def resolve_assertion(mappings, chunk_id, source_span_id, quote, statement):
    matches = []
    for m in mappings:
        if m['chunk_id'] != str(chunk_id) or m['source_span_id'] != str(source_span_id): continue
        selected = m['span_text'][m['source_start']:m['source_end']]
        start = 0
        while True:
            pos = selected.find(quote, start)
            if pos < 0: break
            matches.append((m, m['source_start'] + pos))
            start = pos + 1
    if len(matches) != 1: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
    m, start = matches[0]
    return {**{k:m[k] for k in ('document_id','version_id','metadata_revision_id','chunk_id','source_span_id','title','doi','canonical_url','coverage')},
            'source_start':start, 'source_end':start + len(quote), 'quote':quote, 'statement':statement}
