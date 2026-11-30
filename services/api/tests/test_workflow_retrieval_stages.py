from uuid import uuid4

from test_hybrid_service import hybrid, prepared
from app.workflows.execution import ExecutionService


def test_prepare_allocates_one_canonical_search_without_egress(hybrid):
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative search','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    calls=(len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries))
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid)
        first=stages.prepare(lease);second=stages.prepare(lease)
        assert first==second and not first['output']['cached']
        assert (len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries))==calls
        with service.store.connect() as c:
            assert c.execute('SELECT count(*) AS n FROM hybrid_searches WHERE workspace_id=%s AND id=%s',(hybrid.settings.workspace_id,first['output']['search_id'])).fetchone()['n']==1


def test_lexical_branch_replays_persisted_scoped_hits(hybrid):
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative search','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    calls=[];original=hybrid.lexical.search
    def observe(*args): calls.append(1);return original(*args)
    hybrid.lexical.search=observe
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease)
        first=stages.lexical(lease,prep['output_ref']);second=stages.lexical(lease,prep['output_ref'])
        assert first==second and first['output']['scope_hash']==prep['output']['scope_hash']
        assert len(calls)==1


def test_dense_branch_uses_journal_and_replays_without_paid_calls(hybrid):
    import json
    from app.retrieval.providers import OpenAIEmbeddings
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative search','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    embeddings,index=hybrid.dense.embeddings,hybrid.dense.index
    def embed_raw(texts,*,timeout_s):
        value=embeddings.embed(texts)
        return json.dumps({'model':'text-embedding-3-small','data':[{'index':i,'embedding':v} for i,v in enumerate(value['vectors'])], 'usage':{'prompt_tokens':value['input_tokens']}}).encode()
    embeddings.embed_raw=embed_raw;embeddings.parse_embedding_response=OpenAIEmbeddings.parse_embedding_response
    def query_raw(namespace,vector,filters,top_k,*,timeout_s): return json.dumps(index.query(namespace,vector,filters,top_k)).encode()
    index.query_raw=query_raw;index.parse_query_response=lambda raw,limit: json.loads(raw)
    index.validate_index=lambda *,timeout_s: {'ready':True}
    before=(len(embeddings.calls),len(index.queries))
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease)
        first=stages.dense(lease,prep['output_ref']);second=stages.dense(lease,prep['output_ref'])
        assert first==second and first['output']['scope_hash']==prep['output']['scope_hash']
        assert len(embeddings.calls)==before[0]+1 and len(index.queries)==before[1]+1


def test_dense_response_replay_after_lost_stage_marker_does_not_requery(hybrid):
    import json
    from app.retrieval.providers import OpenAIEmbeddings
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Distinct query','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    embeddings,index=hybrid.dense.embeddings,hybrid.dense.index
    def embed_raw(texts,*,timeout_s):
        value=embeddings.embed(texts)
        return json.dumps({'model':'text-embedding-3-small','data':[{'index':i,'embedding':v} for i,v in enumerate(value['vectors'])],'usage':{'prompt_tokens':value['input_tokens']}}).encode()
    embeddings.embed_raw=embed_raw;embeddings.parse_embedding_response=OpenAIEmbeddings.parse_embedding_response
    index.query_raw=lambda namespace,vector,filters,top_k,*,timeout_s:json.dumps(index.query(namespace,vector,filters,top_k)).encode()
    index.parse_query_response=lambda raw,limit:json.loads(raw)
    validates=[];index.validate_index=lambda *,timeout_s:validates.append(1)
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease)
        first=stages.dense(lease,prep['output_ref'])
        with service.store.connect() as c:
            c.execute("DELETE FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage='retrieve_dense'",(hybrid.settings.workspace_id,run_id))
        second=stages.dense(lease,prep['output_ref'])
        assert second['output']==first['output']
        assert len(validates)==1 and len(index.queries)==1


