from uuid import uuid4
import pytest
from app.registry.sources import resolve_assertion
from app.retrieval.providers import RetrievalError


def mapping():
    return {'chunk_id': str(uuid4()), 'source_span_id': str(uuid4()), 'span_text': 'prefix Alpha study was performed. suffix',
            'source_start': 7, 'source_end': 33, 'document_id': str(uuid4()), 'version_id': str(uuid4()),
            'metadata_revision_id': str(uuid4()), 'title': 'Example', 'doi': None, 'canonical_url': None, 'coverage': 'full_text'}


def test_assertion_locates_exact_quote_inside_selected_mapping():
    m = mapping()
    a = resolve_assertion([m], m['chunk_id'], m['source_span_id'], 'Alpha study', 'A study')
    assert (a['source_start'], a['source_end']) == (7, 18)
    assert a['document_id'] == m['document_id']
    with pytest.raises(RetrievalError): resolve_assertion([m], m['chunk_id'], m['source_span_id'], 'prefix', 'A study')
    with pytest.raises(RetrievalError): resolve_assertion([m], str(uuid4()), m['source_span_id'], 'Alpha study', 'A study')


def test_assertion_rejects_ambiguous_quote():
    m = mapping()
    m.update(span_text='Alpha Alpha', source_start=0, source_end=11)
    with pytest.raises(RetrievalError): resolve_assertion([m], m['chunk_id'], m['source_span_id'], 'Alpha', 'A study')


def test_reference_validation_rejects_foreign_identity_and_meta_cycle():
    from app.registry.service import RegistryService
    service=object.__new__(RegistryService)
    a,b,c=[str(uuid4()) for _ in range(3)]
    records=[{'id':i,'type':'analysis','data':{}} for i in (a,b,c)]
    records += [{'id':str(uuid4()),'type':'meta_membership','data':{'parent_analysis_id':a,'member_analysis_id':b}},
                {'id':str(uuid4()),'type':'meta_membership','data':{'parent_analysis_id':b,'member_analysis_id':c}}]
    with pytest.raises(RetrievalError): service._references('meta_membership',{'parent_analysis_id':c,'member_analysis_id':a},records,[])
    with pytest.raises(RetrievalError): service._references('analysis',{'study_id':str(uuid4()),'reported_sample':None,'effect':None},records,[])
