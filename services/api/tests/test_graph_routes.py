from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.graph.routes import router_for


def test_projection_post_dispatches_one_bounded_worker_after_enqueue():
    event_id,assessment,key=uuid4(),uuid4(),uuid4(); calls=[]
    class Service:
        settings=object()
        def enqueue(self,assessment_id,request_key):
            calls.append(('enqueue',assessment_id,request_key))
            return {'event':{'id':str(event_id),'status':'pending'},'status':{}}
    def worker(settings, identity): calls.append(('worker',identity))
    app=FastAPI(); app.include_router(router_for(Service(),worker=worker))
    with TestClient(app) as client:
        response=client.post('/api/v1/graph/projections',json={'assessment_id':str(assessment)},headers={'Idempotency-Key':str(key)})
    assert response.status_code==202
    assert calls==[('enqueue',assessment,key),('worker',event_id)]


def test_projection_reconcile_dispatches_processing_event_for_locked_recovery():
    event_id,assessment,key=uuid4(),uuid4(),uuid4(); calls=[]
    class Service:
        settings=object()
        def enqueue(self,*args): return {'event':{'id':str(event_id),'status':'processing'},'status':{}}
    app=FastAPI(); app.include_router(router_for(Service(),worker=lambda settings,identity:calls.append(identity)))
    with TestClient(app) as client:
        response=client.post('/api/v1/graph/projections',json={'assessment_id':str(assessment)},headers={'Idempotency-Key':str(key)})
    assert response.status_code==202 and calls==[event_id]
