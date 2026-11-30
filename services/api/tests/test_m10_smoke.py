"""Independent acceptance invariants; synthetic objects never replace live Neo4j."""
import copy
import importlib.util
from pathlib import Path
from uuid import uuid4
import pytest
PATH=Path(__file__).resolve().parents[3]/'scripts/m10_smoke.py'

def checker():
    assert PATH.exists(), 'M10 graph acceptance checker missing'
    spec=importlib.util.spec_from_file_location('m10_smoke',PATH)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.verify_graph

def sample():
    uid=lambda:str(uuid4())
    aid,ds,snap,doc,source=uid(),uid(),uid(),uid(),uid()
    left,right,edge=uid(),uid(),uid()
    def record(identity,kind,data):
        rev=uid();review={'id':uid(),'record_id':identity,'from_revision_id':uid(),'result_revision_id':rev,'method':'fixture_curated','reviewer_id':'illustrative-fixture','decision':'accept'}
        return {'id':identity,'revision_id':rev,'type':kind,'dataset_id':ds,'status':'fixture_curated','identity_ambiguity':False,'source_assertion_ids':[source],'latest_review':review,'data':data}
    records=[record(left,'cohort_use',{'analysis_id':uid(),'cohort_id':uid()}),record(right,'cohort_use',{'analysis_id':uid(),'cohort_id':uid()}),record(edge,'overlap_assertion',{'left_cohort_use_id':left,'right_cohort_use_id':right,'relation':'subset'})]
    nodes=[{'id':r['id'],'type':'CohortUse','record_revision_id':r['revision_id']} for r in records[:2]]
    result={'id':uid(),'assessment_id':aid,'dataset_id':ds,'evidence_registry_snapshot_id':snap,'registry_revision':8,'current_registry_revision':8,'projection_revision':8,
      'template':'overlap','root_ids':[left,right],'max_hops':2,'max_nodes':2,'returned_node_count':2,'nodes':nodes,
      'edges':[{'id':uid(),'type':'OVERLAP_ASSERTION','source':left,'target':right,'record_id':edge,'record_revision_id':records[2]['revision_id'],'source_assertion_ids':[source],'relation':'subset'}],
      'records':records,'assertions':[{'id':source,'dataset_id':ds,'document_id':doc,'quote':'Illustrative left sample is a subset of the right sample.'}], 'reviews':[r['latest_review'] for r in records],
      'state':'ready','truncated':False,'overlap_assessment':'unassessed','independent_studies':None,'unique_participants':None,'safe_to_sum':False,'explanation':'Illustrative subset; independence unknown.'}
    assessment={'id':aid,'dataset_id':ds,'evidence_registry_snapshot_id':snap,'registry_revision':8,'basis':'illustrative','document_ids':[doc]}
    return result,assessment

def test_documented_subset_is_still_not_safe_to_sum():
    result,assessment=sample()
    assert checker()(result,assessment)['status']=='passed'

@pytest.mark.parametrize('fault',['participants','independence','safe_sum','foreign_basis','foreign_source','foreign_endpoint','duplicate_node','too_many_nodes','too_many_hops','wrong_count','unreviewed_edge','wrong_actor','wrong_revision','wrong_direction','wrong_relation','missing_source','stale_as_ready','unavailable_with_nodes','duplicate_edge'])
def test_invalid_graph_evidence_fails(fault):
    r,a=copy.deepcopy(sample())
    if fault=='participants':r['unique_participants']=123
    if fault=='independence':r['independent_studies']=2
    if fault=='safe_sum':r['safe_to_sum']=True
    if fault=='foreign_basis':r['evidence_registry_snapshot_id']=str(uuid4())
    if fault=='foreign_source':r['assertions'][0]['document_id']=str(uuid4())
    if fault=='foreign_endpoint':r['edges'][0]['target']=str(uuid4())
    if fault=='duplicate_node':r['nodes'][1]['id']=r['nodes'][0]['id']
    if fault=='too_many_nodes':r['max_nodes']=1
    if fault=='too_many_hops':r['max_hops']=3
    if fault=='wrong_count':r['returned_node_count']=1
    if fault=='unreviewed_edge':r['records'][2]['status']='proposed'
    if fault=='wrong_actor':r['reviews'][2]['reviewer_id']='local-human-attested'
    if fault=='wrong_revision':r['edges'][0]['record_revision_id']=str(uuid4())
    if fault=='wrong_direction':r['edges'][0]['source'],r['edges'][0]['target']=r['edges'][0]['target'],r['edges'][0]['source']
    if fault=='wrong_relation':r['edges'][0]['relation']='explicitly_disjoint'
    if fault=='missing_source':r['assertions']=[]
    if fault=='stale_as_ready':r['current_registry_revision']=9
    if fault=='unavailable_with_nodes':r['state']='unavailable'
    if fault=='duplicate_edge':r['edges']*=2
    check=checker()
    with pytest.raises(AssertionError):check(r,a)
