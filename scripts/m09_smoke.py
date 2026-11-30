"""Opt-in actual local PostgreSQL/HTTP M09 acceptance; no model/provider calls.

Illustrative scenarios remain isolated from research. Research writes are only
source-backed proposals/agent assessment, never human attestation.
"""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
from uuid import UUID,uuid5,NAMESPACE_URL
import httpx

ROOT=Path(__file__).resolve().parents[1]
UNITS=('documents','identified_studies','analysis_records','cohort_records','unique_participants','independent_studies')
EXPECTED={'duplicate-reports':[2,1,1,1],'multiple-analyses':[1,1,3,1],'meta-analysis':[3,3,3,1],
          'unknown-overlap':[2,2,2,2],'historical-revision':[2,2,2,1]}

def verify_assessment(a,expected=None):
    """Independent cardinality/scope/unknown invariants; no production counter."""
    assert isinstance(a['evidence_registry_snapshot_id'],str) and a['evidence_registry_snapshot_id']
    assert (a['snapshot_id'] is None) == (a['basis']=='illustrative')
    assert len(a['document_ids'])==len(set(a['document_ids']))
    summaries={s['unit']:s for s in a['summaries']}
    assert len(a['summaries'])==6 and set(summaries)==set(UNITS)
    for unit,s in summaries.items():
        assert s['assessment_id']==a['id'] and s['evidence_registry_snapshot_id']==a['evidence_registry_snapshot_id']
        assert s['snapshot_id']==a['snapshot_id'] and set(s['document_ids'])==set(a['document_ids'])
        assert s['scope']==('illustrative_scenario_documents' if a['basis']=='illustrative' else 'included_context_documents')
        assert len(s['member_ids'])==len(set(s['member_ids'])) and len(s['unresolved_record_ids'])==len(set(s['unresolved_record_ids']))
        assert s['method_version']
        if unit in UNITS[-2:]:
            assert s['value'] is None and s['reason'] and s['overlap_assessment']=='unassessed'
        else:
            assert s['statement']
            assert type(s['value']) is int and s['value']>=0 and s['value']==len(s['member_ids'])
    assert set(summaries['documents']['member_ids'])==set(a['document_ids'])
    values=[summaries[unit]['value'] for unit in UNITS[:4]]
    if expected is not None:assert values==expected
    return {'status':'passed','counts':dict(zip(UNITS[:4],values)),'unique_participants':None,'independent_studies':None,
            'assessment_id':a['id'],'registry_snapshot_id':a['evidence_registry_snapshot_id'],'registry_revision':a['registry_revision']}

def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,indent=2)+'\n')

def key(name):return str(uuid5(NAMESPACE_URL,'human-genetics-m09-live-v1:'+name))

def exchange(client,path,body=None,operation=None):
    r=client.request('GET' if body is None else 'POST',path,json=body,headers={'Idempotency-Key':key(operation or path)} if body is not None else {})
    assert r.status_code in (200,201,202),f'Local M09 check returned HTTP{r.status_code}'
    return r.json()

def reject_statement(client,assessment,text,ids):
    r=client.post('/api/registry/validate-count',json={'assessment_id':assessment,'text':text,'count_summary_ids':ids})
    assert r.status_code==200, 'Semantic count validation did not complete successfully'
    assert r.json()['valid'] is False
    return {'status':'passed','http_status':r.status_code}

