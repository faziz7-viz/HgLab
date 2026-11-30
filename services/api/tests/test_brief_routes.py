import importlib
import json
from uuid import uuid4
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_brief_service import paper,context,evidence,hybrid

ORIGIN={'Origin':'http://127.0.0.1:3000'}


def test_brief_routes_exist_before_mounting_public_exports():
    assert importlib.util.find_spec('app.briefs.routes') is not None


@pytest.fixture
def client(paper):
    from app.briefs.routes import router_for
    app=FastAPI();app.include_router(router_for(paper['service']))
    with TestClient(app) as client:yield client


def key():return {**ORIGIN,'Idempotency-Key':str(uuid4())}


def test_http_create_replay_verify_export_and_exact_revision(client,paper):
    headers=key();created=client.post('/api/v1/briefs',json=paper['body'],headers=headers)
    assert created.status_code==201
    b=created.json()['brief'];replayed=client.post('/api/v1/briefs',json=paper['body'],headers=headers)
    assert replayed.status_code==200 and replayed.json()['reused'] and replayed.json()['brief']['revision_id']==b['revision_id']
    checked=client.post('/api/v1/briefs/'+b['id']+'/verify',json={'expected_revision_id':b['revision_id']},headers=key())
    assert checked.status_code==200 and checked.json()['brief']['status']=='verified'
    exported=client.post('/api/v1/briefs/'+b['id']+'/exports',json={'expected_revision_id':b['revision_id'],'format':'markdown','mode':'verified'},headers=key())
    assert exported.status_code==201
    artifact=exported.json()['export'];download=client.get('/api/v1/exports/'+artifact['id'],headers=ORIGIN)
    assert download.status_code==200 and download.json()==artifact
    assert download.headers['cache-control']=='no-store' and download.headers['x-content-type-options']=='nosniff'
    history=client.get('/api/v1/briefs/'+b['id']+'?revision='+b['revision_id'],headers=ORIGIN)
    assert history.status_code==200 and history.json()['revision_id']==b['revision_id']


@pytest.mark.parametrize('fault,expected',[('missing_key',422),('noncanonical_key',422),('foreign_origin',403),('oversize',413),('malformed',422),('duplicate_json_key',422),('unsupported_field',422)])
def test_admission_boundaries_do_not_create_a_brief(client,paper,fault,expected):
    headers=key();body=json.dumps(paper['body']);headers['Content-Type']='application/json'
    if fault=='missing_key':headers.pop('Idempotency-Key')
    if fault=='noncanonical_key':headers['Idempotency-Key']='1'
    if fault=='foreign_origin':headers['Origin']='https://example.com'
    if fault=='oversize':body=' '*32769
    if fault=='malformed':body='{'
    if fault=='duplicate_json_key':body='{"run_id":"'+paper['run_id']+'",'+body[1:]
    if fault=='unsupported_field':body=json.dumps({**paper['body'],'count':99})
    response=client.post('/api/v1/briefs',content=body,headers=headers)
    assert response.status_code==expected and set(response.json())=={'code','message','request_id','retryable'}
    with paper['service'].store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM briefs WHERE workspace_id=%s',(paper['settings'].workspace_id,)).fetchone()['n']==0


def test_unknown_or_duplicate_history_query_is_rejected(client,paper):
    b=client.post('/api/v1/briefs',json=paper['body'],headers=key()).json()['brief'];path='/api/v1/briefs/'+b['id']
    for query in ('?workspace_id='+str(uuid4()),'?revision='+b['revision_id']+'&revision='+b['revision_id'],'?revision=1'):
        assert client.get(path+query,headers=ORIGIN).status_code==422
    assert client.get('/api/v1/briefs/'+str(uuid4()),headers=ORIGIN).status_code==404
    assert client.get('/api/v1/exports/'+str(uuid4()),headers=ORIGIN).status_code==404


def test_post_commit_projection_failure_retains_key_for_replay(client,paper,monkeypatch):
    original=paper['service'].create
    def committed_then_failed(body,idempotency):
        original(body,idempotency)
        raise RuntimeError('private-secret must not appear')
    monkeypatch.setattr(paper['service'],'create',committed_then_failed)
    headers=key();failed=client.post('/api/v1/briefs',json=paper['body'],headers=headers)
    assert failed.status_code==503 and 'private-secret' not in failed.text
    monkeypatch.setattr(paper['service'],'create',original)
    recovered=client.post('/api/v1/briefs',json=paper['body'],headers=headers)
    assert recovered.status_code==200 and recovered.json()['reused']
    with paper['service'].store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM briefs WHERE workspace_id=%s',(paper['settings'].workspace_id,)).fetchone()['n']==1


def test_stalled_body_receive_is_bounded_without_service_mutation():
    import asyncio
    from app.briefs.routes import router_for
    class NeverCalled:
        def create(self,*args):raise AssertionError('Service must not be invoked')
    app=FastAPI();app.include_router(router_for(NeverCalled()))
    received=False;sent=[]
    async def receive():
        nonlocal received
        if not received:
            received=True
            return {'type':'http.request','body':b'{','more_body':True}
        await asyncio.Event().wait()
    async def send(message):sent.append(message)
    scope={'type':'http','http_version':'1.1','method':'POST','path':'/api/v1/briefs','raw_path':b'/api/v1/briefs','query_string':b'',
           'headers':[(b'origin',b'http://127.0.0.1:3000'),(b'content-type',b'application/json')],'scheme':'http','server':('127.0.0.1',8000),'client':('127.0.0.1',1)}
    async def check():
        async with asyncio.timeout(6):await app(scope,receive,send)
    asyncio.run(check())
    assert sent[0]['status']==503
    assert json.loads(sent[1]['body'])['code']=='OPERATION_TIMEOUT'


def test_http_resolution_is_bound_and_retirement_fences_late_request(client,paper):
    from test_brief_service import resolve_body
    headers=key();path='/api/v1/brief-operations/'+headers['Idempotency-Key']+'/resolve';body=resolve_body(paper,'create',paper['body'])
    assert client.post(path,json=body,headers=key()).status_code==422
    assert client.post(path,json=body,headers={**headers,'Origin':'https://example.com'}).status_code==403
    first=client.post(path,json=body,headers=headers)
    assert first.status_code==200 and first.json()['status']=='retired' and first.json()['receipt'] is None
    again=client.post(path,json=body,headers=headers);assert again.json()==first.json()
    rejected=client.post('/api/v1/briefs',json=paper['body'],headers=headers)
    assert rejected.status_code==409 and rejected.json()['code']=='OPERATION_RETIRED'
    assert client.post(path,json={**body,'body_sha256':'f'*64},headers=headers).status_code==409
