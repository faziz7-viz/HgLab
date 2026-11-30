from uuid import uuid4
from fastapi.testclient import TestClient
from app.main import create_app
from app.retrieval.providers import RetrievalError
from test_api import MemoryStore, StubTracer
from app.config import Settings

class Context:
    def create(self, search, question, key):
        raise RetrievalError('CONTEXT_BUDGET_EXCEEDED')
    def get(self, identity):
        raise RetrievalError('NOT_FOUND')

def test_context_routes_use_safe_error_contract():
    settings = Settings(_env_file=None, database_url="postgresql://u:p@127.0.0.1/test")
    client = TestClient(create_app(settings=settings, store=MemoryStore(), tracer=StubTracer(), context=Context()))
    response = client.post('/api/v1/contexts', json={'search_id':str(uuid4()), 'question':'question'}, headers={'Idempotency-Key':str(uuid4())})
    assert response.status_code == 429 and response.json()['code'] == 'CONTEXT_BUDGET_EXCEEDED'
    assert set(response.json()) == {'code','message','request_id','retryable'}
