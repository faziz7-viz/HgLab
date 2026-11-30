from uuid import uuid4
from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid,prepared,ask
from app.workflows.execution import ExecutionService


def test_local_stage_uses_five_second_aggregate_deadline():
    import time
    import pytest
    from types import SimpleNamespace
    from app.graph.deadline import _deadline
    from app.workflows.nodes import WorkflowNodes
    events=[]
    service=SimpleNamespace(begin_stage=lambda *args:events.append('begin'),end_stage=lambda *args:events.append('end'))
    lease=SimpleNamespace(service=service,guard=lambda:120)
    nodes=WorkflowNodes.__new__(WorkflowNodes);nodes.lease=lease
    def operation(state):
        assert 0 < _deadline.get()-time.monotonic() <= 5
        _deadline.set(time.monotonic()-1)
        return {}
    nodes._normalize_query=operation
    with pytest.raises(TimeoutError):nodes.node('normalize_query')({})
    assert events==['begin']


def test_local_deadline_does_not_start_connect_without_two_seconds(monkeypatch):
    import time
    import pytest
    from app.graph.deadline import _deadline, bounded_local_seconds
    from app.persistence import PostgresStore, DeadlineConnection
    attempts=[]
    monkeypatch.setattr(DeadlineConnection,'connect',lambda *args,**kwargs:attempts.append(True))
    store=PostgresStore.__new__(PostgresStore);store._url='not-used'
    with pytest.raises(TimeoutError):
        with bounded_local_seconds(5):
            _deadline.set(time.monotonic()+1)
            store.connect()
    assert attempts==[]


def test_nodes_run_cached_pipeline_through_verified_publication(evidence,context,hybrid):
    import json
    from langgraph.checkpoint.memory import InMemorySaver
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.nodes import WorkflowNodes
    from app.workflows.graph import build_graph
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot);context.create(search['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class Double:
        def prepare_request(self,stage,prompt,schema):return json.dumps({'stage':stage,'payload':json.loads(prompt)},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            req=json.loads(request);stage=req['stage'];data=req['payload']
            if stage=='extract':
                m=data['mappings'][0];text=m['text'];result={'items':[{'claim_text':text,'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]}
            elif stage=='draft':
                item=data['evidence'][0];result={'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]}
            else:result={'verdicts':[{'claim_id':c['claim_id'],'citation_id':c['citation_id'],'support':'supported','rationale':'Checked.'} for c in data['claims']]}
            return json.dumps(result).encode()
        def parse_response(self,raw):return json.loads(raw),{'input_tokens':10,'output_tokens':2}
    evidence.generator=Double()
    graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence))
    with service.owned(run_id) as lease:
        nodes=WorkflowNodes(lease,hybrid=hybrid,context=context,evidence=evidence,graph_service=graph_service)
        graph=build_graph(nodes.node,InMemorySaver(),route=nodes.route)
        state={'schema_version':'m11-state-v1','run_id':run_id,'workspace_id':str(hybrid.settings.workspace_id),'profile_id':'papers-m11-v1','configuration_hash':service.get(run_id)['configuration_hash']}
        result=graph.invoke(state,{'configurable':{'thread_id':run_id}},durability='sync')
        assert service.get(run_id)['status']=='completed'
        assert evidence.get(result['draft_id'])['answer_status']=='supported'
        view=service.evidence_view(run_id,evidence,graph_service.registry)
        assert view['availability']=='available' and view['draft']['id']==result['draft_id']
        overlap=service.overlap_view(run_id,evidence,graph_service.registry,graph_service)
        assert overlap['coverage']=='not_assessable' and overlap['status']=='not_assessed'
        from test_m11_smoke import checker
        assert checker().verify_stage_order(service.events(run_id))['scope']=='stage_order'
        import os
        if os.getenv('M11_WIRE_EXPORT'):
            from pathlib import Path
            Path(os.environ['M11_WIRE_EXPORT']).write_text(json.dumps({'run':service.view(run_id),'evidence':view,'overlap':overlap},ensure_ascii=False))


def test_nodes_empty_scope_finishes_without_any_new_provider_call(evidence,context,hybrid):
    from langgraph.checkpoint.memory import InMemorySaver
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.nodes import WorkflowNodes
    from app.workflows.graph import build_graph
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    calls=(len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries),len(evidence.generator.calls))
    graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence))
    with service.owned(run_id) as lease:
        nodes=WorkflowNodes(lease,hybrid=hybrid,context=context,evidence=evidence,graph_service=graph_service)
        graph=build_graph(nodes.node,InMemorySaver(),route=nodes.route)
        state={'schema_version':'m11-state-v1','run_id':run_id,'workspace_id':str(hybrid.settings.workspace_id),'profile_id':'papers-m11-v1','configuration_hash':service.get(run_id)['configuration_hash']}
        result=graph.invoke(state,{'configurable':{'thread_id':run_id}},durability='sync')
        assert service.get(run_id)['status']=='insufficient' and 'draft_id' not in result
        assert calls==(len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries),len(evidence.generator.calls))


def test_empty_scope_records_conditional_skips(evidence,context,hybrid):
    from langgraph.checkpoint.memory import InMemorySaver
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.nodes import WorkflowNodes
    from app.workflows.graph import build_graph
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        nodes=WorkflowNodes(lease,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
        graph=build_graph(nodes.node,InMemorySaver(),route=nodes.route)
        state={'schema_version':'m11-state-v1','run_id':run_id,'workspace_id':str(hybrid.settings.workspace_id),'profile_id':'papers-m11-v1','configuration_hash':service.get(run_id)['configuration_hash']}
        graph.invoke(state,{'configurable':{'thread_id':run_id}},durability='sync')
    skips=[e for e in service.events(run_id) if e['stage_status']=='skipped']
    assert any(e['stage']=='rerank' and e['code']=='EMPTY_SCOPE' for e in skips)
    assert any(e['stage']=='draft_answer' and e['code']=='EMPTY_SCOPE' for e in skips)
    assert not any(e['stage']=='draft_answer' and e['type']=='stage_started' for e in service.events(run_id))
    from test_m11_smoke import checker
    assert checker().verify_stage_order(service.events(run_id))['scope']=='stage_order'
