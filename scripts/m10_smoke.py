"""Independent M10 graph invariants and opt-in actual local Neo4j acceptance.

Synthetic test objects exercise this checker only; live acceptance must use real
PostgreSQL, Neo4j and HTTP with clearly labeled server-owned fixture datasets.
"""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
NODE_TYPES={'Document':'document','Study':'study','Analysis':'analysis','Cohort':'cohort','CohortUse':'cohort_use'}
EDGE_RECORDS={'REPORTS':'document_study','HAS_ANALYSIS':'analysis','USES':'cohort_use','FROM_RESOURCE':'cohort_use','OVERLAP_ASSERTION':'overlap_assertion','INCLUDES_ANALYSIS':'meta_membership'}

def verify_graph(r,a):
    """Independently check returned evidence, without calling production logic."""
    assert r['assessment_id']==a['id'] and r['dataset_id']==a['dataset_id']
    assert r['evidence_registry_snapshot_id']==a['evidence_registry_snapshot_id']
    assert r['registry_revision']==a['registry_revision']
    assert r['independent_studies'] is None and r['unique_participants'] is None
    assert r['safe_to_sum'] is False and r['overlap_assessment']=='unassessed'
    assert r['explanation'] and r['max_hops']==2
    assert type(r['max_nodes']) is int and 1<=r['max_nodes']<=100
    assert r['returned_node_count']==len(r['nodes'])<=r['max_nodes'] and len(r['edges'])<=200
    nodes={n['id']:n for n in r['nodes']};edges={e['id']:e for e in r['edges']}
    assert len(nodes)==len(r['nodes']) and len(edges)==len(r['edges'])
    records={v['id']:v for v in r['records']};assertions={v['id']:v for v in r['assertions']};reviews={v['id']:v for v in r['reviews']}
    assert len(records)==len(r['records']) and len(assertions)==len(r['assertions']) and len(reviews)==len(r['reviews'])
    if r['state'] in ('unavailable','unprepared','pending','failed'):
        assert not nodes and not edges and not records and not assertions and not reviews
        assert r['projection_revision'] is None
    else:
        assert r['projection_revision']==r['registry_revision']
        if r['current_registry_revision']>r['registry_revision']:assert r['state']=='stale'
        if r['truncated']:assert r['state'] in ('truncated','stale')
        if r['state']=='truncated':assert r['truncated'] is True
    illustrative=a['basis']=='illustrative'
    status,method,actor=('fixture_curated','fixture_curated','illustrative-fixture') if illustrative else ('human_attested','human_attestation','local-human-attested')
    for assertion in assertions.values():
        assert assertion['dataset_id']==a['dataset_id'] and assertion['document_id'] in a['document_ids'] and assertion['quote']
    for record in records.values():
        assert record['dataset_id']==a['dataset_id'] and record['status']==status and record['identity_ambiguity'] is False
        assert record['source_assertion_ids'] and all(i in assertions for i in record['source_assertion_ids'])
        review=record['latest_review'];assert review and reviews.get(review['id'])==review
        assert review['record_id']==record['id'] and review['result_revision_id']==record['revision_id']
        assert review['method']==method and review['reviewer_id']==actor and review['decision']=='accept'
        if record['type']=='study':assert not record['data']['potential_duplicate_ids']
    for node in nodes.values():
        assert node['type'] in NODE_TYPES
        if node['type']=='Document':assert node['id'] in a['document_ids'] and node['record_revision_id'] is None
        else:
            record=records[node['id']]
            assert record['type']==NODE_TYPES[node['type']] and node['record_revision_id']==record['revision_id']
    for edge in edges.values():
        assert edge['type'] in EDGE_RECORDS and edge['source'] in nodes and edge['target'] in nodes
        record=records[edge['record_id']];data=record['data'];kind=edge['type']
        assert record['type']==EDGE_RECORDS[kind] and edge['record_revision_id']==record['revision_id']
        assert set(edge['source_assertion_ids'])==set(record['source_assertion_ids'])
        pair={'REPORTS':lambda:(data['document_id'],data['study_id']),
              'HAS_ANALYSIS':lambda:(data['study_id'],record['id']),
              'USES':lambda:(data['analysis_id'],record['id']),
              'FROM_RESOURCE':lambda:(record['id'],data['cohort_id']),
              'OVERLAP_ASSERTION':lambda:(data['left_cohort_use_id'],data['right_cohort_use_id']),
              'INCLUDES_ANALYSIS':lambda:(data['parent_analysis_id'],data['member_analysis_id'])}[kind]()
        assert pair==(edge['source'],edge['target'])
        assert edge['relation']==(data['relation'] if kind=='OVERLAP_ASSERTION' else None)
    return {'status':'passed','result_id':r['id'],'assessment_id':a['id'],'state':r['state'],'nodes':len(nodes),'edges':len(edges),'truncated':r['truncated'],'safe_to_sum':False}


