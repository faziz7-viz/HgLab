from uuid import uuid4

from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid,prepared
from app.workflows.execution import ExecutionService


def test_worker_runs_empty_scope_with_real_postgres_checkpoint(evidence,context,hybrid):
    import psycopg
    from psycopg import sql
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,
                          graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            assert worker.run_once(run_id)
            assert service.get(run_id)['status']=='insufficient'
            config={'configurable':{'thread_id':run_id}}
            snapshots=list(saver.list(config));assert len(snapshots)>2
            assert snapshots[0].checkpoint['channel_values']['run_id']==run_id
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_worker_pause_checkpoint_recovers_only_after_explicit_resume(evidence,context,hybrid):
    import psycopg
    from psycopg import sql
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            barriers=[];worker.run_once(run_id,pause_after='fuse',on_barrier=barriers.append)
            assert len(barriers)==1 and barriers[0]['stage']=='fuse' and barriers[0]['run_id']==run_id
            with service.store.connect() as c:
                first=c.execute("SELECT output_ref,payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage='fuse'",(hybrid.settings.workspace_id,run_id)).fetchone()
            assert service.recover(run_id) and service.get(run_id)['status']=='interrupted'
            assert not worker.run_once(run_id)
            service.resume(run_id,uuid4());assert worker.run_once(run_id)
            assert service.get(run_id)['status']=='insufficient'
            with service.store.connect() as c:
                second=c.execute("SELECT output_ref,payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage='fuse'",(hybrid.settings.workspace_id,run_id)).fetchone()
            assert first==second
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_real_fuse_checkpoint_passes_independent_harness_projection(evidence,context,hybrid):
    import json
    import psycopg
    from psycopg import sql
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.retrieval.providers import OpenAIEmbeddings
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    from test_m11_live import module
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Saver projection','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    embeddings,index=hybrid.dense.embeddings,hybrid.dense.index
    def embed_raw(texts,*,timeout_s):
        result=embeddings.embed(texts)
        return json.dumps({'model':'text-embedding-3-small','data':[{'index':i,'embedding':v} for i,v in enumerate(result['vectors'])],'usage':{'prompt_tokens':result['input_tokens']}}).encode()
    embeddings.embed_raw=embed_raw;embeddings.parse_embedding_response=OpenAIEmbeddings.parse_embedding_response
    index.validate_index=lambda *,timeout_s:None
    index.query_raw=lambda namespace,vector,filters,top_k,*,timeout_s:json.dumps(index.query(namespace,vector,filters,top_k)).encode()
    index.parse_query_response=lambda raw,limit:json.loads(raw)
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            barriers=[];assert worker.run_once(run_id,pause_after='fuse',on_barrier=barriers.append)
            checkpoint=saver.get_tuple({'configurable':{'thread_id':run_id,'checkpoint_id':barriers[0]['checkpoint_id']}})
            channels=checkpoint.checkpoint['channel_values'];pending=checkpoint.pending_writes or ()
            projected=module().project_checkpoint(channels,pending_writes=pending)
            assert projected['search_id'] and projected['dense_result_ref'] and projected['lexical_result_ref']
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_worker_records_unknown_provider_failure_without_retry(evidence,context,hybrid):
    import psycopg,pytest
    from psycopg import sql
    from test_hybrid_service import ask
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot);context.create(search['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class Failing:
        def prepare_request(self,*args):return b'fixed'
        def submit(self,*args,**kwargs):raise RuntimeError('sensitive error')
    evidence.generator=Failing()
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            assert worker.run_once(run_id)
            row=service.get(run_id)
            assert row['status']=='failed' and row['error_code']=='PROVIDER_OUTCOME_UNKNOWN'
            with service.store.connect() as c:
                draft=c.execute('SELECT status FROM evidence_drafts WHERE workspace_id=%s AND workflow_run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()
                assert draft['status']=='failed'
            assert not worker.run_once(run_id)
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_worker_cli_restricts_pause_to_specific_single_run():
    import pytest
    from app.workflows.worker import parse_args
    identity=str(uuid4())
    args=parse_args(['--run-id',identity,'--once','--pause-after','fuse'])
    assert args.run_id==identity and args.once and args.pause_after=='fuse'
    for argv in (['--pause-after','fuse'],['--run-id',identity,'--pause-after','fuse'],['--run-id',identity,'--once','--pause-after','draft']):
        with pytest.raises(SystemExit):parse_args(argv)


import pytest

@pytest.mark.parametrize('failed_branch',['dense','lexical','both'])
def test_branch_failure_prevents_any_generation(evidence,context,hybrid,failed_branch):
    import json,psycopg
    from psycopg import sql
    from app.retrieval.providers import OpenAIEmbeddings
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Uncached branch failure','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    embeddings,index=hybrid.dense.embeddings,hybrid.dense.index
    def embed_raw(texts,*,timeout_s):
        value=embeddings.embed(texts);return json.dumps({'model':'text-embedding-3-small','data':[{'index':i,'embedding':v} for i,v in enumerate(value['vectors'])],'usage':{'prompt_tokens':value['input_tokens']}}).encode()
    embeddings.embed_raw=embed_raw;embeddings.parse_embedding_response=OpenAIEmbeddings.parse_embedding_response
    index.validate_index=lambda *,timeout_s:None
    def query_raw(namespace,vector,filters,top_k,*,timeout_s):
        if failed_branch in ('dense','both'):raise RuntimeError('fixture failure')
        return json.dumps(index.query(namespace,vector,filters,top_k)).encode()
    index.query_raw=query_raw;index.parse_query_response=lambda raw,limit:json.loads(raw)
    if failed_branch in ('lexical','both'):
        hybrid.lexical.search=lambda *args:(_ for _ in ()).throw(RuntimeError('fixture failure'))
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            assert worker.run_once(run_id)
            assert service.get(run_id)['status']=='failed' and evidence.generator.calls==[]
            with service.store.connect() as c:
                assert not c.execute('SELECT id FROM evidence_drafts WHERE workspace_id=%s AND workflow_run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_trace_delivery_failure_does_not_replay_or_erase_result(evidence,context,hybrid):
    import psycopg
    from psycopg import sql
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class BrokenTrace:
        def __init__(self):self.calls=0
        def deliver(self,identity):self.calls+=1;raise RuntimeError('private trace error')
    tracer=BrokenTrace();url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)),tracer=tracer)
            assert worker.run_once(run_id) and service.get(run_id)['status']=='insufficient'
            assert tracer.calls==1 and not worker.run_once(run_id) and tracer.calls==1
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_cancel_at_fuse_stops_later_provider_work(evidence,context,hybrid):
    import psycopg
    from psycopg import sql
    from test_hybrid_service import ask
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    from app.workflows.service import ReviewError
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot);context.create(search['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    before=(len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries),len(context.reranker.calls) if isinstance(context.reranker.calls,list) else context.reranker.calls,len(evidence.generator.calls))
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            def cancel(_):service.cancel(run_id);raise ReviewError('CANCEL_REQUESTED')
            assert worker.run_once(run_id,pause_after='fuse',on_barrier=cancel)
            assert service.get(run_id)['status']=='cancelled'
            after=(len(hybrid.dense.embeddings.calls),len(hybrid.dense.index.queries),len(context.reranker.calls) if isinstance(context.reranker.calls,list) else context.reranker.calls,len(evidence.generator.calls))
            assert after==before
            with service.store.connect() as c:
                assert not c.execute('SELECT * FROM review_call_journal WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchall()
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_worker_database_failure_after_received_response_recovers_without_reissue(evidence,context,hybrid,monkeypatch):
    import json,psycopg
    from psycopg import sql
    from test_hybrid_service import ask
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    _,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot);context.create(search['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class Double:
        def __init__(self):self.calls=0
        def prepare_request(self,*args):return b'fixed'
        def submit(self,*args,**kwargs):self.calls+=1;return b'{}'
        def parse_response(self,raw):return {'items':[]},{'input_tokens':1,'output_tokens':1}
    double=Double();evidence.generator=double
    original=service.complete_stage;failure={'once':True}
    def fail_once(lease,stage,*args,**kwargs):
        if stage=='extract_evidence' and failure['once']:
            failure['once']=False;raise psycopg.OperationalError('fixture')
        return original(lease,stage,*args,**kwargs)
    monkeypatch.setattr(service,'complete_stage',fail_once)
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            assert worker.run_once(run_id)
            assert service.get(run_id)['status']=='interrupted' and double.calls==1
            service.resume(run_id,uuid4());assert worker.run_once(run_id)
            assert service.get(run_id)['status']=='insufficient' and double.calls==1
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_two_workers_cannot_claim_the_same_run(evidence,context,hybrid):
    import psycopg
    from psycopg import sql
    from threading import Barrier
    from concurrent.futures import ThreadPoolExecutor
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.checkpoints import postgres_saver
    from app.workflows.worker import Worker
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{'year_min':2200},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    url=hybrid.settings.database_url.get_secret_value();schema='m11_worker_test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    with postgres_saver(url,schema=schema):
        pass
    gate=Barrier(2)
    def run(_):
        with postgres_saver(url,schema=schema) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=GraphService(hybrid.settings,registry=RegistryService(hybrid.settings,evidence=evidence)))
            gate.wait(timeout=10)
            return worker.run_once(run_id)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(run,range(2)))
        assert sorted(results)==[False,True]
        assert service.get(run_id)['status']=='insufficient'
    finally:
        with psycopg.connect(url,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
