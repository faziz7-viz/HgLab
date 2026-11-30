from uuid import uuid4
import pytest
from test_evidence_service import evidence
from test_context_service import context
from test_hybrid_service import hybrid
from app.registry.service import RegistryService
from app.graph.service import GraphService
from app.graph.contracts import QueryInput
from app.graph.worker import run_event
from app.retrieval.providers import RetrievalError

class LocalDouble:
    def __init__(self): self.manifest=None; self.reads=0
    def write(self,workspace,dataset,snapshot,revision,manifest): self.manifest=manifest
    def read(self,workspace,dataset,snapshot,revision):
        self.reads+=1
        if self.manifest is None: raise RuntimeError()
        return self.manifest
    def query(self,workspace,dataset,snapshot,template,roots,allowed):
        edges=self.manifest['edges']
        if template=='overlap': edges=[e for e in edges if e['type']=='OVERLAP_ASSERTION' and {e['source'],e['target']}==set(roots)]
        return {e['id'] for e in edges},False
    def close(self): pass

def test_subset_projection_saved_retry_and_tamper(evidence, hybrid):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    view=registry.seed_fixture('documented-subset'); assessment=view['selected_assessment']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    prepared=service.enqueue(assessment['id'],uuid4())
    assert run_event(hybrid.settings,prepared['event']['id'],provider=fake)
    status=service.status(assessment['id']); assert status['state']=='ready'
    roots=[r['id'] for r in status['roots']['overlap']]
    query=QueryInput(assessment_id=assessment['id'],template='overlap',root_ids=roots,max_nodes=100)
    key=uuid4(); value=service.query(query,key)
    import os, json
    from pathlib import Path
    if os.getenv('M10_EXPORT_DIR'):
        Path(os.environ['M10_EXPORT_DIR'], 'graph-double-wire.json').write_text(json.dumps({'status':status,'result':value,'view':view,'snapshot_detail':registry.snapshot_detail(assessment['evidence_registry_snapshot_id'])},indent=2))
    assert len(value['edges'])==1 and value['edges'][0]['relation']=='subset'
    assert all(r['status']=='fixture_curated' for r in value['records'])
    reads=fake.reads
    assert service.query(query,key)==value and fake.reads==reads
    assert service.result(value['id'])==value
    fake.manifest['edges'][0]['record_id']=str(uuid4())
    assert service.status(assessment['id'])['state']=='unavailable'
    with pytest.raises(RetrievalError): service.query(QueryInput(assessment_id=assessment['id'],template='overlap',root_ids=roots,max_nodes=1),key)


def test_failure_retry_budget_and_explicit_recovery(evidence, hybrid):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    view=registry.seed_fixture('multiple-analyses'); aid=view['selected_assessment']['id']
    fake=LocalDouble(); service=GraphService(hybrid.settings,registry=registry,provider=fake)
    event=service.enqueue(aid,uuid4())['event']
    class Outage(LocalDouble):
        def write(self,*args): raise RuntimeError('outage')
    for attempt in range(1,4):
        assert not run_event(hybrid.settings,event['id'],provider=Outage())
        current=service.status(aid)['event']
        assert current['status']=='failed' and current['attempt']==attempt
        service.enqueue(aid,uuid4())
        if attempt<3:
            with registry.store.connect() as c: c.execute("UPDATE graph_events SET next_attempt_at=now()-interval '1 second' WHERE id=%s",(event['id'],))
    assert not run_event(hybrid.settings,event['id'],provider=fake)
    assert service.status(aid)['event']['attempt']==3


def test_concurrent_event_claim_is_one_attempt(evidence, hybrid):
    import threading
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']
    fake=LocalDouble(); service=GraphService(hybrid.settings,registry=registry,provider=fake)
    identity=service.enqueue(aid,uuid4())['event']['id']
    entered=threading.Event(); release=threading.Event()
    class Blocked(LocalDouble):
        def write(self,*args):
            entered.set(); assert release.wait(5); super().write(*args)
    blocked=Blocked(); result=[]
    thread=threading.Thread(target=lambda:result.append(run_event(hybrid.settings,identity,provider=blocked)))
    thread.start(); assert entered.wait(5)
    assert not run_event(hybrid.settings,identity,provider=LocalDouble())
    release.set(); thread.join(5)
    assert result==[True]
    assert service.status(aid)['event']['attempt']==1