def live(output,draft_id):
    report=json.loads(output.read_text()) if output.exists() else {'milestone':'M09','started_at':datetime.now(timezone.utc).isoformat(),'draft_id':draft_id,'fixtures':{},'research':{},'status':'running'}
    assert report['draft_id']==draft_id
    report['status']='running';save(output,report)
    try:
        with httpx.Client(base_url='http://127.0.0.1:3000',headers={'Origin':'http://127.0.0.1:3000'},trust_env=False,timeout=45,follow_redirects=False)as client:
            prior_ids=[]
            for slug,expected in EXPECTED.items():
                report['checking_phase']='fixture:'+slug;save(output,report)
                view=exchange(client,'/api/registry/fixtures/'+slug,{})
                assert view['dataset']['kind']=='illustrative' and view['draft_id'] is None
                a=view['selected_assessment'];assert a['basis']=='illustrative'
                summary=verify_assessment(a,expected)
                pinned=exchange(client,'/api/registry/snapshots/'+a['evidence_registry_snapshot_id'])
                assert pinned['snapshot']['id']==a['evidence_registry_snapshot_id'] and pinned['snapshot']['dataset_id']==a['dataset_id']
                assert all(r['dataset_id']==a['dataset_id'] for r in pinned['records'])
                assert all(r['method']=='fixture_curated' and r['reviewer_id']=='illustrative-fixture' for r in pinned['reviews'])
                first=a['summaries'][0]
                valid=exchange(client,'/api/registry/validate-count',{'assessment_id':a['id'],'text':first['statement'],'count_summary_ids':[first['id']]})
                assert valid['valid'] is True
                rejection=reject_statement(client,a['id'],'three independent studies',[])
                reject_statement(client,a['id'],'three independent studies',[s['id'] for s in a['summaries']])
                reject_statement(client,a['id'],'999 identified studies',[next(s['id']for s in a['summaries']if s['unit']=='identified_studies')])
                if prior_ids:reject_statement(client,a['id'],first['statement'],[prior_ids[0]])
                prior_ids.append(first['id'])
                history=[]
                if slug=='historical-revision':
                    ordered=sorted(view['assessments'],key=lambda x:x['registry_revision'])
                    assert len(ordered)>=2
                    old=exchange(client,'/api/registry/assessments/'+ordered[0]['id'])
                    history.append(verify_assessment(old,[2,1,2,1]))
                    assert old['evidence_registry_snapshot_id']!=a['evidence_registry_snapshot_id']
                    assert exchange(client,'/api/registry/assessments/'+old['id'])==old
                report['fixtures'][slug]={'summary':summary,'count_validator_rejection':rejection,'history':history,'dataset_id':a['dataset_id'],'actual_assessment':a};save(output,report)

            report['checking_phase']='research_proposal_and_history';save(output,report)
            state=report['research'];view=exchange(client,'/api/registry/drafts/'+draft_id)
            assert view['dataset']['kind']=='research' and view['legacy_unassessed'] is True and view['original_assessment'] is None
            if 'initial_assessment' not in state:
                state['initial_assessment']=exchange(client,'/api/registry/assessments',{'draft_id':draft_id},'research-initial');save(output,report)
            first=state['initial_assessment'];verify_assessment(first,[1,0,0,0])
            assert first['snapshot_id']==view['snapshot_id']=='7672a950-1098-56b0-99e7-0e959b838510'
            if 'assertion' not in state:
                quote='the PNPLA3 model was most robust in the prediction of advanced and significant fibrosis when added to well-known clinical factors.'
                option=next(s for s in view['source_options'] if quote in s['text'])
                state['assertion']=exchange(client,'/api/registry/assertions',{'draft_id':draft_id,'chunk_id':option['chunk_id'],'source_span_id':option['source_span_id'],'quote':quote,'statement':'Proposed identity basis from this selected publication; human identity review has not occurred.'},'research-assertion');save(output,report)
            if 'study' not in state:
                state['study']=exchange(client,'/api/registry/records',{'draft_id':draft_id,'record_id':None,'expected_revision_id':None,'type':'study','data':{'label':'Proposed Paternostro 2021 investigation','design':None,'identity_basis':'Selected publication, proposed only pending human identity review.','potential_duplicate_ids':[]},'source_assertion_ids':[state['assertion']['id']],'identity_ambiguity':False},'research-study');save(output,report)
            if 'link' not in state:
                state['link']=exchange(client,'/api/registry/records',{'draft_id':draft_id,'record_id':None,'expected_revision_id':None,'type':'document_study','data':{'document_id':view['document_ids'][0],'study_id':state['study']['id']},'source_assertion_ids':[state['assertion']['id']],'identity_ambiguity':False},'research-link');save(output,report)
            if 'agent_review' not in state:
                study=state['study'];state['agent_review']=exchange(client,'/api/registry/reviews',{'draft_id':draft_id,'record_id':study['id'],'expected_revision_id':study['revision_id'],'decision':'uncertain','method':'agent_assessment','human_attestation':False,'reason':'Agent source-location check only; no human identity attestation has occurred.'},'research-agent-review');save(output,report)
            assert state['agent_review']['latest_review']['method']=='agent_assessment' and state['agent_review']['status']!='human_attested'
            if 'reassessment' not in state:
                state['reassessment']=exchange(client,'/api/registry/assessments',{'draft_id':draft_id},'research-after-proposal');save(output,report)
            revised=state['reassessment'];state['summary']=verify_assessment(revised,[1,0,0,0])
            assert revised['snapshot_id']==first['snapshot_id']
            assert revised['evidence_registry_snapshot_id']!=first['evidence_registry_snapshot_id']
            assert exchange(client,'/api/registry/assessments/'+first['id'])==first
            assert exchange(client,'/api/registry/assessments',{'draft_id':draft_id},'research-initial')==first
            study_count=next(s for s in revised['summaries'] if s['unit']=='identified_studies')
            assert state['study']['id'] in study_count['unresolved_record_ids'] or state['link']['id'] in study_count['unresolved_record_ids']
            reject_statement(client,revised['id'],'three independent studies',prior_ids)
            view=exchange(client,'/api/registry/drafts/'+draft_id)
            assert view['original_assessment'] is None and view['legacy_unassessed'] is True
            owned={state['study']['id'],state['link']['id']}
            assert not any(r['status'] in ('human_attested','fixture_curated') for r in view['records'] if r['id'] in owned)
            fixture_datasets={c['dataset_id'] for c in report['fixtures'].values()}
            assert all(r['dataset_id']==view['dataset']['id'] and r['dataset_id'] not in fixture_datasets for r in view['records'])
            state['original_history_unchanged']=True;state['human_attestation_performed']=False;state['fixture_research_isolation']='passed'
            report['status']='passed';report['finished_at']=datetime.now(timezone.utc).isoformat();save(output,report)
            print(json.dumps({'status':'passed','report':str(output),'fixtures':len(report['fixtures']),'research_assessment_id':revised['id'],'human_attestation_performed':False}))
    except Exception:
        report['status']='failed';report['safe_error']='Required local M09 check failed. Existing IDs retained; inspect before retry.';save(output,report)
        raise SystemExit('M09 live check failed; inspect sanitized report and server responses.') from None

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--live-local',action='store_true');parser.add_argument('--draft',type=UUID);parser.add_argument('--output',type=Path,default=ROOT/'.local/m09-smoke.json');args=parser.parse_args()
    if not args.live_local or not args.draft:parser.error('--live-local and an existing --draft UUID are required')
    live(args.output,str(args.draft))
