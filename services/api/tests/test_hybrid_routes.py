from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.retrieval.providers import RetrievalError


def test_hybrid_routes_close_validate_redact_and_limit_requests():
    from app.retrieval.hybrid_routes import router_for, hybrid_error
    class Service:
        def submit(self, *args):
            raise RuntimeError('private provider passage secret')
        def search(self, *args):
            raise RuntimeError('private question credential')
    app = FastAPI()
    app.include_router(router_for(Service()))
    app.add_exception_handler(RetrievalError, lambda request, error: hybrid_error(error))
    with TestClient(app) as client:
        for path, payload in [('/snapshots', {'dense_snapshot_id': str(uuid4())}), ('/search', {'snapshot_id': str(uuid4()), 'question': 'Illustrative context', 'filters': {}, 'parameters': {}})]:
            url = '/api/v1/hybrid' + path
            headers = {'Idempotency-Key': str(uuid4())}
            assert client.post(url, json=payload).status_code == 422
            assert client.post(url, json={**payload, 'external_context': True}, headers=headers).status_code == 422
            assert client.post(url, json=payload, headers={**headers, 'Origin': 'https://attacker.example'}).status_code == 403
            assert client.post(url, content='x' * 9000, headers={**headers, 'Content-Type': 'application/json'}).status_code == 422
            response = client.post(url, json=payload, headers=headers)
            assert response.status_code == 503 and response.json()['code'] == 'HYBRID_UNAVAILABLE'
            assert 'private' not in response.text and 'secret' not in response.text


def test_hybrid_routes_reject_extra_filters_and_noninteger_settings():
    from app.retrieval.hybrid_routes import router_for
    from app.retrieval.routes import retrieval_error
    app = FastAPI()
    app.include_router(router_for(object()))
    app.add_exception_handler(RetrievalError, lambda request, error: retrieval_error(error))
    with TestClient(app) as client:
        for changes in [{'filters': {'external_context': True}}, {'parameters': {'rrf_k': True}}, {'parameters': {'dense_top_k': 41}}, {'parameters': {'rrf_k': '60'}}, {'parameters': {'lexical_top_k': 2.0}}]:
            response = client.post('/api/v1/hybrid/search', json={'snapshot_id': str(uuid4()), 'question': 'Illustrative', 'filters': {}, 'parameters': {}, **changes}, headers={'Idempotency-Key': str(uuid4())})
            assert response.status_code == 422

def test_large_valid_reviewed_filter_payload_reaches_hybrid_search_and_run_admission():
    from app.retrieval.hybrid_routes import router_for, hybrid_error
    from app.workflows.routes import router_for as run_router
    from app.workflows.service import ReviewError
    import json
    class Service:
        def search(self,*args):
            raise RetrievalError('NOT_FOUND')
        def admit(self,*args):
            raise ReviewError('NOT_FOUND')
    service=Service()
    app=FastAPI()
    app.include_router(router_for(service))
    app.include_router(run_router(service,None,None,None,checkpointer_probe=lambda:None))
    app.add_exception_handler(RetrievalError,lambda request,error:hybrid_error(error))
    values=['🧬'*98+str(i) for i in range(20)]
    filters={field:values for field in ('variant_ids','study_types','ancestries','target_ids','phenotype_ids')}
    shared={'question':'Synthetic','filters':filters}
    with TestClient(app) as client:
        for path,payload in [('/hybrid/search',{**shared,'snapshot_id':str(uuid4()),'parameters':{}}),
                ('/runs',{**shared,'corpus_snapshot_id':str(uuid4()),'profile_id':'papers-m11-v1','include_open_targets':False})]:
            raw=json.dumps(payload).encode()
            assert 32768<len(raw)<160000
            response=client.post('/api/v1'+path,content=raw,headers={'Content-Type':'application/json','Idempotency-Key':str(uuid4())})
            assert response.status_code==404, response.json()