def test_withdrawal_after_graph_write_never_creates_receipt(evidence, hybrid, monkeypatch):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']
    fake=LocalDouble(); service=GraphService(hybrid.settings,registry=registry,provider=fake)
    identity=service.enqueue(aid,uuid4())['event']['id']
    original=RegistryService._snapshot_detail; calls=0
    def withdrawn(self,c,snapshot):
        nonlocal calls
        calls+=1
        if calls==2: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        return original(self,c,snapshot)
    monkeypatch.setattr(RegistryService,'_snapshot_detail',withdrawn)
    assert not run_event(hybrid.settings,identity,provider=fake)
    with registry.store.connect() as c:
        assert c.execute('SELECT * FROM graph_receipts WHERE event_id=%s',(identity,)).fetchone() is None
        assert c.execute('SELECT status FROM graph_events WHERE id=%s',(identity,)).fetchone()['status']=='failed'


def test_snapshot_and_event_roll_back_together(evidence, hybrid):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    dataset=registry.seed_fixture('multiple-analyses')['dataset']['id']
    snapshot_id=None
    with pytest.raises(RuntimeError):
        with registry.store.connect() as c:
            registry.store.append_record(c,dataset,None,None,'study',{'label':'Rollback','design':None,'identity_basis':None,'potential_duplicate_ids':[]},[],False)
            snapshot=registry.store.snapshot(c,dataset); snapshot_id=snapshot['id']
            assert c.execute('SELECT id FROM graph_events WHERE snapshot_id=%s',(snapshot_id,)).fetchone()
            raise RuntimeError('rollback')
    with registry.store.connect() as c:
        assert c.execute('SELECT id FROM registry_snapshots WHERE id=%s',(snapshot_id,)).fetchone() is None
        assert c.execute('SELECT id FROM graph_events WHERE snapshot_id=%s',(snapshot_id,)).fetchone() is None


def test_head_advance_during_graph_read_is_stale(evidence, hybrid):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    view=registry.seed_fixture('multiple-analyses'); assessment=view['selected_assessment']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    identity=service.enqueue(assessment['id'],uuid4())['event']['id']
    assert run_event(hybrid.settings,identity,provider=fake)
    class Advance(LocalDouble):
        def __init__(self, manifest): self.manifest=manifest; self.reads=0
        def read(self,*args):
            if self.reads==0:
                with registry.store.connect() as c:
                    c.execute('UPDATE registry_datasets SET revision=revision+1 WHERE id=%s',(assessment['dataset_id'],))
            return super().read(*args)
    service.provider=Advance(fake.manifest)
    result=service.status(assessment['id'])
    assert result['state']=='stale'
    assert result['current_registry_revision']==assessment['registry_revision']+1


def test_graph_deadline_caps_nested_postgres_statement(hybrid):
    import time
    from psycopg import errors
    from app.graph.deadline import _deadline
    with hybrid.store.connect() as c:
        token=_deadline.set(time.monotonic()+0.1)
        try:
            with pytest.raises(errors.QueryCanceled): c.execute('SELECT pg_sleep(1)')
        finally: _deadline.reset(token)


def test_known_assessment_with_missing_source_is_not_found_conflict(evidence, hybrid, monkeypatch):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']
    monkeypatch.setattr(registry,'_get_assessment',lambda *args: (_ for _ in ()).throw(RetrievalError('NOT_FOUND')))
    with pytest.raises(RetrievalError) as caught: GraphService(hybrid.settings,registry=registry,provider=LocalDouble()).status(aid)
    assert caught.value.code=='GRAPH_SOURCE_UNAVAILABLE'


