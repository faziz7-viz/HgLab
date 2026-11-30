from uuid import uuid4
from test_hybrid_service import hybrid,prepared
from app.workflows.execution import ExecutionService

import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID
import pytest


def pure_trace_fixture():
    from test_m11_smoke import run_sample
    view=run_sample();base=datetime(2026,11,3,10,tzinfo=timezone.utc)
    row={'id':UUID(view['run_id']),'trace_id':UUID(view['trace']['id']),
         'created_at':base,'execution_started_at':base,'finished_at':base+timedelta(seconds=50),
         'input':{'question':'PRIVATE_TRACE_SENTINEL'},'source_revoked_at':None}
    attempts=[]
    for name,start,end in [('retrieve_dense',8,18),('retrieve_lexical',9,17),('extract_evidence',25,28),
                           ('draft_answer',30,32),('verify_citations',33,36),('finalize',40,42)]:
        attempts.append({'stage':name,'revision':1,'stage_status':'succeeded',
                         'started_at':base+timedelta(seconds=start),'completed_at':base+timedelta(seconds=end)})
    calls=[{'operation':'embedding','revision':1,'state':'received','submitted_at':base+timedelta(seconds=10),
            'received_at':base+timedelta(seconds=12),'input_tokens':20,'output_tokens':0,
            'actual_usd':.0000004,'reserved_usd':.0008,'response':{'secret':'PRIVATE_TRACE_SENTINEL'}}]
    stages=[{'stage':'retrieve_dense','revision':1,'payload':{'cached':False,
        'branch':{'hits':[{'chunk_id':str(UUID(int=91)),'rank':1,'text':'PRIVATE_TRACE_SENTINEL'}]}}}]
    return view,row,attempts,stages,calls


def pure_projection(parts):
    from app.workflows.trace import project_data
    return project_data(*parts,workspace_id=UUID(int=99))


def test_pure_trace_has_actual_parallel_times_and_nested_embedding_without_text():
    import json
    tree=pure_projection(pure_trace_fixture())
    assert 'PRIVATE_TRACE_SENTINEL' not in json.dumps(tree,default=str)
    by_name={node['name']:node for node in tree}
    assert by_name['embedding']['parent_run_id']==by_name['retrieve_dense']['id']
    assert by_name['retrieve_dense']['start_time']<by_name['retrieve_lexical']['start_time']<by_name['retrieve_dense']['end_time']
    assert by_name['embedding']['extra']['metadata']['input_tokens']==20
    assert by_name['retrieve_dense']['extra']['metadata']['candidate_ids']==[str(UUID(int=91))]
    assert all(node['inputs']==node['outputs']=={} for node in tree)


@pytest.mark.parametrize('version',['m08-v4','m08-v5'])
def test_trace_uses_saved_verification_policy(version):
    parts=pure_trace_fixture()
    parts[1]['profile']={'evidence':{'checker_version':version}}
    parts[3].append({'stage':'verify_citations','revision':1,'payload':{
        'claims':[{'verification_status':'supported'}],
        'citations':[{'checker_version':version}]}})
    node=next(n for n in pure_projection(parts) if n['name']=='verify_citations')
    assert node['extra']['metadata']['checker_version']==version


@pytest.mark.parametrize('field,value', [('execution_ms','PRIVATE_TRACE_SENTINEL'),('registry_revision',True),
    ('answer_status','PRIVATE_TRACE_SENTINEL'),('profile_id','PRIVATE_TRACE_SENTINEL')])
def test_pure_trace_rejects_untyped_root_values(field,value):
    parts=pure_trace_fixture();parts[0][field]=value
    with pytest.raises(ValueError):pure_projection(parts)


@pytest.mark.parametrize('field,value', [('generation_calls','PRIVATE_TRACE_SENTINEL'),('uncertain','false'),
    ('new_estimated_usd',float('nan')),('embedding_calls',True),('cost_status','PRIVATE_TRACE_SENTINEL')])
def test_pure_trace_rejects_untyped_usage_before_delivery(field,value):
    parts=pure_trace_fixture();parts[0]['usage'][field]=value
    with pytest.raises(ValueError):pure_projection(parts)


@pytest.mark.parametrize('fault', ['stage_name','stage_revision','negative_time','outside_parent','duplicate_stage',
                                  'raw_candidate_id','raw_cached','unknown_operation','missing_actual_timing'])
