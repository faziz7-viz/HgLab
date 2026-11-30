from uuid import uuid4
from test_context_service import context
from test_hybrid_service import hybrid, prepared, ask
from app.workflows.execution import ExecutionService


def test_context_stages_replay_canonical_result_without_rerank_repeat(context,hybrid):
    import json
    from app.workflows.context_stages import ContextStages
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot)
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class RerankDouble:
        configured=True
        def __init__(self): self.calls=0
        def rerank_raw(self,question,candidates,*,timeout_s):
            self.calls+=1
            return json.dumps({'model':'bge-reranker-v2-m3','data':[{'index':i,'score':1-i/100} for i in range(min(10,len(candidates)))],'usage':{'rerank_units':1}}).encode()
        def parse_response(self,raw): return json.loads(raw)
    double=RerankDouble();context.reranker=double
    with service.owned(run_id) as lease:
        stages=ContextStages(context)
        rerank=stages.rerank(lease,search['id']); first=stages.select(lease,search['id'],rerank['output_ref'])
        second=stages.select(lease,search['id'],rerank['output_ref'])
        assert first==second and context.get(first['output']['context_id'])['mode']=='reranked'
        assert double.calls==1


def test_saved_rerank_response_replays_after_stage_marker_loss(context,hybrid):
    import json
    from app.workflows.context_stages import ContextStages
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot)
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class Double:
        configured=True
        def __init__(self): self.calls=0
        def rerank_raw(self,question,candidates,*,timeout_s):
            self.calls+=1;return json.dumps({'model':'bge-reranker-v2-m3','data':[{'index':0,'score':1.0}],'usage':{'rerank_units':1}}).encode()
        def parse_response(self,raw):return json.loads(raw)
    double=Double();context.reranker=double
    with service.owned(run_id) as lease:
        stages=ContextStages(context);first=stages.rerank(lease,search['id'])
        with service.store.connect() as c:
            c.execute("DELETE FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage='rerank'",(hybrid.settings.workspace_id,run_id))
        second=stages.rerank(lease,search['id'])
        assert first['output']==second['output'] and double.calls==1


def test_invalid_received_rerank_falls_back_with_conservative_hold(context,hybrid):
    import pytest
    from app.workflows.context_stages import ContextStages
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot)
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    run_id=service.admit(body,uuid4())['run_id']
    class Invalid:
        configured=True
        def __init__(self):self.calls=0
        def rerank_raw(self,*args,**kwargs):self.calls+=1;return b'{}'
        def parse_response(self,raw):return {}
    double=Invalid();context.reranker=double
    with service.owned(run_id) as lease:
        stages=ContextStages(context);rerank=stages.rerank(lease,search['id']);selected=stages.select(lease,search['id'],rerank['output_ref'])
        result=context.get(selected['output']['context_id'])
        assert result['mode']=='fused_fallback' and result['usage']['uncertain'] and double.calls==1


def test_terminal_pre_send_context_orphan_can_be_replaced_safely(context,hybrid):
    import json
    from uuid import NAMESPACE_URL,uuid5
    from app.context.service import CONFIG_HASH
    from app.retrieval.service import digest
    from app.workflows.context_stages import ContextStages
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot)
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    first=service.admit(body,uuid4())['run_id'];second=service.admit(body,uuid4())['run_id']
    identity=uuid5(NAMESPACE_URL,f'{hybrid.settings.workspace_id}:review-context:{first}')
    request_hash=digest({'search_id':search['id'],'query_hash':search['query_hash'],'configuration_hash':CONFIG_HASH})
    with service.owned(first) as lease:
        with service.store.connect() as c:
            c.execute('INSERT INTO contexts(id,workspace_id,search_id,request_hash) VALUES(%s,%s,%s,%s)',(identity,hybrid.settings.workspace_id,search['id'],request_hash))
            c.execute('INSERT INTO review_context_owners(workspace_id,context_id,run_id) VALUES(%s,%s,%s)',(hybrid.settings.workspace_id,identity,first))
        service.finish(lease,'failed','INTERNAL_ERROR')
    class Double:
        configured=True
        def __init__(self):self.calls=0
        def rerank_raw(self,question,candidates,*,timeout_s):self.calls+=1;return json.dumps({'model':'bge-reranker-v2-m3','data':[{'index':0,'score':1.0}]}).encode()
        def parse_response(self,raw):return json.loads(raw)
    double=Double();context.reranker=double
    with service.owned(second) as lease:
        stage=ContextStages(context).rerank(lease,search['id'])
        assert stage['output']['mode']=='reranked' and double.calls==1


def test_submitted_foreign_rerank_is_not_reissued(context,hybrid):
    import pytest
    from uuid import NAMESPACE_URL,uuid5
    from app.context.service import CONFIG_HASH
    from app.retrieval.service import digest
    from app.workflows.context_stages import ContextStages
    from app.workflows.service import ReviewError
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    first=service.admit(body,uuid4())['run_id'];second=service.admit(body,uuid4())['run_id']
    identity=uuid5(NAMESPACE_URL,f'{hybrid.settings.workspace_id}:review-context:{first}')
    request_hash=digest({'search_id':search['id'],'query_hash':search['query_hash'],'configuration_hash':CONFIG_HASH})
    with service.owned(first) as lease:
        with service.store.connect() as c:
            c.execute('INSERT INTO contexts(id,workspace_id,search_id,request_hash) VALUES(%s,%s,%s,%s)',(identity,hybrid.settings.workspace_id,search['id'],request_hash))
            c.execute('INSERT INTO review_context_owners(workspace_id,context_id,run_id) VALUES(%s,%s,%s)',(hybrid.settings.workspace_id,identity,first))
        with pytest.raises(RuntimeError):service.invoke_raw_once(lease,'rerank',1,'a'*64,lambda _:(_ for _ in ()).throw(RuntimeError()))
        service.finish(lease,'failed')
    with service.owned(second) as lease:
        with pytest.raises(ReviewError,match='PROVIDER_OUTCOME_UNKNOWN'):ContextStages(context).rerank(lease,search['id'])