def test_invalid_scope_roots_and_bounded_query_inputs(evidence, hybrid):
    from pydantic import ValidationError
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    view=registry.seed_fixture('multiple-analyses'); aid=view['selected_assessment']['id']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    roots=service.status(aid)['roots']
    for kwargs in ({'max_nodes':0}, {'max_nodes':101}, {'max_nodes':True}, {'cypher':'MATCH (n) RETURN n'}, {'template':'MATCH (n)'}):
        values={'assessment_id':aid,'template':'shared_resource','root_ids':[roots['shared_resource'][0]['id']],'max_nodes':100}; values.update(kwargs)
        with pytest.raises(ValidationError): QueryInput(**values)
    for root_ids in ([str(uuid4())], [roots['meta_membership'][0]['id']]):
        with pytest.raises(RetrievalError) as caught: service.query(QueryInput(assessment_id=aid,template='shared_resource',root_ids=root_ids,max_nodes=100),uuid4())
        assert caught.value.code=='INVALID_REQUEST'
    with pytest.raises(RetrievalError) as caught: service.status(uuid4())
    assert caught.value.code=='NOT_FOUND'


def test_interrupted_processing_recovery_and_exhaustion(evidence, hybrid):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    identity=service.enqueue(aid,uuid4())['event']['id']
    with registry.store.connect() as c: c.execute("UPDATE graph_events SET status='processing',attempt=2 WHERE id=%s",(identity,))
    assert run_event(hybrid.settings,identity,provider=fake)
    assert service.status(aid)['event']['attempt']==3
    with registry.store.connect() as c: c.execute("UPDATE graph_events SET status='processing' WHERE id=%s",(identity,))
    assert not run_event(hybrid.settings,identity,provider=fake)
    assert service.status(aid)['event']['status']=='failed'


def test_completed_missing_projection_can_reconcile_without_resetting_attempt(evidence, hybrid):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    event=service.enqueue(aid,uuid4())['event']; assert run_event(hybrid.settings,event['id'],provider=fake)
    fake.manifest=None
    assert service.status(aid)['state']=='unavailable'
    retry=service.enqueue(aid,uuid4())['event']
    assert retry['status']=='pending' and retry['attempt']==1 and retry['id']==event['id']
    assert run_event(hybrid.settings,event['id'],provider=fake)
    assert service.status(aid)['state']=='ready'


