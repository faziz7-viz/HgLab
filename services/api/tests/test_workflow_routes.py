from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid,prepared
from app.workflows.execution import ExecutionService
import pytest


def test_run_routes_validate_admission_and_replay_terminal_events(evidence,context,hybrid):
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.routes import router_for
    from app.ingestion.routes import ImportBodyLimit
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    registry=RegistryService(hybrid.settings,evidence=evidence);graph=GraphService(hybrid.settings,registry=registry)
    app=FastAPI();app.add_middleware(ImportBodyLimit);app.include_router(router_for(service,evidence,registry,graph,checkpointer_probe=lambda:None))
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    with TestClient(app) as client:
        assert client.post('/api/v1/runs',json=body).status_code==422
        key=str(uuid4());headers={'Idempotency-Key':key}
        assert client.post('/api/v1/runs',json={**body,'workspace_id':str(uuid4())},headers=headers).status_code==422
        assert client.post('/api/v1/runs',json={**body,'include_open_targets':True},headers=headers).json()['code']=='INVALID_REQUEST'
        response=client.post('/api/v1/runs',json=body,headers=headers)
        assert response.status_code==202
        run_id=response.json()['run_id']
        assert client.post('/api/v1/runs',json=body,headers=headers).json()['reused'] is True
        status=client.get(f'/api/v1/runs/{run_id}').json()
        evidence_response=client.get(f'/api/v1/runs/{run_id}/evidence').json()
        overlap=client.get(f'/api/v1/runs/{run_id}/overlap').json()
        assert status['status']=='queued' and evidence_response['availability']=='pending'
        assert client.get(f'/api/v1/runs/{run_id}',headers={'Origin':'https://attacker.example'}).status_code==422
        assert client.get(f'/api/v1/runs/{run_id}/events',headers={'Origin':'https://attacker.example'}).status_code==422
        import os,json
        if os.getenv('M11_HTTP_EXPORT'):
            from pathlib import Path
            Path(os.environ['M11_HTTP_EXPORT']).write_text(json.dumps({'create':response.json(),'run':status,'evidence':evidence_response,'overlap':overlap}))
        cancelled=client.post(f'/api/v1/runs/{run_id}/cancel')
        assert cancelled.status_code==202 and cancelled.json()['run']['status']=='cancelled'
        replay=client.get(f'/api/v1/runs/{run_id}/events').text
        assert 'event: cancelled' in replay and 'id: 1' in replay
        assert client.get(f'/api/v1/runs/{run_id}/events?after=2').status_code==409
        assert client.get(f'/api/v1/runs/{run_id}/events?after=2',headers={'Last-Event-ID':'0'}).status_code==200
        assert client.get(f'/api/v1/runs/{run_id}/events?after=0',headers={'Last-Event-ID':'1'}).text==''
        assert client.get(f'/api/v1/runs/{run_id}/events',headers={'Last-Event-ID':'-1'}).status_code==409
        assert client.post('/api/v1/runs',content=b'x'*160001,headers={'Content-Type':'application/json',**headers}).status_code==413


def test_main_app_mounts_run_routes(evidence,context,hybrid):
    from app.main import create_app
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    registry=RegistryService(hybrid.settings,evidence=evidence)
    app=create_app(hybrid.settings,hybrid=hybrid,context=context,evidence=evidence,registry=registry,reviews=service)
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    with TestClient(app) as client:
        response=client.post('/api/v1/runs',json=body,headers={'Idempotency-Key':str(uuid4())})
        assert response.status_code==202
        assert client.get(response.json()['status_url']).json()['status']=='queued'


@pytest.mark.parametrize('at_rotation',[False,True])
def test_sse_drains_terminal_event_committed_between_batch_and_status(evidence,context,hybrid,monkeypatch,at_rotation):
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.routes import router_for
    if at_rotation:
        from types import SimpleNamespace
        from app.workflows import routes
        clock=iter([0,1,61,61])
        monkeypatch.setattr(routes,'time',SimpleNamespace(monotonic=lambda:next(clock,61)))
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    body={'question':'SSE race','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    run_id=service.admit(body,uuid4())['run_id']
    from app.workflows.service import append_event
    with service.store.connect() as c:
        append_event(c,hybrid.settings.workspace_id,run_id,'warning','queued',code='WORKER_INTERRUPTED')
    registry=RegistryService(hybrid.settings,evidence=evidence)
    app=FastAPI();app.include_router(router_for(service,evidence,registry,GraphService(hybrid.settings,registry=registry),checkpointer_probe=lambda:None))
    original=service.events;called=[]
    def transition(identity,after=0):
        batch=original(identity,after)
        if not called:
            called.append(True);service.cancel(identity)
        return batch
    monkeypatch.setattr(service,'events',transition)
    with TestClient(app) as client:
        response=client.get(f'/api/v1/runs/{run_id}/events')
        assert response.status_code==200 and response.text.count('event: cancelled')==1
        assert client.get(f'/api/v1/runs/{run_id}/events',headers={'Last-Event-ID':'2'}).text==''
