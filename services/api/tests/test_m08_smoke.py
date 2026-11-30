"""Independent acceptance checker rejects successful-looking citation corruption."""
import copy
import importlib.util
import json
from pathlib import Path
import pytest

PATH=Path(__file__).resolve().parents[3]/'scripts/m08_smoke.py'

def smoke_module():
    assert PATH.exists(), 'M08 acceptance checker not implemented'
    spec=importlib.util.spec_from_file_location('m08_smoke',PATH)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def checker():
    return smoke_module().verify_draft

def sample():
    context={'id':'context','search_id':'search','snapshot_id':'snapshot','query_hash':'hash',
      'context_chunk_ids':['chunk'],'candidates':[{'candidate':{'chunk_id':'chunk','document_id':'doc','version_id':'version','metadata_revision_id':'meta','coverage':'full_text'}}]}
    citation={'id':'cite','claim_id':'claim','claim_revision':1,'document_id':'doc','version_id':'version','metadata_revision_id':'meta','chunk_id':'chunk','source_span_id':'span','source_start':5,'source_end':25,'quote':'DEMO-GENE was named.','identity_check':'passed','location_check':'passed','numeric_check':'not_applicable','support_check':'supported'}
    evidence={'id':'evidence','source_span_ids':['span'],'chunk_ids':['chunk']}
    claim={'id':'claim','claim_text':'DEMO-GENE was named.','revision':1,'evidence_ids':['evidence'],'citation_ids':['cite'],'verification_status':'supported','count_summary_ids':[]}
    draft={'context_id':'context','search_id':'search','snapshot_id':'snapshot','query_hash':'hash','model':'gpt-5.4-mini-2026-03-17','status':'completed','answer_status':'supported','claims':[claim],'citations':[citation],'evidence':[evidence],'usage':{'generation_calls':3,'input_tokens':100,'output_tokens':50,'estimated_generation_usd':.001,'reserved_generation_usd':.02,'uncertain':False,'cost_status':'partial'}}
    details={'chunk':{'chunk':{'id':'chunk','document_id':'doc','document_version_id':'version'},'source_excerpts':[{'source_span_id':'span','source_start':5,'source_end':25,'text':'DEMO-GENE was named.','context_start':0,'context_text':'Test DEMO-GENE was named. More text.'}]}}
    return draft,context,details

def test_valid_draft_canonical_citations_pass():
    draft,context,details=sample()
    assert checker()(draft,context,details)['supported_claims']==1

@pytest.mark.parametrize('text', ['Another study reported an association.', 'A separate cohort replicated the finding.', 'Three independent studies supported it.', 'An additional analysis confirmed the effect.'])
def test_supported_implicit_identity_assertions_without_registry_fail(text):
    draft,context,details=sample()
    draft['claims'][0]['claim_text']=text
    with pytest.raises(AssertionError):checker()(draft,context,details)

def test_supported_wording_cannot_add_variant_absent_citation():
    draft,context,details=sample()
    draft['claims'][0]['claim_text']='DEMO-GENE rs12345 was named.'
    with pytest.raises(AssertionError):checker()(draft,context,details)

@pytest.mark.parametrize('fault',[None,'question','claim','snapshot','id','status'])
def test_historical_reuse_only_accepts_matching_actual_abstention(tmp_path,fault):
    module=smoke_module()
    case={'name':'unanswerable','operation_key':'key','context_id':'context','search_id':'search','draft_id':'draft',
          'actual_result':{'id':'draft','context_id':'context','query_hash':module.input_hash(module.UNANSWERABLE),'status':'completed','answer_status':'insufficient','claims':[]}}
    report={'snapshot_id':'snapshot','evaluation_revision':'m08-live-v3','cases':[case]}
    if fault=='question':case['actual_result']['query_hash']=module.input_hash('Different question')
    if fault=='claim':case['actual_result']['claims']=[{'claim_text':'unsupported assertion'}]
    if fault=='snapshot':report['snapshot_id']='different'
    if fault=='id':case['actual_result']['id']='different'
    if fault=='status':case['actual_result']['status']='failed'
    path=tmp_path/'prior.json';path.write_text(json.dumps(report))
    if fault:
        with pytest.raises(AssertionError):module.historical_unanswerable(path,'snapshot')
    else:
        result=module.historical_unanswerable(path,'snapshot')
        assert result['draft_id']=='draft' and result['historical_reuse'] is True
        assert 'actual_result' not in result # Current HTTP readback must supply evidence again.

@pytest.mark.parametrize('fault',['foreign_id','wrong_quote','wrong_offset','unknown_support','numeric_failure','unselected_chunk','uncertain_charge','fabricated_count','too_many_calls','duplicate_citation','missing_evidence'])
def test_acceptance_blocks_corruption(fault):
    draft,context,details=copy.deepcopy(sample())
    if fault=='foreign_id':draft['citations'][0]['document_id']='other'
    if fault=='wrong_quote':draft['citations'][0]['quote']='Unreported evidence'
    if fault=='wrong_offset':draft['citations'][0]['source_start']=0
    if fault=='unknown_support':draft['citations'][0]['support_check']='unknown'
    if fault=='numeric_failure':draft['citations'][0]['numeric_check']='failed'
    if fault=='unselected_chunk':context['context_chunk_ids']=[]
    if fault=='uncertain_charge':draft['usage']['uncertain']=True
    if fault=='fabricated_count':draft['claims'][0]['count_summary_ids']=['invented']
    if fault=='too_many_calls':draft['usage']['generation_calls']=6
    if fault=='duplicate_citation':draft['citations'].append(draft['citations'][0])
    if fault=='missing_evidence':draft['evidence']=[]
    check=checker()
    with pytest.raises(AssertionError):check(draft,context,details)