def test_saved_history_revalidates_withdrawn_source(evidence, hybrid, monkeypatch):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    root=service.status(aid)['roots']['shared_resource'][0]['id']
    result=service.query(QueryInput(assessment_id=aid,template='shared_resource',root_ids=[root],max_nodes=100),uuid4())
    monkeypatch.setattr(registry,'_get_assessment',lambda *args: (_ for _ in ()).throw(RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')))
    with pytest.raises(RetrievalError) as caught: service.result(result['id'])
    assert caught.value.code=='GRAPH_SOURCE_UNAVAILABLE'


def test_overlap_no_edge_is_unknown_and_small_limit_is_truncated(evidence, hybrid):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('unknown-overlap')['selected_assessment']['id']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    event=service.enqueue(aid,uuid4())['event']; assert run_event(hybrid.settings,event['id'],provider=fake)
    roots=[r['id'] for r in service.status(aid)['roots']['overlap']]
    result=service.query(QueryInput(assessment_id=aid,template='overlap',root_ids=roots,max_nodes=100),uuid4())
    assert result['state']=='ready' and len(result['nodes'])==2 and result['edges']==[]
    assert 'overlap is unknown' in result['explanation'] and result['safe_to_sum'] is False
    limited=service.query(QueryInput(assessment_id=aid,template='overlap',root_ids=roots,max_nodes=1),uuid4())
    assert limited['state']=='truncated' and limited['truncated'] and len(limited['nodes'])==1


def test_saved_query_limit_refused_before_graph_read(evidence, hybrid):
    from psycopg.types.json import Jsonb
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    root=service.status(aid)['roots']['shared_resource'][0]['id']
    with registry.store.connect() as c:
        for _ in range(200):
            c.execute('INSERT INTO graph_results(id,workspace_id,assessment_id,key,request_hash,response_hash,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',(uuid4(),hybrid.settings.workspace_id,aid,uuid4(),'a','b',Jsonb({})))
    with pytest.raises(RetrievalError) as caught:
        service.query(QueryInput(assessment_id=aid,template='shared_resource',root_ids=[root],max_nodes=100),uuid4())
    assert caught.value.code=='GRAPH_LIMIT_REACHED' and fake.reads==0


def test_source_withdrawal_during_graph_read_fails_closed(evidence, hybrid, monkeypatch):
    registry=RegistryService(hybrid.settings,evidence=evidence); registry.store.initialize()
    aid=registry.seed_fixture('multiple-analyses')['selected_assessment']['id']; fake=LocalDouble()
    service=GraphService(hybrid.settings,registry=registry,provider=fake)
    event=service.enqueue(aid,uuid4())['event']; assert run_event(hybrid.settings,event['id'],provider=fake)
    original=registry._get_assessment; withdrawn=False
    def validate(*args):
        if withdrawn: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        return original(*args)
    class WithdrawDuringRead(LocalDouble):
        def __init__(self,manifest): self.manifest=manifest; self.reads=0
        def read(self,*args):
            nonlocal withdrawn
            withdrawn=True
            return super().read(*args)
    monkeypatch.setattr(registry,'_get_assessment',validate); service.provider=WithdrawDuringRead(fake.manifest)
    with pytest.raises(RetrievalError) as caught: service.status(aid)
    assert caught.value.code=='GRAPH_SOURCE_UNAVAILABLE'


@pytest.mark.parametrize("target_count", [101, 1])
def test_query_enforces_100_nodes_and_200_edges_with_sentinel(hybrid, monkeypatch, target_count):
    # Provider double supplies an intentionally over-limit projection to exercise
    # the public caps without seeding a large scientific corpus.
    aid, dataset, snapshot, root = (str(uuid4()) for _ in range(4))
    ids=[root]+[str(uuid4()) for _ in range(target_count)]
    nodes=[{'id':i,'type':'Cohort' if i==root else 'Analysis','record_revision_id':str(uuid4())} for i in ids]
    records=[{'id':n['id'],'revision_id':n['record_revision_id'],'type':'cohort' if n['id']==root else 'analysis',
              'data':{'canonical_name':'Resource'} if n['id']==root else {'label':'Analysis'},'status':'fixture_curated',
              'source_assertion_ids':[],'latest_review':None} for n in nodes]
    edges=[{'id':str(uuid4()),'type':'USES','source':root,'target':ids[1+(i%target_count)],'record_id':root,
            'record_revision_id':nodes[0]['record_revision_id'],'source_assertion_ids':[],'relation':None} for i in range(201)]
    detail={'records':records,'assertions':[],'reviews':[]}; scoped={'nodes':nodes,'edges':edges}
    assessment={'id':aid,'dataset_id':dataset,'evidence_registry_snapshot_id':snapshot,'registry_revision':1,'document_ids':[]}
    row={'id':dataset,'kind':'illustrative','label':'Fixture','revision':1}
    status={'state':'ready','projection_revision':1,'current_registry_revision':1,'warnings':[],'reason':None}
    class LargeProvider:
        def query(self,*args): return {e['id'] for e in edges},True
    service=GraphService(hybrid.settings,provider=LargeProvider())
    monkeypatch.setattr(service,'_status',lambda *args:(status,(assessment,detail,row,scoped)))
    monkeypatch.setattr(service,'_basis',lambda *args:(assessment,detail,row,scoped))
    result=service.query(QueryInput(assessment_id=aid,template='shared_resource',root_ids=[root],max_nodes=100),uuid4())
    assert result['state']=='truncated' and result['truncated']
    assert len(result['nodes'])==min(100,target_count+1)
    assert len(result['edges'])==200 if target_count==1 else len(result['edges'])<=200
    assert all(e['source'] in {n['id'] for n in result['nodes']} and e['target'] in {n['id'] for n in result['nodes']} for e in result['edges'])
