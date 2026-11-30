from uuid import uuid4
from app.observability import TraceRecorder
from app.config import Settings

class Client:
    def __init__(self): self.calls = []
    def create_run(self, **kwargs): self.calls.append(kwargs)
    def update_run(self, **kwargs): self.calls.append(kwargs)

def test_context_trace_projects_only_safe_counts_and_has_child_runs():
    settings = Settings(_env_file=None, database_url='postgresql://u:p@127.0.0.1/test', langsmith_enabled=True, langsmith_api_key='fake')
    client = Client(); recorder = TraceRecorder(settings, client=client)
    result = {'id':str(uuid4()), 'trace_id':str(uuid4()), 'search_id':str(uuid4()), 'snapshot_id':str(uuid4()),
              'created_at':'2026-11-01T00:00:00+00:00', 'configuration_hash':'a'*64, 'mode':'reranked',
              'model':'bge-reranker-v2-m3', 'candidates':[{'candidate': {'text':'PRIVATE_PASSAGE'}}],
              'context_chunk_ids':[str(uuid4())], 'usage':{'rerank_calls':1,'rerank_units':1,'estimated_rerank_usd':.002,'reserved_rerank_usd':.002,'uncertain':False,'cost_status':'partial'}}
    events = [{'stage':'rerank','started_at':'2026-11-01T00:00:00+00:00','ended_at':'2026-11-01T00:00:01+00:00','status':'failed'}]
    assert recorder.record_context(result, settings.workspace_id, events) == 'submitted'
    assert len([x for x in client.calls if 'parent_run_id' in x]) == 2
    assert any(x.get('error') == 'CONTEXT_INCOMPLETE' for x in client.calls)
    assert 'PRIVATE_PASSAGE' not in str(client.calls)
