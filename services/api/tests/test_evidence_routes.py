from uuid import uuid4
from fastapi.testclient import TestClient
from app.main import create_app
from app.retrieval.providers import RetrievalError
from app.config import Settings
from test_api import MemoryStore, StubTracer

class Evidence:
    def create(self, context_id, question, key): raise RetrievalError('DRAFT_BUDGET_EXCEEDED')
    def get(self, identity): raise RetrievalError('NOT_FOUND')

def test_draft_routes_return_safe_errors():
    settings=Settings(_env_file=None,database_url='postgresql://u:p@127.0.0.1/test')
    client=TestClient(create_app(settings=settings,store=MemoryStore(),tracer=StubTracer(),evidence=Evidence()))
    response=client.post('/api/v1/evidence-drafts',json={'context_id':str(uuid4()),'question':'question'},headers={'Idempotency-Key':str(uuid4())})
    assert response.status_code==429 and response.json()['code']=='DRAFT_BUDGET_EXCEEDED'
    assert set(response.json())=={'code','message','request_id','retryable'}
