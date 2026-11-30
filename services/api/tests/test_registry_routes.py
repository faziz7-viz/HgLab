from uuid import uuid4
from fastapi.testclient import TestClient
from app.main import create_app
from app.config import Settings
from test_api import MemoryStore, StubTracer
from test_evidence_routes import Evidence

class Registry:
    def fixtures(self): return {'fixtures': []}
    def validate_count(self, value): return {'valid': False, 'checks':['invalid_count_statement'], 'expected_statements':[]}


def client():
    settings=Settings(_env_file=None,database_url='postgresql://u:p@127.0.0.1/test')
    return TestClient(create_app(settings=settings,store=MemoryStore(),tracer=StubTracer(),evidence=Evidence(),registry=Registry()))


def test_registry_route_checks_origin_and_strict_payloads():
    api=client()
    assert api.get('/api/v1/registry/fixtures').json() == {'fixtures': []}
    payload={'assessment_id':str(uuid4()),'text':'three independent studies','count_summary_ids':[]}
    assert api.post('/api/v1/registry/validate-count',json=payload).json()['valid'] is False
    response=api.post('/api/v1/registry/validate-count',json={**payload,'actor':'human'})
    assert response.status_code == 400 and response.json()['code']=='INVALID_REQUEST'
    response=api.post('/api/v1/registry/validate-count',json=payload,headers={'Origin':'https://evil.example'})
    assert response.status_code == 403
    response=api.post('/api/v1/registry/validate-count',content='x'*65537,headers={'Content-Type':'application/json'})
    assert response.status_code == 400


def test_registry_unexpected_failure_returns_safe_error():
    class Broken(Registry):
        def fixtures(self): raise RuntimeError('private details')
    settings=Settings(_env_file=None,database_url='postgresql://u:p@127.0.0.1/test')
    api=TestClient(create_app(settings=settings,store=MemoryStore(),tracer=StubTracer(),evidence=Evidence(),registry=Broken()))
    response=api.get('/api/v1/registry/fixtures')
    assert response.status_code==503
    assert response.json()['code']=='REGISTRY_UNAVAILABLE'
    assert 'private details' not in response.text
