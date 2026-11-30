import json
from app.evidence.service import EvidenceService


def test_checker_receives_selected_mapping_context_and_rejects_omitted_negation():
    from uuid import uuid4
    chunk_id,span_id=str(uuid4()),str(uuid4())
    full='Outside selection. There was no evidence of association with fibrosis. Outside selection.'
    region='There was no evidence of association with fibrosis.'
    start=full.index(region); end=start+len(region)
    quote='evidence of association with fibrosis'
    quote_start=full.index(quote,start); quote_end=quote_start+len(quote)
    mapping={'chunk_id':chunk_id,'source_span_id':span_id,'chunk_text':region,'span_text':full,'chunk_start':0,'chunk_end':len(region),'source_start':start,'source_end':end,'coverage':'abstract_only','role':'body','quantitative_extraction_eligible':True}
    from app.evidence.pipeline import extract_records
    proposal={'claim_text':quote,'chunk_id':chunk_id,'source_span_id':span_id,'source_start':quote_start,'source_end':quote_end,'quote':quote,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}
    records,rejected=extract_records([proposal],[mapping])
    assert not rejected and len(records)==1
    record=records[0]
    claim={'id':'claim','claim_text':quote,'citation_ids':['citation'],'evidence_ids':[record['evidence']['id']]}
    citation={'id':'citation','quote':quote,'chunk_id':chunk_id,'source_span_id':span_id,'source_start':quote_start,'source_end':quote_end,'coverage':'abstract_only'}
    service=object.__new__(EvidenceService)
    seen=[]
    def invoke(result,baseline,mappings,stage,payload,deadline):
        seen.append(payload)
        excerpt=payload['sources'][payload['claims'][0]['source_index']]
        assert excerpt['source_excerpt']==region and 'Outside selection' not in json.dumps(payload)
        assert excerpt['source_start']==start and excerpt['source_end']==end
        assert payload['claims'][0]['quote']==quote
        return {'verdicts':[{'claim_id':'claim','citation_id':'citation','support':'unsupported','rationale':'The source negates this claim.'}]}
    service._invoke=invoke
    service._verify({}, {}, [mapping], [claim], [citation], [record], 'support', 1000)
    assert seen and claim['verification_status']=='unresolved'
    assert 'source_grounding_passed' in claim['checks'] and 'support_unsupported' in claim['checks']


def test_checker_deduplicates_selected_mapping_across_claims():
    text='The source reports an association.'
    mapping={'chunk_id':'chunk','source_span_id':'span','chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'full_text','role':'body','quantitative_extraction_eligible':True}
    records=[{'evidence':{'id':'evidence'},'mapping':mapping,'source_start':0,'source_end':len(text),'quote':text}]
    claims=[{'id':f'claim{i}','claim_text':text,'citation_ids':[f'citation{i}'],'evidence_ids':['evidence']} for i in range(2)]
    citations=[{'id':f'citation{i}','quote':text,'chunk_id':'chunk','source_span_id':'span','source_start':0,'source_end':len(text),'coverage':'full_text'} for i in range(2)]
    service=object.__new__(EvidenceService)
    def invoke(result,baseline,mappings,stage,payload,deadline):
        assert len(payload['sources'])==1 and [c['source_index'] for c in payload['claims']]==[0,0]
        return {'verdicts':[{'claim_id':f'claim{i}','citation_id':f'citation{i}','support':'supported','rationale':'Supported.'} for i in range(2)]}
    service._invoke=invoke
    service._verify({}, {}, [mapping],claims,citations,records,'recheck',1000)
    assert all(c['verification_status']=='supported' for c in claims)


def test_checker_rejects_foreign_or_mismatched_mapping_before_provider_call():
    import pytest
    text='A selected passage.'
    mapping={'chunk_id':'chunk','source_span_id':'span','chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'full_text','role':'body','quantitative_extraction_eligible':True}
    records=[{'evidence':{'id':'evidence'},'mapping':mapping,'source_start':0,'source_end':len(text),'quote':text}]
    claims=[{'id':'claim','claim_text':text,'citation_ids':['citation'],'evidence_ids':['evidence']}]
    citations=[{'id':'citation','quote':text,'chunk_id':'foreign','source_span_id':'span','source_start':0,'source_end':len(text),'coverage':'full_text'}]
    service=object.__new__(EvidenceService)
    service._invoke=lambda *args: pytest.fail('provider must not be called')
    with pytest.raises(ValueError):
        service._verify({}, {}, [mapping],claims,citations,records,'support',1000)


def test_oversize_support_payload_fails_before_egress():
    import pytest
    from time import monotonic
    service=object.__new__(EvidenceService)
    with pytest.raises(ValueError,match='input too large'):
        service._invoke({}, {}, [],'support',{'sources':[{'text':'x'*30001}]},monotonic()+120)


def test_old_quote_only_supported_verdict_fails_closed_on_read():
    import pytest
    from contextlib import contextmanager
    from types import SimpleNamespace
    text='The source reports an association.'
    mapping={'chunk_id':'chunk','source_span_id':'span','chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'full_text','role':'body','quantitative_extraction_eligible':True,'document_id':'document','version_id':'version','metadata_revision_id':'metadata','title':'title','doi':None,'canonical_url':None}
    evidence={'id':'evidence','chunk_ids':['chunk'],'source_span_ids':['span']}
    cite={'id':'citation','claim_id':'claim','claim_revision':1,'chunk_id':'chunk','source_span_id':'span','source_start':0,'source_end':len(text),'quote':text,'coverage':'full_text','document_id':'document','version_id':'version','metadata_revision_id':'metadata','title':'title','doi':None,'canonical_url':None,'support_check':'supported','checker_version':'m08-v3'}
    claim={'id':'claim','revision':1,'claim_text':text,'evidence_ids':['evidence'],'citation_ids':['citation'],'verification_status':'supported','checks':['source_wording_passed']}
    result={'id':'draft','revision':1,'claims':[claim],'citations':[cite],'evidence':[evidence],'answer_status':'supported','unanswered_questions':[],'conflicts':[]}
    class Store:
        @contextmanager
        def connect(self):
            class Connection:
                def execute(self,*args): return self
                def fetchone(self): return {'payload':{'claims':[claim],'citations':[cite],'evidence':[evidence]}}
            yield Connection()
    service=object.__new__(EvidenceService);service.settings=SimpleNamespace(workspace_id='workspace');service.store=Store()
    with pytest.raises(ValueError,match='checker version'):
        service._validate_completed(result,[mapping])


def test_support_payload_and_response_can_be_processed_in_separate_steps():
    text = 'The source reports an association.'
    mapping={'chunk_id':'chunk','source_span_id':'span','chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'full_text','role':'body','quantitative_extraction_eligible':True}
    records=[{'evidence':{'id':'evidence'},'mapping':mapping,'source_start':0,'source_end':len(text),'quote':text}]
    claims=[{'id':'claim','claim_text':text,'citation_ids':['citation'],'evidence_ids':['evidence']}]
    citations=[{'id':'citation','quote':text,'chunk_id':'chunk','source_span_id':'span','source_start':0,'source_end':len(text),'coverage':'full_text'}]
    service = object.__new__(EvidenceService)
    payload = service._support_request([mapping], claims, citations, records)
    assert payload['sources'][0]['source_excerpt'] == text
    assert payload['claims'][0]['citation_id'] == 'citation'
    service._apply_support(claims,citations,records,payload,{'verdicts':[{'claim_id':'claim','citation_id':'citation','support':'supported','rationale':'Supported.'}]})
    assert claims[0]['verification_status'] == 'supported'