def test_pure_trace_rejects_unsafe_child_projection(fault):
    parts=pure_trace_fixture();_,row,attempts,stages,calls=parts
    if fault=='stage_name':attempts[-1]['stage']='PRIVATE_TRACE_SENTINEL'
    if fault=='stage_revision':attempts[-1]['revision']=True
    if fault=='negative_time':attempts[-1]['completed_at']=row['created_at']
    if fault=='outside_parent':calls[0]['received_at']=row['finished_at']
    if fault=='duplicate_stage':attempts.append(copy.deepcopy(attempts[-1]))
    if fault=='raw_candidate_id':stages[0]['payload']['branch']['hits'][0]['chunk_id']='PRIVATE_TRACE_SENTINEL'
    if fault=='raw_cached':stages[0]['payload']['cached']='PRIVATE_TRACE_SENTINEL'
    if fault=='unknown_operation':calls[0]['operation']='PRIVATE_TRACE_SENTINEL'
    if fault=='missing_actual_timing':calls[0]['submitted_at']=None
    with pytest.raises(ValueError):pure_projection(parts)


def test_pure_cached_retrieval_does_not_invent_embedding_span():
    parts=pure_trace_fixture();parts[0]['usage']['embedding_calls']=0;parts[4].clear()
    parts[3][0]['payload']['cached']=True
    tree=pure_projection(parts)
    assert not any(node['name']=='embedding' for node in tree)
    dense=next(node for node in tree if node['name']=='retrieve_dense')
    assert dense['extra']['metadata']['cached'] is True


def test_pure_settled_provider_child_does_not_report_a_remaining_reservation():
    tree=pure_projection(pure_trace_fixture())
    metadata=next(node for node in tree if node['name']=='embedding')['extra']['metadata']
    assert metadata['reserved_usd']==0 and metadata['uncertain_usd']==0
    assert metadata['new_estimated_usd']==.0000004 and metadata['uncertain'] is False


