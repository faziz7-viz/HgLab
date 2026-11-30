"""Independent M15 acceptance invariants over collected artifacts, without I/O.

These checks neither start runs nor contact providers. The caller collects real
API responses and frozen local metadata separately. Synthetic test fixtures do
not establish live acceptance, scientific validity, or human approval.
"""
from hashlib import sha256
import json
import re


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('Non-JSON numeric constant')


def parse_receipt(raw, content_type):
    """Reparse exact bounded JSON/SSE bytes independently of the adapter."""
    assert isinstance(raw, bytes) and 0 < len(raw) <= 1048576
    text = raw.decode('utf-8')
    media = content_type.split(';', 1)[0].lower().strip()
    if media == 'text/event-stream':
        data = []
        events = []
        for line in [*text.splitlines(), '']:
            if not line:
                if data:
                    events.append('\n'.join(data))
                    data = []
            elif line.startswith('data:'):
                data.append(line[5:].removeprefix(' '))
        assert len(events) == 1, 'Exactly one response event required'
        text = events[0]
    else:
        assert media == 'application/json'
    value = json.loads(text, object_pairs_hook=_object, parse_constant=_invalid_constant)
    assert isinstance(value, dict)
    return value


def verify_field(citation, expected_value, raw, content_type):
    assert sha256(raw).hexdigest() == citation['raw_sha256']
    value = parse_receipt(raw, content_type)
    pointer = citation['pointer']
    assert pointer.startswith('/result/structuredContent/')
    for token in pointer[1:].split('/'):
        key = token.replace('~1', '/').replace('~0', '~')
        if isinstance(value, list):
            assert re.fullmatch(r'0|[1-9][0-9]*', key)
            value = value[int(key)]
        else:
            assert isinstance(value, dict)
            value = value[key]
    # Canonical equality also separates JSON booleans from numeric values.
    assert digest(value) == citation['value_sha256'] == digest(expected_value)
    return {'field': citation['field'], 'pointer': pointer,
            'raw_sha256': citation['raw_sha256'], 'value_sha256': citation['value_sha256']}


def verify_publication(publication, members):
    identifier = publication['identifier']
    if identifier is None:
        expected = 'missing'
        matches = []
    elif not re.fullmatch(r'[0-9]{1,12}', identifier):
        expected = 'unsupported'
        matches = []
    else:
        matches = {m['document_id']: m for m in members if m.get('pmid') == identifier}
        expected = 'matched' if len(matches) == 1 else 'ambiguous' if matches else 'unmatched'
    assert publication['status'] == expected
    if expected == 'matched':
        member = next(iter(matches.values()))
        assert publication['document_id'] == member['document_id']
        assert publication['metadata_revision_id'] == member['metadata_revision_id']
        assert sorted(publication['study_ids']) == sorted(member.get('study_ids', []))
    else:
        assert publication['document_id'] is publication['metadata_revision_id'] is None
        assert publication['study_ids'] == []


def verify_coverage(context, receipts):
    """Derive coverage from retained provider pages, not resealed projections."""
    pages = []
    ids = []
    for index, raw_hash in enumerate(context['raw_sha256'], 1):
        raw, media = receipts[index]
        assert sha256(raw).hexdigest() == raw_hash
        if not raw:  # The MCP initialized notification has no response body.
            continue
        body = parse_receipt(raw, media)
        data = body.get('result', {}).get('structuredContent', {}).get('data', {})
        target = data.get('target') or {}
        if 'evidences' not in target:
            continue
        page = target['evidences']
        assert set(page) == {'count', 'cursor', 'rows'}
        assert type(page['count']) is int and page['count'] >= 0
        assert type(page['rows']) is list and len(page['rows']) <= 10
        assert page['cursor'] is None or isinstance(page['cursor'], str) and page['cursor']
        if pages:
            assert pages[-1]['cursor'] is not None
            assert page['count'] == pages[-1]['count']
            assert page['cursor'] != pages[-1]['cursor']
        ids.extend(row['id'] for row in page['rows'])
        assert len(ids) == len(set(ids)) <= page['count']
        if page['cursor'] is not None:
            assert page['rows'] and len(ids) < page['count']
        pages.append(page)
    assert len(pages) == context['pages'] <= 2
    assert len(ids) == context['returned']
    assert context['reported_total'] == (pages[-1]['count'] if pages else None)
    projected_ids = [row['id'] for row in context['records']]
    assert len(projected_ids) == len(set(projected_ids))
    assert [identifier for identifier in ids if identifier in set(projected_ids)] == projected_ids
    assert len(ids) - len(projected_ids) == context['excluded_by_filters']
    source_complete = bool(pages) and pages[-1]['cursor'] is None and len(ids) == pages[-1]['count']
    if context['complete']:
        assert source_complete and context['error_code'] is None
    if pages and context['error_code'] is None:
        assert context['complete'] == source_complete
        expected_status = ('empty' if not ids else 'complete') if source_complete else 'partial'
        assert context['status'] == expected_status
    return {'provider_pages': len(pages), 'provider_rows': len(ids),
            'provider_total': pages[-1]['count'] if pages else None,
            'provider_cursor_present': bool(pages and pages[-1]['cursor'] is not None)}


