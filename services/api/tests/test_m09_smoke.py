"""Independent M09 acceptance invariants, using explicit illustrative expectations."""
import copy
import importlib.util
from pathlib import Path
from uuid import uuid4
import pytest

PATH=Path(__file__).resolve().parents[3]/'scripts/m09_smoke.py'

def checker():
    assert PATH.exists(), 'M09 independent acceptance checker missing'
    spec=importlib.util.spec_from_file_location('m09_smoke',PATH)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.verify_assessment

def sample():
    identity=lambda:str(uuid4())
    aid,registry,dataset=identity(),identity(),identity()
    documents=[identity(),identity()]
    summaries=[]
    for unit,value in [('documents',2),('identified_studies',1),('analysis_records',1),('cohort_records',1),('unique_participants',None),('independent_studies',None)]:
        members=documents[:] if unit=='documents' else [identity() for _ in range(value or 0)]
        summaries.append({'id':identity(),'assessment_id':aid,'unit':unit,'scope':'illustrative_scenario_documents','document_ids':documents[:],
          'member_ids':members,'value':value,'unresolved_record_ids':[],'overlap_assessment':'unassessed','reason':'No established disjointness' if value is None else None,
          'method_version':'m09-counts-v1','snapshot_id':None,'evidence_registry_snapshot_id':registry,'statement':'Illustrative count statement'})
    return {'id':aid,'dataset_id':dataset,'draft_id':None,'context_id':None,'snapshot_id':None,'evidence_registry_snapshot_id':registry,'registry_revision':1,
      'basis':'illustrative','document_ids':documents,'summaries':summaries,'created_at':'2026-11-01T00:00:00Z'}

def test_expected_fixture_counts_pass():
    assert checker()(sample(),[2,1,1,1])['status']=='passed'

def test_unassessed_value_can_have_no_numeric_statement_but_keeps_reason():
    a=sample();a['summaries'][4]['statement']=None;a['summaries'][5]['statement']=None
    assert checker()(a,[2,1,1,1])['status']=='passed'

@pytest.mark.parametrize('fault',['wrong_value','duplicate_member','foreign_scope','foreign_assessment','foreign_registry','participants_summed','independence_total','missing_unit','duplicate_unit','boolean_count','wrong_expected','duplicate_document','missing_unknown_reason','missing_registry_pin','research_without_corpus','illustrative_with_corpus'])
def test_incorrect_count_basis_fails(fault):
    a=copy.deepcopy(sample()); s=a['summaries']; expected=[2,1,1,1]
    if fault=='wrong_value':s[1]['value']=3
    if fault=='duplicate_member':s[0]['member_ids']=[s[0]['member_ids'][0]]*2
    if fault=='foreign_scope':s[0]['document_ids']=[str(uuid4())]
    if fault=='foreign_assessment':s[0]['assessment_id']=str(uuid4())
    if fault=='foreign_registry':s[0]['evidence_registry_snapshot_id']=str(uuid4())
    if fault=='participants_summed':s[4]['value']=300
    if fault=='independence_total':s[5]['value']=2
    if fault=='missing_unit':s.pop()
    if fault=='duplicate_unit':s[0]['unit']='identified_studies'
    if fault=='boolean_count':s[1]['value']=True
    if fault=='wrong_expected':expected=[2,3,1,1]
    if fault=='duplicate_document':a['document_ids']=[a['document_ids'][0]]*2
    if fault=='missing_unknown_reason':s[4]['reason']=None
    if fault=='missing_registry_pin':
        a['evidence_registry_snapshot_id']=None
        for item in s:item['evidence_registry_snapshot_id']=None
    if fault=='research_without_corpus':
        a['basis']='explicit_reassessment'
        for item in s:item['scope']='included_context_documents'
    if fault=='illustrative_with_corpus':
        a['snapshot_id']=str(uuid4())
        for item in s:item['snapshot_id']=a['snapshot_id']
    check=checker()
    with pytest.raises(AssertionError):check(a,expected)


def rejection_checker():
    spec=importlib.util.spec_from_file_location('m09_smoke_rejection',PATH)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.reject_statement

@pytest.mark.parametrize('status',[400,404,409,422,502])
def test_semantic_rejection_does_not_pass_for_transport_or_source_error(status):
    from types import SimpleNamespace
    client=SimpleNamespace(post=lambda *a,**kw:SimpleNamespace(status_code=status,json=lambda:{'valid':False}))
    check=rejection_checker()
    with pytest.raises(AssertionError):check(client,str(uuid4()),'three independent studies',[])

def test_semantic_rejection_requires_explicit_false_after_successful_check():
    from types import SimpleNamespace
    for valid in (True,None,'false'):
        client=SimpleNamespace(post=lambda *a,**kw:SimpleNamespace(status_code=200,json=lambda:{'valid':valid}))
        with pytest.raises(AssertionError):rejection_checker()(client,str(uuid4()),'three independent studies',[])
    client=SimpleNamespace(post=lambda *a,**kw:SimpleNamespace(status_code=200,json=lambda:{'valid':False}))
    assert rejection_checker()(client,str(uuid4()),'three independent studies',[])['status']=='passed'