def test_pure_trace_passes_independent_structural_readback_checker():
    import importlib.util,json
    from pathlib import Path
    path=Path(__file__).resolve().parents[3]/'scripts/m11_live.py'
    spec=importlib.util.spec_from_file_location('independent_m11_trace_check',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    rows=json.loads(json.dumps(pure_projection(pure_trace_fixture()),default=lambda d:d.isoformat()))
    # Simulated server readback enrichment, observed in the actual M11 response.
    # Upload projection itself must not synthesize service-owned metadata.
    indexed={row['id']:row for row in rows}
    for row in rows:
        assert 'ls_run_depth' not in row['extra']['metadata']
        depth=0;parent=row.get('parent_run_id')
        while parent:
            depth+=1;parent=indexed[parent].get('parent_run_id')
        row['extra']['metadata']['ls_run_depth']=depth
    assert module.verify_trace_rows(rows,trace_id=rows[0]['id'],run_id=rows[0]['extra']['metadata']['run_id'],
                                    forbidden=['PRIVATE_TRACE_SENTINEL'])['empty_payloads'] is True


class PureDeliveryStore:
    def __init__(self):self.saved=[]
    def connect(self):return self
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def execute(self,query,args):self.saved.append(args)


def pure_delivery_service():
    from app.config import Settings
    settings=Settings(_env_file=None,database_url='postgresql://x:y@127.0.0.1:55432/test',
                      langsmith_enabled=True,langsmith_api_key='test-placeholder')
    return SimpleNamespace(settings=settings,store=PureDeliveryStore())


def test_pure_actual_sdk_wire_has_completed_empty_payloads_and_no_environment_text(monkeypatch):
    import json,requests
    from app.workflows import trace
    calls=[];tree=pure_projection(pure_trace_fixture())
    def capture(self,method,url,**kwargs):
        calls.append((method,json.loads(kwargs['data'])))
        response=requests.Response();response.status_code=200;response._content=b'{}';response.url=url
        return response
    monkeypatch.setattr(requests.Session,'request',capture)
    monkeypatch.setattr(trace,'project',lambda *_:tree)
    monkeypatch.setenv('LANGCHAIN_METADATA',json.dumps({'private':'PRIVATE_TRACE_SENTINEL'}))
    service=pure_delivery_service();tracer=trace.WorkflowTrace(service)
    try:assert tracer.deliver(tree[0]['extra']['metadata']['run_id'])=='submitted'
    finally:tracer.close()
    assert len(calls)==len(tree) and all(method=='POST' for method,_ in calls)
    assert 'PRIVATE_TRACE_SENTINEL' not in json.dumps(calls)
    assert all(body['inputs']==body['outputs']=={} and body['end_time'] for _,body in calls)
    assert all(set(body['extra'])=={'metadata'} for _,body in calls)
    assert isinstance(tracer.client.session,trace.TraceSession) and tracer.client.session.trust_env is False
    assert service.store.saved[-1][0]=='submitted'


def test_pure_invalid_projection_sends_zero_records_and_persists_failed(monkeypatch):
    from app.workflows import trace
    class Client:
        def create_run(self,**kwargs):raise AssertionError('Must not send')
    def invalid(*_):raise ValueError('PRIVATE_TRACE_SENTINEL')
    monkeypatch.setattr(trace,'project',invalid)
    service=pure_delivery_service()
    assert trace.WorkflowTrace(service,client=Client()).deliver(UUID(int=1))=='failed'
    assert service.store.saved[-1][0]=='failed'


def test_pure_delivery_deadline_stops_new_telemetry_without_rerunning_science(monkeypatch):
    from app.workflows import trace
    tree=pure_projection(pure_trace_fixture());sent=[]
    class Client:
        def create_run(self,**kwargs):sent.append(kwargs)
    ticks=iter([0,0,16])
    monkeypatch.setattr(trace,'project',lambda *_:tree)
    monkeypatch.setattr(trace.time,'monotonic',lambda:next(ticks))
    service=pure_delivery_service()
    assert trace.WorkflowTrace(service,client=Client()).deliver(UUID(int=1))=='failed'
    assert len(sent)==1 and service.store.saved[-1][0]=='failed'


class TraceRaw:
    def __init__(self,chunks):self.chunks=chunks;self.read_count=0;self.closed=False
    def stream(self,*args,**kwargs):
        for chunk in self.chunks:self.read_count+=1;yield chunk
    def close(self):self.closed=True
    def release_conn(self):pass


def trace_adapter(raw,*,redirect=False):
    import requests
    class Adapter(requests.adapters.BaseAdapter):
        def __init__(self):self.requests=[]
        def send(self,request,**kwargs):
            self.requests.append((request,kwargs));response=requests.Response()
            response.status_code=307 if redirect else 200;response.request=request;response.url=request.url
            if redirect:response.headers['Location']='https://unconfigured.invalid/receive'
            response.raw=raw
            return response
        def close(self):pass
    return Adapter()


def test_pure_trace_transport_rejects_redirects_without_forwarding_key():
    from app.workflows.trace import TraceSession
    raw=TraceRaw([b'{}']);adapter=trace_adapter(raw,redirect=True);session=TraceSession()
    session.mount('https://',adapter)
    try:
        with pytest.raises(Exception):session.post('https://api.smith.langchain.com/runs',headers={'x-api-key':'test-placeholder'})
        assert len(adapter.requests)==1 and raw.closed and raw.read_count==0
        assert adapter.requests[0][0].url=='https://api.smith.langchain.com/runs'
        assert session.trust_env is False
    finally:session.close()


@pytest.mark.parametrize('url', ['https://unconfigured.invalid/runs','http://api.smith.langchain.com/runs',
                                'https://api.smith.langchain.com/runs?redirect=other'])
def test_pure_trace_transport_rejects_unconfigured_url_before_sending(url):
    from app.workflows.trace import TraceSession
    adapter=trace_adapter(TraceRaw([b'{}']));session=TraceSession();session.mount('https://',adapter)
    try:
        with pytest.raises(ValueError):session.post(url)
        assert not adapter.requests
    finally:session.close()


def test_pure_trace_transport_bounds_ack_before_reading_remaining_bytes():
    from app.workflows.trace import TraceSession
    raw=TraceRaw([b'x'*4096]*100);adapter=trace_adapter(raw);session=TraceSession();session.mount('https://',adapter)
    try:
        with pytest.raises(ValueError):session.post('https://api.smith.langchain.com/runs')
        assert raw.read_count<=17 and raw.closed
    finally:session.close()


def test_pure_trace_aggregate_alarm_interrupts_blocked_inflight_delivery(monkeypatch):
    import time,signal
    from app.workflows import trace
    tree=pure_projection(pure_trace_fixture());sent=[]
    class Client:
        def create_run(self,**kwargs):sent.append(kwargs);time.sleep(.3)
    monkeypatch.setattr(trace,'project',lambda *_:tree)
    monkeypatch.setattr(trace,'DELIVERY_SECONDS',.03,raising=False)
    service=pure_delivery_service();started=time.monotonic()
    assert trace.WorkflowTrace(service,client=Client()).deliver(UUID(int=1))=='failed'
    assert time.monotonic()-started<.2 and len(sent)==1
    assert signal.getitimer(signal.ITIMER_REAL)==(0.,0.)


def test_pure_trace_optional_transport_cannot_bypass_fixed_session(monkeypatch):
    from app.workflows import trace
    tree=pure_projection(pure_trace_fixture())
    monkeypatch.setattr(trace,'project',lambda *_:tree)
    monkeypatch.setenv('LANGSMITH_USE_PYO3_CLIENT','1')
    constructed=[]
    def forbidden(**kwargs):constructed.append(kwargs);raise AssertionError('Alternate client must not be initialized')
    monkeypatch.setattr(trace,'Client',forbidden)
    service=pure_delivery_service();tracer=trace.WorkflowTrace(service)
    assert tracer.deliver(UUID(int=1))=='failed'
    assert service.store.saved[-1][0]=='failed' and constructed==[]


def test_pure_trace_cached_sdk_transport_setting_is_rejected_before_construction(monkeypatch):
    from langsmith.utils import get_env_var
    from app.workflows import trace
    tree=pure_projection(pure_trace_fixture());constructed=[]
    monkeypatch.setattr(trace,'project',lambda *_:tree)
    def forbidden(**kwargs):constructed.append(kwargs);raise AssertionError('Alternate transport')
    monkeypatch.setattr(trace,'Client',forbidden)
    get_env_var.cache_clear()
    try:
        monkeypatch.setenv('LANGSMITH_USE_PYO3_CLIENT','1')
        assert get_env_var('USE_PYO3_CLIENT')=='1'
        monkeypatch.delenv('LANGSMITH_USE_PYO3_CLIENT')
        assert trace.WorkflowTrace(pure_delivery_service()).deliver(UUID(int=1))=='failed'
        assert constructed==[]
    finally:get_env_var.cache_clear()


def test_pure_trace_late_last_call_cannot_report_submitted_when_alarm_is_delayed(monkeypatch):
    from contextlib import contextmanager
    from app.workflows import trace
    tree=pure_projection(pure_trace_fixture())[:1];clock=[0.]
    class Client:
        def create_run(self,**kwargs):clock[0]=16.
    @contextmanager
    def delayed_alarm():yield 15.
    monkeypatch.setattr(trace,'project',lambda *_:tree)
    monkeypatch.setattr(trace,'_delivery_deadline',delayed_alarm)
    monkeypatch.setattr(trace.time,'monotonic',lambda:clock[0])
    service=pure_delivery_service()
    assert trace.WorkflowTrace(service,client=Client()).deliver(UUID(int=1))=='failed'
    assert service.store.saved[-1][0]=='failed'


def test_trace_projection_is_validated_before_first_call_and_never_contains_input(hybrid):
    from psycopg.types.json import Jsonb
    from app.workflows.trace import WorkflowTrace
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        service.begin_stage(lease,'validate_scope',1);service.end_stage(lease,'validate_scope',1);service.finish(lease,'insufficient')
    with service.store.connect() as c:
        row=service.get(run_id);value=row['input'];value['question']='SECRET_SENTINEL';c.execute('UPDATE review_runs SET input=%s WHERE workspace_id=%s AND id=%s',(Jsonb(value),hybrid.settings.workspace_id,run_id))
    class Client:
        def __init__(self):self.calls=[]
        def create_run(self,**kwargs):self.calls.append(kwargs)
        def update_run(self,**kwargs):self.calls.append(kwargs)
    client=Client();trace=WorkflowTrace(service,client=client,enabled=True)
    assert trace.deliver(run_id)=='submitted'
    assert client.calls and 'SECRET_SENTINEL' not in str(client.calls)
    assert all(call.get('inputs',{})=={} and call.get('outputs',{})=={} for call in client.calls)
    assert client.calls[0]['name']=='evidence_review'