def test_uncertain_workflow_embedding_blocks_legacy_query(hybrid):
    import pytest
    from app.retrieval.providers import CONFIG_HASH, input_hash, RetrievalError
    from app.retrieval.service import digest
    from test_hybrid_service import ask
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    question='Distinct query'
    run_id=service.admit({'question':question,'corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        with pytest.raises(RuntimeError):
            service.invoke_raw_once(lease,'embedding',1,digest({'query_hash':input_hash(question),'config_hash':CONFIG_HASH}),lambda _: (_ for _ in ()).throw(RuntimeError()))
    calls=len(hybrid.dense.embeddings.calls)
    with pytest.raises(RetrievalError,match='EMBEDDING_UNCERTAIN'):
        ask(hybrid,snapshot,question)
    assert len(hybrid.dense.embeddings.calls)==calls


def test_dense_query_timeout_shares_twenty_second_branch_deadline(hybrid):
    import json,time
    from app.retrieval.providers import OpenAIEmbeddings
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Deadline query','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    embeddings,index=hybrid.dense.embeddings,hybrid.dense.index
    def embed_raw(texts,*,timeout_s):
        value=embeddings.embed(texts)
        return json.dumps({'model':'text-embedding-3-small','data':[{'index':i,'embedding':v} for i,v in enumerate(value['vectors'])],'usage':{'prompt_tokens':value['input_tokens']}}).encode()
    embeddings.embed_raw=embed_raw;embeddings.parse_embedding_response=OpenAIEmbeddings.parse_embedding_response
    seen=[]
    def validate(*,timeout_s): time.sleep(.03)
    def query(namespace,vector,filters,top_k,*,timeout_s):
        seen.append(timeout_s);return json.dumps(index.query(namespace,vector,filters,top_k)).encode()
    index.validate_index=validate;index.query_raw=query;index.parse_query_response=lambda raw,limit:json.loads(raw)
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease);stages.dense(lease,prep['output_ref'])
    assert len(seen)==1 and 0 < seen[0] < 19.99


def test_empty_scope_fuses_canonical_search_without_egress(hybrid):
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Empty scope','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    calls=(len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries))
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease)
        dense=stages.dense(lease,prep['output_ref']);lexical=stages.lexical(lease,prep['output_ref'])
        fused=stages.fuse(lease,prep['output_ref'],dense['output_ref'],lexical['output_ref'])
        assert hybrid.get_search(fused['output']['search_id'])['results']==[]
        assert stages.fuse(lease,prep['output_ref'],dense['output_ref'],lexical['output_ref'])==fused
        assert (len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries))==calls


def test_owned_embedding_usage_remains_visible_to_canonical_search_readback(hybrid):
    import json
    from app.retrieval.providers import OpenAIEmbeddings
    from app.retrieval.responses import Usage
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Distinct usage','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    embeddings,index=hybrid.dense.embeddings,hybrid.dense.index
    def embed_raw(texts,*,timeout_s):
        value=embeddings.embed(texts)
        return json.dumps({'model':'text-embedding-3-small','data':[{'index':i,'embedding':v} for i,v in enumerate(value['vectors'])],'usage':{'prompt_tokens':value['input_tokens']}}).encode()
    embeddings.embed_raw=embed_raw;embeddings.parse_embedding_response=OpenAIEmbeddings.parse_embedding_response
    index.validate_index=lambda *,timeout_s:None
    index.query_raw=lambda namespace,vector,filters,top_k,*,timeout_s:json.dumps(index.query(namespace,vector,filters,top_k)).encode()
    index.parse_query_response=lambda raw,limit:json.loads(raw)
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease);dense=stages.dense(lease,prep['output_ref'])
        recovered=hybrid.dense._recover_usage(Usage().model_dump(),f"hybrid_search:{prep['output']['search_id']}")
        assert recovered['embedding_calls']==1 and recovered['input_tokens']==dense['output']['usage']['input_tokens']
        assert recovered['estimated_embedding_usd']==dense['output']['usage']['estimated_embedding_usd']


def test_real_graph_runs_both_branches_and_publishes_canonical_rrf(hybrid):
    import json
    from threading import Barrier
    from langgraph.checkpoint.memory import InMemorySaver
    from app.retrieval.providers import OpenAIEmbeddings
    from app.workflows.graph import build_graph
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Parallel search','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    embeddings,index=hybrid.dense.embeddings,hybrid.dense.index
    def embed_raw(texts,*,timeout_s):
        value=embeddings.embed(texts)
        return json.dumps({'model':'text-embedding-3-small','data':[{'index':i,'embedding':v} for i,v in enumerate(value['vectors'])],'usage':{'prompt_tokens':value['input_tokens']}}).encode()
    embeddings.embed_raw=embed_raw;embeddings.parse_embedding_response=OpenAIEmbeddings.parse_embedding_response
    index.validate_index=lambda *,timeout_s:None
    index.query_raw=lambda namespace,vector,filters,top_k,*,timeout_s:json.dumps(index.query(namespace,vector,filters,top_k)).encode()
    index.parse_query_response=lambda raw,limit:json.loads(raw)
    gate=Barrier(2,timeout=5)
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid)
        def factory(name):
            def run(state):
                if name=='prepare_retrieval': return {'prepared_search_id':stages.prepare(lease)['output_ref']}
                if name in ('retrieve_dense','retrieve_lexical'):
                    gate.wait()
                    result=(stages.dense if name=='retrieve_dense' else stages.lexical)(lease,state['prepared_search_id'])
                    return {('dense_result_ref' if name=='retrieve_dense' else 'lexical_result_ref'):result['output_ref']}
                if name=='fuse':
                    result=stages.fuse(lease,state['prepared_search_id'],state['dense_result_ref'],state['lexical_result_ref'])
                    return {'search_id':result['output']['search_id']}
                return {}
            return run
        graph=build_graph(factory,InMemorySaver())
        state={'schema_version':'m11-state-v1','run_id':run_id,'workspace_id':str(hybrid.settings.workspace_id),'profile_id':'papers-m11-v1','configuration_hash':service.get(run_id)['configuration_hash']}
        result=graph.invoke(state,{'configurable':{'thread_id':run_id}},durability='sync')
        search=hybrid.get_search(result['search_id'])
        assert search['results'] and search['usage']['embedding_calls']==1
        assert set(search['branches'])=={'dense','lexical'}