def verify_context(context, *, run_id, workspace_id, contract_sha256, members, receipts):
    """Check frozen projection and every field against original response bytes.

    receipts maps one-based exchange indexes to (raw_bytes, content_type).
    members are read independently from the pinned local corpus/registry.
    """
    assert context['schema_version'] == 'm15-external-v1'
    assert context['run_id'] == run_id and context['workspace_id'] == workspace_id
    assert context['source'] == 'Open Targets' and context['cost_status'] == 'unknown'
    assert context['contract_sha256'] == contract_sha256
    assert context['payload_sha256'] == digest({k: v for k, v in context.items() if k != 'payload_sha256'})
    assert type(context['complete']) is bool
    assert context['complete'] == (context['status'] in ('complete', 'empty'))
    assert context['returned'] == len(context['records']) + context['excluded_by_filters'] <= 20
    assert 0 <= context['pages'] <= 2 and len(context['raw_sha256']) <= 9
    coverage = verify_coverage(context, receipts)
    fields = []
    def check(citations, values):
        assert len(citations) == len(values) and {c['field'] for c in citations} == set(values)
        for citation in citations:
            index = citation['exchange_index']
            assert context['raw_sha256'][index-1] == citation['raw_sha256']
            raw, content_type = receipts[index]
            fields.append(verify_field(citation, values[citation['field']], raw, content_type))
    for entity in [context['target'], context['phenotype'],
                   *context['candidates']['targets'], *context['candidates']['diseases']]:
        if entity:
            check(entity['provenance'], {'id': entity['id'], **({'label': entity['label']} if entity['label'] is not None else {})})
    if context['release'] is not None:
        # Provider omission of iteration is canonically projected to null.
        citation = context['release_provenance']
        raw, media = receipts[citation['exchange_index']]
        parsed = parse_receipt(raw, media)
        value = parsed
        for token in citation['pointer'][1:].split('/'):
            value = value[token.replace('~1', '/').replace('~0', '~')]
        value = {'year': value['year'], 'month': value['month'], 'iteration': value.get('iteration')}
        assert value == context['release'] and digest(value) == citation['value_sha256']
        assert sha256(raw).hexdigest() == citation['raw_sha256'] == context['raw_sha256'][citation['exchange_index']-1]
    matched = []
    for record in context['records']:
        assert record['target_id'] == context['target']['id']
        assert record['phenotype_id'] == context['phenotype']['id']
        check(record['provenance'], {'id': record['id'], 'datasourceId': record['datasource_id'],
            'datatypeId': record['datatype_id'], 'score': record['score'], 'target.id': record['target_id'],
            'disease.id': record['phenotype_id'], 'literature': record['literature']})
        assert [p['identifier'] for p in record['publications']] == (record['literature'] or [None])
        for publication in record['publications']:
            verify_publication(publication, members)
            if publication['status'] == 'matched':
                matched.append({'record_id': record['id'], **publication})
    return {'status': context['status'], 'complete': context['complete'],
            'source_fields_verified': len(fields), 'matched_publications': matched,
            'records': len(context['records']), 'excluded_by_filters': context['excluded_by_filters'],
            'payload_sha256': context['payload_sha256'], 'coverage': coverage}


def _count_basis(evidence):
    assessment = evidence['assessment']
    assert assessment is not None and evidence['availability'] == 'available'
    fields = ('unit', 'scope', 'value', 'member_ids', 'overlap_assessment')
    summaries = [{key: sorted(row[key]) if key == 'member_ids' else row[key] for key in fields}
                 for row in assessment['summaries']]
    return {'document_ids': sorted(assessment['document_ids']),
            'summaries': sorted(summaries, key=lambda row: (row['unit'], row['scope']))}


def compare_runs(paper, paper_evidence, enriched, enriched_evidence):
    assert paper['profile_id'] == 'papers-m11-v1' and enriched['profile_id'] == 'papers-opentargets-m15-v1'
    assert paper['progress']['stage_count'] == 17 and enriched['progress']['stage_count'] == 18
    assert paper.get('external_context') is paper_evidence.get('external_context') is None
    assert enriched['external_context'] == enriched_evidence['external_context'] is not None
    for field in ('query_hash', 'filter_hash', 'corpus_snapshot_id', 'evidence_registry_snapshot_id', 'registry_revision'):
        assert paper[field] == enriched[field]
    assert paper_evidence['input'] == enriched_evidence['input']
    for run, evidence in ((paper, paper_evidence), (enriched, enriched_evidence)):
        assert run['run_id'] == evidence['run_id']
    off, on = _count_basis(paper_evidence), _count_basis(enriched_evidence)
    assert off == on, 'External records must not change the same paper count basis'
    return {'paper_counts_unchanged': True, 'paper_count_basis': off,
            'external_status': enriched['external_context']['status']}