def live(output):
    import json,subprocess,sys,time
    from datetime import datetime,timezone
    from uuid import uuid4,uuid5,NAMESPACE_URL
    import httpx
    sys.path.insert(0,str(ROOT/'services/api'))
    from app.config import Settings
    from neo4j import GraphDatabase,READ_ACCESS
    settings=Settings()
    assert settings.neo4j_enabled
    report=json.loads(output.read_text()) if output.exists() else {'milestone':'M10','status':'running','started_at':datetime.now(timezone.utc).isoformat(),'scenarios':{}}
    report['status']='running'
    execution_id=str(uuid4());report['execution_id']=execution_id
    def save():
        output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2)+'\n')
    def key(name):
        # Each acceptance execution makes fresh relationship/outage queries;
        # deliberate repeated calls within this execution still verify idempotency.
        if name.startswith('query:'):name=execution_id+':'+name
        return str(uuid5(NAMESPACE_URL,'human-genetics-m10-live-v1:'+name))
    def phase(name):report['checking_phase']=name;save()
    def request(client,path,body=None,operation=None):
        r=client.request('GET' if body is None else 'POST',path,json=body,headers={'Idempotency-Key':key(operation or path)} if body is not None else {})
        assert r.status_code in ((200,) if body is None or path.endswith('/query') else (200,202)),f'HTTP{r.status_code} in {report["checking_phase"]}'
        return r.json()
    def rows(a):
        scope=f'{settings.workspace_id}:{a["dataset_id"]}:{a["evidence_registry_snapshot_id"]}'
        with GraphDatabase.driver(settings.neo4j_uri,auth=(settings.neo4j_username,settings.neo4j_password.get_secret_value()),telemetry_disabled=True,max_transaction_retry_time=0,connection_timeout=3,connection_acquisition_timeout=3) as driver:
            with driver.session(database=settings.neo4j_database,default_access_mode=READ_ACCESS) as session:
                with session.begin_transaction(timeout=5) as tx:
                    nodes=[{'properties':dict(x['p']),'labels':sorted(x['labels'])} for x in tx.run('MATCH(n:M10Node {scope:$scope}) RETURN properties(n) AS p,labels(n) AS labels ORDER BY n.id LIMIT 401',scope=scope)]
                    edges=[{'properties':dict(x['p']),'type':x['type'],'source':x['source'],'target':x['target'],'target_scope':x['target_scope']} for x in tx.run('MATCH(a:M10Node {scope:$scope})-[e]->(b) RETURN properties(e) AS p,type(e) AS type,a.id AS source,b.id AS target,b.scope AS target_scope ORDER BY e.id LIMIT 401',scope=scope)]
                    projections=[dict(x['p']) for x in tx.run('MATCH(p:M10Projection {scope:$scope}) RETURN properties(p) AS p',scope=scope)]
        assert len(nodes)<=400 and len(edges)<=400 and len(projections)==1
        assert len({x['properties']['id'] for x in nodes})==len(nodes) and len({x['properties']['id'] for x in edges})==len(edges)
        assert all(x['target_scope']==scope for x in edges)
        assert all(x['properties']['kind'] in x['labels'] for x in nodes)
        assert projections[0]['revision']==a['registry_revision']
        return {'nodes':nodes,'edges':edges,'projections':projections}
    def project(client,a,name):
        operation=request(client,'/api/graph/projections',{'assessment_id':a['id']},name)
        assert operation['event']['evidence_registry_snapshot_id']==a['evidence_registry_snapshot_id']
        end=time.monotonic()+45
        while True:
            s=request(client,'/api/graph/assessments/'+a['id'])
            assert s['assessment_id']==a['id'] and s['evidence_registry_snapshot_id']==a['evidence_registry_snapshot_id']
            if s['event'] and s['event']['status']=='completed' and s['state'] in ('ready','stale'):return s
            assert not(s['event'] and s['event']['status']=='failed'),'Actual projection worker failed'
            assert time.monotonic()<end,'Actual projection did not reconcile within acceptance bound'
            time.sleep(.4)
    def query(client,a,template,roots,limit,name):
        result=request(client,'/api/graph/query',{'assessment_id':a['id'],'template':template,'root_ids':roots,'max_nodes':limit},name)
        verify_graph(result,a)
        return result
    save()
    try:
        with httpx.Client(base_url='http://127.0.0.1:3000',headers={'Origin':'http://127.0.0.1:3000'},trust_env=False,timeout=40,follow_redirects=False) as client:
            views={}
            for slug in ('multiple-analyses','documented-subset','unknown-overlap','meta-analysis','historical-revision'):
                phase('prepare:'+slug)
                view=request(client,'/api/registry/fixtures/'+slug,{})
                assert view['dataset']['kind']=='illustrative'
                views[slug]=view;a=view['selected_assessment']
                state=project(client,a,'projection:'+a['id'])
                report['scenarios'].setdefault(slug,{})['projection']={'event_id':state['event']['id'],'assessment_id':a['id'],'snapshot':a['evidence_registry_snapshot_id'],'revision':a['registry_revision']}
                save()
            for slug,template in [('multiple-analyses','shared_resource'),('documented-subset','overlap'),('unknown-overlap','overlap'),('meta-analysis','meta_membership')]:
                phase('query:'+slug);view=views[slug];a=view['selected_assessment'];records=view['records']
                if template=='shared_resource':roots=[next(r['id'] for r in records if r['type']=='cohort')]
                elif slug=='documented-subset':
                    subset=next(r for r in records if r['type']=='overlap_assertion' and r['data']['relation']=='subset' and r['status']=='fixture_curated')
                    roots=[subset['data']['left_cohort_use_id'],subset['data']['right_cohort_use_id']]
                elif template=='overlap':roots=[r['id'] for r in records if r['type']=='cohort_use'];assert len(roots)==2
                else:roots=[next(r['data']['parent_analysis_id'] for r in records if r['type']=='meta_membership')]
                result=query(client,a,template,roots,100,'query:'+slug)
                assert result['state']=='ready' and not result['truncated']
                if slug=='multiple-analyses':
                    assert len(result['nodes'])==7 and len(result['edges'])==6
                    assert sum(n['type']=='Analysis' for n in result['nodes'])==3
                    assert not any(e['type']=='OVERLAP_ASSERTION' for e in rows(a)['edges'])
                elif slug=='documented-subset':
                    assert len(result['edges'])==1 and result['edges'][0]['relation']=='subset'
                    assert (result['edges'][0]['source'],result['edges'][0]['target'])==tuple(roots)
                    assert not any(e['properties'].get('relation')=='explicitly_disjoint' for e in rows(a)['edges'])
                elif slug=='unknown-overlap':assert len(result['nodes'])==2 and not result['edges']
                else:assert len(result['nodes'])==3 and len(result['edges'])==2 and all(e['type']=='INCLUDES_ANALYSIS' for e in result['edges'])
                assert request(client,'/api/graph/results/'+result['id'])==result
                assert query(client,a,template,roots,100,'query:'+slug)==result
                report['scenarios'][slug].update({'result':result,'verification':verify_graph(result,a),'keyed_history_unchanged':True});save()

            phase('actual-event-replay');a=views['multiple-analyses']['selected_assessment'];scenario=report['scenarios']['multiple-analyses']
            if not scenario.get('replay_passed'):
                assert not scenario.get('replay_started'),'Ambiguous previous replay; inspect preserved event before another attempt'
                before=rows(a);scenario['replay_started']=True;scenario['before_replay_rows']=before;save()
                p=subprocess.run(['uv','run','--project',str(ROOT/'services/api'),'python','-m','app.graph.worker','--replay-event',scenario['projection']['event_id']],cwd=ROOT/'services/api',capture_output=True,timeout=40)
                assert p.returncode==0,'Actual event replay failed; provider output suppressed'
                assert rows(a)==before,'Event replay changed canonical Neo4j row sets'
                scenario['replay_passed']=True;save()

            phase('actual-truncation');base_result=scenario['result']
            truncated=query(client,a,'shared_resource',base_result['root_ids'],2,'query:truncation')
            assert truncated['truncated'] and truncated['state']=='truncated' and len(truncated['nodes'])==2
            report['truncation']=verify_graph(truncated,a);save()

            phase('historical-stale-basis');view=views['historical-revision']
            oldest=min(view['assessments'],key=lambda x:x['registry_revision'])
            old=request(client,'/api/registry/assessments/'+oldest['id']);state=project(client,old,'projection:'+old['id'])
            assert state['state']=='stale' and state['current_registry_revision']>state['registry_revision']
            root=state['roots']['shared_resource'][0]['id']
            old_result=query(client,old,'shared_resource',[root],100,'query:historical')
            assert old_result['state']=='stale';assert request(client,'/api/graph/results/'+old_result['id'])==old_result
            report['historical']=verify_graph(old_result,old);save()

            phase('actual-stopped-Neo4j')
            try:
                p=subprocess.run([sys.executable,str(ROOT/'scripts/local_neo4j.py'),'stop'],cwd=ROOT,capture_output=True,timeout=65)
                assert p.returncode==0,'Owned Neo4j stop failed'
                status=request(client,'/api/graph/assessments/'+a['id'])
                assert status['state']=='unavailable' and status['projection_revision'] is None
                offline=query(client,a,'shared_resource',base_result['root_ids'],100,'query:actual-outage')
                assert offline['state']=='unavailable' and not offline['nodes'] and not offline['edges']
                assert request(client,'/api/graph/results/'+base_result['id'])==base_result
                report['actual_outage']={'status':'passed','query':verify_graph(offline,a),'saved_historical_result_unchanged':True};save()
            finally:
                p=subprocess.run([sys.executable,str(ROOT/'scripts/local_neo4j.py'),'start'],cwd=ROOT,capture_output=True,timeout=65)
                assert p.returncode==0,'Owned Neo4j restart failed; inspect private lifecycle logs'
            phase('restart-and-revalidate')
            state=request(client,'/api/graph/assessments/'+a['id']);assert state['state']=='ready'
            assert rows(a)==scenario['before_replay_rows'];report['restart_reconciled']='passed'
            phase('existing-research-regression')
            real=request(client,'/api/registry/drafts/f54ae132-7365-4978-97ff-e2b4414dbf45')
            assert real['legacy_unassessed'] and real['original_assessment'] is None
            draft=request(client,'/api/evidence-drafts/f54ae132-7365-4978-97ff-e2b4414dbf45')
            assert len(draft['citations'])==1 and any(c['verification_status']=='supported' for c in draft['claims'])
            report['research_human_attestation_performed']=False;report['provider_calls']=0
            report['status']='passed';report['finished_at']=datetime.now(timezone.utc).isoformat();save()
            print(json.dumps({'status':report['status'],'report':str(output),'actual_neo4j_replay':True,'actual_outage':True,'human_attestation_performed':False}))
    except Exception as exc:
        report['status']='failed';report['safe_error']='Required actual M10 acceptance failed; preserve IDs and inspect the phase before retry.';save()
        raise SystemExit(f'M10 acceptance failed during {report.get("checking_phase")}; inspect sanitized report. {type(exc).__name__}') from None

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--live-local',action='store_true');parser.add_argument('--output',type=Path,default=ROOT/'.local/m10-smoke.json');args=parser.parse_args()
    if not args.live_local:parser.error('--live-local required; no provider calls or research human attestations')
    live(args.output)