def test_empty_scope_fusion_records_truthful_stage_times(hybrid):
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Empty scope','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease);dense=stages.dense(lease,prep['output_ref']);lexical=stages.lexical(lease,prep['output_ref'])
        fused=stages.fuse(lease,prep['output_ref'],dense['output_ref'],lexical['output_ref'])
        search=hybrid.get_search(fused['output']['search_id'])
        assert 'fuse' in [event['stage'] for event in search['events']]
        assert all(event['ended_at'] and event['started_at']<=event['ended_at'] for event in search['events'])


def test_recovered_graph_keeps_successful_lexical_sibling(hybrid):
    from threading import Event
    import pytest
    from langgraph.checkpoint.memory import InMemorySaver
    from app.workflows.graph import build_graph
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Empty scope','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    gate=Event();attempt={'dense':0,'lexical':0}
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid)
        def factory(name):
            def run(state):
                if name=='prepare_retrieval':return {'prepared_search_id':stages.prepare(lease)['output_ref']}
                if name=='retrieve_lexical':
                    attempt['lexical']+=1;result=stages.lexical(lease,state['prepared_search_id']);gate.set();return {'lexical_result_ref':result['output_ref']}
                if name=='retrieve_dense':
                    attempt['dense']+=1
                    if attempt['dense']==1:
                        assert gate.wait(5);raise RuntimeError('fixture interruption')
                    return {'dense_result_ref':stages.dense(lease,state['prepared_search_id'])['output_ref']}
                if name=='fuse':return {'search_id':stages.fuse(lease,state['prepared_search_id'],state['dense_result_ref'],state['lexical_result_ref'])['output']['search_id']}
                return {}
            return run
        graph=build_graph(factory,InMemorySaver());config={'configurable':{'thread_id':run_id}}
        state={'schema_version':'m11-state-v1','run_id':run_id,'workspace_id':str(hybrid.settings.workspace_id),'profile_id':'papers-m11-v1','configuration_hash':service.get(run_id)['configuration_hash']}
        with pytest.raises(RuntimeError,match='fixture interruption'):graph.invoke(state,config,durability='sync')
        result=graph.invoke(None,config,durability='sync')
        assert hybrid.get_search(result['search_id'])['results']==[]
        assert attempt=={'dense':2,'lexical':1}


def test_lexical_branch_enforces_local_ten_second_budget(hybrid):
    import time
    from app.graph.deadline import _deadline
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Lexical deadline','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    original=hybrid.lexical.search;seen=[]
    def observe(*args):
        seen.append(_deadline.get())
        assert 0 < _deadline.get()-time.monotonic() <= 10
        return original(*args)
    hybrid.lexical.search=observe
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease);stages.lexical(lease,prep['output_ref'])
    assert len(seen)==1


def test_lexical_expiry_does_not_publish_stage(hybrid):
    import time
    import pytest
    from app.graph.deadline import _deadline
    from app.workflows.retrieval_stages import RetrievalStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Expired lexical deadline','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    original=hybrid.lexical.search
    def expire(*args):
        result=original(*args)
        _deadline.set(time.monotonic()-1)
        return result
    hybrid.lexical.search=expire
    with service.owned(run_id) as lease:
        stages=RetrievalStages(hybrid);prep=stages.prepare(lease)
        with pytest.raises(TimeoutError):stages.lexical(lease,prep['output_ref'])
        with service.store.connect() as c:
            assert c.execute("SELECT count(*) AS n FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage='retrieve_lexical'",(hybrid.settings.workspace_id,run_id)).fetchone()['n']==0
