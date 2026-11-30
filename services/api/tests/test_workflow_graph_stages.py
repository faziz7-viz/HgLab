from uuid import uuid4
from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid, prepared, ask
from app.workflows.execution import ExecutionService


def test_unreviewed_empty_registry_is_not_assessable_without_graph_query(evidence,context,hybrid):
    from app.workflows.graph_stages import GraphStages
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot)
    source=context.create(search['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class NoGraph:
        def read(self,*args):raise AssertionError('unexpected graph egress')
        def query(self,*args):raise AssertionError('unexpected graph egress')
    graph=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence),provider=NoGraph())
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease)
        stage=GraphStages(graph);first=stage.check(lease,draft['id']);second=stage.check(lease,draft['id'])
        assert first==second and first['output']['coverage']=='not_assessable'
        assert first['output']['status']=='not_assessed' and first['output']['results']==[]


def test_graph_stage_selects_bounded_roots_and_reuses_saved_stage(hybrid,monkeypatch):
    from types import SimpleNamespace
    from app.workflows.graph_stages import GraphStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    # Isolate root-selection policy; real M10 proof is exercised in graph_service tests.
    from test_context_service import Reranker
    from app.context.service import ContextService
    from app.evidence.service import EvidenceService
    from test_evidence_service import Generator
    from app.registry.service import RegistryService
    from app.graph.service import GraphService
    ctx=ContextService(hybrid.settings,hybrid=hybrid,reranker=Reranker());evidence=EvidenceService(hybrid.settings,context=ctx,generator=Generator())
    source=ctx.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    graph=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence),provider=SimpleNamespace())
    nodes=[{'id':str(uuid4()),'type':typ} for typ in ['Cohort','Cohort','CohortUse','CohortUse','Analysis']]
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease)
        with service.store.connect() as c: pin=c.execute('SELECT assessment_id FROM registry_draft_pins WHERE workspace_id=%s AND draft_id=%s',(hybrid.settings.workspace_id,draft['id'])).fetchone()
        assessment={'id':str(pin['assessment_id']),'evidence_registry_snapshot_id':str(service.get(run_id)['registry_snapshot_id'])}
        monkeypatch.setattr(graph,'_basis',lambda *args:(assessment,{},None,{'nodes':nodes,'edges':[]}))
        calls=[]
        def status(_): return {'state':'ready'}
        def query(value,key):
            calls.append((value.template,[str(x) for x in value.root_ids],key))
            return {'id':str(uuid4()),'state':'ready','truncated':False}
        monkeypatch.setattr(graph,'status',status);monkeypatch.setattr(graph,'query',query)
        stages=GraphStages(graph);first=stages.check(lease,draft['id']);second=stages.check(lease,draft['id'])
        assert first==second and len(calls)==3 and first['output']['coverage']=='bounded_subset'
        assert [x[0] for x in calls]==['shared_resource','overlap','meta_membership']
        assert calls[0][1]==sorted(n['id'] for n in nodes if n['type']=='Cohort')[:1]


def test_graph_provider_checks_cancellation_before_and_after_each_read():
    import time,pytest
    from app.workflows.graph_stages import _GuardedProvider
    from app.workflows.service import ReviewError
    class Lease:
        def __init__(self):self.cancelled=False
        def guard(self):
            if self.cancelled:raise ReviewError('CANCEL_REQUESTED')
            return 100
    class Provider:
        def __init__(self,lease):self.lease=lease;self.calls=0
        def read(self,*args):self.calls+=1;self.lease.cancelled=True;return {}
    lease=Lease();provider=Provider(lease);guarded=_GuardedProvider(provider,lease,time.monotonic()+15)
    with pytest.raises(ReviewError,match='CANCEL_REQUESTED'):guarded.read('a')
    with pytest.raises(ReviewError,match='CANCEL_REQUESTED'):guarded.read('a')
    assert provider.calls==1


def test_graph_basis_timeout_records_unavailable_without_new_read(evidence,context,hybrid,monkeypatch):
    from app.workflows.graph_stages import GraphStages
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid);source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    graph=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence))
    monkeypatch.setattr(graph,'_basis',lambda *args:(_ for _ in ()).throw(TimeoutError()))
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease)
        result=GraphStages(graph).check(lease,draft['id'])['output']
        assert result['status']=='unavailable' and result['coverage']=='unavailable' and result['results']==[]
        assert result['warnings'][0]['code']=='GRAPH_UNAVAILABLE'


def test_graph_status_aggregation_never_promotes_partial_failure():
    from app.workflows.graph_stages import aggregate_status
    status='ready'
    for next_status in ('unavailable','truncated','stale','ready'):
        status=aggregate_status(status,next_status)
    assert status=='unavailable'
    assert aggregate_status('stale','truncated')=='truncated'


def test_unpaired_cohort_use_has_no_executable_root():
    from app.workflows.graph_stages import select_roots
    selections,omitted=select_roots({'Cohort':[],'CohortUse':[str(uuid4())],'Analysis':[]})
    assert not any(ids for _,ids in selections)


def test_graph_timeout_retains_previously_saved_proven_result(evidence,context,hybrid,monkeypatch):
    from uuid import NAMESPACE_URL,uuid5
    from psycopg.types.json import Jsonb
    from app.workflows.graph_stages import GraphStages
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid);source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    graph=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence))
    monkeypatch.setattr(graph,'_basis',lambda *args:(_ for _ in ()).throw(TimeoutError()))
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease);identity=uuid4()
        with service.store.connect() as c:
            pin=c.execute('SELECT assessment_id FROM registry_draft_pins WHERE workspace_id=%s AND draft_id=%s',(hybrid.settings.workspace_id,draft['id'])).fetchone()
            key=uuid5(NAMESPACE_URL,f'{hybrid.settings.workspace_id}:{run_id}:graph:shared_resource')
            c.execute('INSERT INTO graph_results(id,workspace_id,assessment_id,key,request_hash,response_hash,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',(identity,hybrid.settings.workspace_id,pin['assessment_id'],key,'a'*64,'b'*64,Jsonb({})))
        monkeypatch.setattr(graph,'result',lambda value:{'id':str(value),'assessment_id':str(pin['assessment_id']),'evidence_registry_snapshot_id':str(service.get(run_id)['registry_snapshot_id']),'registry_revision':0,'template':'shared_resource','root_ids':[]})
        result=GraphStages(graph).check(lease,draft['id'])['output']
        assert result['status']=='unavailable' and result['results']==[str(identity)]
