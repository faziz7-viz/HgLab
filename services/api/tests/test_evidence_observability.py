from uuid import uuid4
from app.observability import TraceRecorder
from app.config import Settings
from test_context_observability import Client


def test_draft_trace_sends_only_safe_metadata_and_stage_children():
    settings=Settings(_env_file=None,database_url='postgresql://u:p@127.0.0.1/test',langsmith_enabled=True,langsmith_api_key='fake')
    client=Client();recorder=TraceRecorder(settings,client=client)
    result={'id':str(uuid4()),'context_id':str(uuid4()),'search_id':str(uuid4()),'snapshot_id':str(uuid4()),'trace_id':str(uuid4()),'created_at':'2026-11-01T00:00:00+00:00','configuration_hash':'a'*64,'model':'gpt-5.4-mini-2026-03-17','status':'completed','answer_status':'supported','evidence':[{'claim_text':'PRIVATE_PASSAGE'}],'claims':[],'citations':[],'usage':{'generation_calls':1,'input_tokens':3,'output_tokens':2,'estimated_generation_usd':0.01,'reserved_generation_usd':0.1,'uncertain':False,'cost_status':'partial'}}
    events=[{'stage':'extract_evidence','started_at':'2026-11-01T00:00:00+00:00','ended_at':'2026-11-01T00:00:01+00:00','status':'succeeded'}]
    assert recorder.record_evidence(result,settings.workspace_id,events)=='submitted'
    assert any(x.get('name')=='m08_evidence_draft' for x in client.calls)
    assert 'PRIVATE_PASSAGE' not in str(client.calls)
