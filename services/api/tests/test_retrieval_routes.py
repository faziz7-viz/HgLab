from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.retrieval.providers import RetrievalError


def test_dense_routes_bound_validate_and_redact():
    from app.retrieval.routes import router_for, retrieval_error
    class Service:
        def submit(self,*args): raise RuntimeError('private passage and provider secret')
        def search(self,*args): raise RuntimeError('private question and credential')
    app=FastAPI()
    app.include_router(router_for(Service()))
    app.add_exception_handler(RetrievalError,lambda request,error:retrieval_error(error))
    with TestClient(app) as client:
        for path,body in [('/corpus-snapshots',{'chunk_set_ids':[str(uuid4())]}),('/dense/search',{'snapshot_id':str(uuid4()),'question':'Illustrative context'})]:
            url='/api/v1'+path
            assert client.post(url,json=body).status_code==422
            headers={'Idempotency-Key':str(uuid4())}
            assert client.post(url,json={**body,'workspace_id':str(uuid4())},headers=headers).status_code==422
            assert client.post(url,json=body,headers={**headers,'Origin':'https://attacker.example'}).status_code==403
            assert client.post(url,content='x'*9000,headers={**headers,'Content-Type':'application/json'}).status_code==422
            response=client.post(url,json=body,headers=headers)
            assert response.status_code==503
            assert response.json()['code']=='DENSE_UNAVAILABLE'
            assert 'private' not in response.text and 'credential' not in response.text
