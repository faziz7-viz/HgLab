"""Synthetic acceptance-checker tests, never live provider evidence."""
import importlib.util
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import pytest


def checker():
    path = Path(__file__).resolve().parents[3] / 'scripts/m15_smoke.py'
    spec = importlib.util.spec_from_file_location('m15_independent_checker', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample():
    m = checker()
    value = {'result': {'structuredContent': {'score': 0.75}}}
    raw = ('event: message\ndata: ' + json.dumps(value) + '\n\n').encode()
    citation = dict(field='score', pointer='/result/structuredContent/score', exchange_index=1,
                    raw_sha256=sha256(raw).hexdigest(), value_sha256=m.digest(0.75))
    return m, raw, citation


def test_raw_sse_field_is_reparsed_and_both_hashes_checked():
    m, raw, citation = sample()
    assert m.verify_field(citation, 0.75, raw, 'text/event-stream')['value_sha256'] == m.digest(0.75)
    for altered in ({**citation, 'raw_sha256': '0'*64}, {**citation, 'value_sha256': '1'*64},
                    {**citation, 'pointer': '/result/structuredContent/absent'}):
        with pytest.raises((AssertionError, KeyError)):
            m.verify_field(altered, 0.75, raw, 'text/event-stream')
    with pytest.raises(AssertionError): m.verify_field(citation, True, raw, 'text/event-stream')


@pytest.mark.parametrize('raw', [b'{"x":1,"x":2}', b'{"x":NaN}', b'data: {"x":1}\n\ndata: {"x":2}\n\n'])
def test_receipt_parser_rejects_ambiguous_or_non_json_values(raw):
    m = checker()
    with pytest.raises((AssertionError, ValueError)):
        m.parse_receipt(raw, 'text/event-stream' if raw.startswith(b'data') else 'application/json')


def pair():
    common = dict(query_hash='a'*64, filter_hash='b'*64, corpus_snapshot_id='same',
                  evidence_registry_snapshot_id='same-registry', registry_revision=2)
    off = dict(common, run_id='paper', profile_id='papers-m11-v1', external_context=None,
               progress={'stage_count': 17})
    on = dict(common, run_id='enriched', profile_id='papers-opentargets-m15-v1',
              external_context={'id': 'external', 'status': 'unavailable'}, progress={'stage_count': 18})
    assessment = {'document_ids': ['paper-1'], 'summaries': [
        {'unit': 'documents', 'scope': 'included_context_documents', 'value': 1,
         'member_ids': ['paper-1'], 'overlap_assessment': 'unassessed'},
        {'unit': 'independent_studies', 'scope': 'included_context_documents', 'value': None,
         'member_ids': [], 'overlap_assessment': 'unassessed'}]}
    off_e = {'run_id': 'paper', 'input': {'question': 'Same question', 'filters': {}},
             'availability': 'available', 'assessment': deepcopy(assessment), 'external_context': None}
    on_e = {**deepcopy(off_e), 'run_id': 'enriched', 'external_context': on['external_context']}
    return off, off_e, on, on_e


def test_on_off_comparison_preserves_unknown_independence_and_unavailable_context():
    assert checker().compare_runs(*pair())['paper_counts_unchanged'] is True


def test_on_off_comparison_rejects_changed_scope_and_external_count_inflation():
    m = checker()
    for mutate in ('scope', 'count', 'independence', 'off_context'):
        off, off_e, on, on_e = pair()
        if mutate == 'scope': on['filter_hash'] = 'c'*64
        elif mutate == 'count': on_e['assessment']['summaries'][0]['value'] = 2
        elif mutate == 'independence': on_e['assessment']['summaries'][1]['value'] = 1
        else: off['external_context'] = {'status': 'empty'}
        with pytest.raises(AssertionError): m.compare_runs(off, off_e, on, on_e)


def test_publication_link_requires_exact_frozen_pmid_and_unique_document():
    m = checker()
    member = dict(pmid='34076851', document_id='doc', metadata_revision_id='meta', study_ids=[])
    publication = dict(identifier='34076851', status='matched', document_id='doc', metadata_revision_id='meta', study_ids=[])
    m.verify_publication(publication, [member])
    for members in ([], [member, {**member, 'document_id': 'other'}], [{**member, 'pmid': '999'}]):
        with pytest.raises(AssertionError): m.verify_publication(publication, members)
    with pytest.raises(AssertionError):
        m.verify_publication({**publication, 'study_ids': ['invented']}, [member])


def test_projected_fixture_rechecks_every_field_from_wire_and_rejects_resealed_forgery():
    from test_m15_external import exchanges, project
    from app.external_context.contracts import CONTRACT_SHA256
    m = checker()
    wire = exchanges()
    context = project(wire)
    receipts = {e['index']: (e['raw_response'].encode(), e['content_type']) for e in wire}
    kwargs = dict(run_id=context['run_id'], workspace_id=context['workspace_id'],
                  contract_sha256=CONTRACT_SHA256, members=[], receipts=receipts)
    result = m.verify_context(context, **kwargs)
    assert result['source_fields_verified'] >= 7 and result['records'] == 1
    forged = deepcopy(context)
    forged['records'][0]['score'] = 0.123
    forged['payload_sha256'] = m.digest({k: v for k, v in forged.items() if k != 'payload_sha256'})
    with pytest.raises(AssertionError): m.verify_context(forged, **kwargs)


@pytest.mark.parametrize('change', ['false_complete', 'total', 'pages', 'row_count'])
def test_checker_rejects_resealed_coverage_not_supported_by_wire(change):
    from test_m15_external import exchanges, project
    from app.external_context.contracts import CONTRACT_SHA256
    m = checker()
    wire = exchanges(232)
    context = project(wire)
    receipts = {e['index']: (e['raw_response'].encode(), e['content_type']) for e in wire}
    kwargs = dict(run_id=context['run_id'], workspace_id=context['workspace_id'],
                  contract_sha256=CONTRACT_SHA256, members=[], receipts=receipts)
    m.verify_context(context, **kwargs)
    if change == 'false_complete':
        context.update(status='complete', complete=True, reported_total=20)
    elif change == 'total': context['reported_total'] = 233
    elif change == 'pages': context['pages'] = 1
    else:
        context['records'].pop()
        context['returned'] -= 1
    context['payload_sha256'] = m.digest({k: v for k, v in context.items() if k != 'payload_sha256'})
    with pytest.raises(AssertionError): m.verify_context(context, **kwargs)


def test_long_numeric_publication_is_unsupported():
    checker().verify_publication(dict(identifier='1234567890123', status='unsupported',
        document_id=None, metadata_revision_id=None, study_ids=[]), [])
