"""Dense diagnostics use isolated illustrative sources and no live providers."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from app.config import Settings
from app.chunking.service import ChunkingService
from test_chunking_service import seed_source, config


class Embeddings:
    def __init__(self): self.calls = []
    def embed(self, texts):
        self.calls.append(texts)
        return {"vectors": [[1.0] + [0.0]*1535 for _ in texts], "input_tokens": sum(len(t.split()) for t in texts)}


class Index:
    def __init__(self): self.records = {}; self.queries = []; self.delay = 0; self.extra_matches = []
    def validate_index(self): return {"ready": True}
    def upsert(self, namespace, records):
        self.records.setdefault(namespace, {}).update({r["id"]:r for r in records})
        return {"write_units": 1}
    def fetch(self, namespace, ids):
        if self.delay:
            self.delay -= 1
            return {}
        return {i:self.records.get(namespace, {})[i] for i in ids if i in self.records.get(namespace, {})}
    def count(self, namespace): return len(self.records.get(namespace, {}))
    def query(self, namespace, vector, filters, top_k=40):
        self.queries.append(filters)
        return {"matches": self.extra_matches + [{"id":i,"score":0.9,"metadata":r["metadata"]} for i,r in self.records[namespace].items()], "read_units":1}


@pytest.fixture
def dense(tmp_path):
    from app.retrieval.service import RetrievalService
    settings=Settings(workspace_id=uuid4(), langsmith_enabled=False, artifact_dir=tmp_path)
    service=RetrievalService(settings, embeddings=Embeddings(), index=Index(), reconcile_wait=lambda _:None)
    service.store.initialize()
    yield service
    with service.store.connect() as c:
        c.execute("DELETE FROM ingestion_workspaces WHERE id=%s", (settings.workspace_id,))


def selected(dense, **kwargs):
    doc,version,_,_=seed_source(dense.settings, **kwargs)
    saved=ChunkingService(dense.settings).build(doc,version,config())["chunk_set"]
    return doc, saved


def ready(dense):
    doc,saved=selected(dense)
    snapshot=dense.submit([saved["id"]],uuid4())["snapshot"]
    assert snapshot["status"] == "indexing"
    assert dense.process_next()
    result=dense.get_snapshot(snapshot["id"])
    assert result["status"] == "dense_ready"
    return doc,saved,result


def test_snapshot_freezes_scope_reconciles_and_reuses_without_provider_work(dense):
    _,saved,snapshot=ready(dense)
    assert snapshot["members"][0]["chunk_set_id"] == saved["id"]
    assert snapshot["usage"]["embedding_calls"] > 0
    calls=len(dense.embeddings.calls)
    result=dense.submit([saved["id"]],uuid4())
    assert result["reused"] and result["snapshot"]["id"] == snapshot["id"]
    assert not dense.process_next()
    assert len(dense.embeddings.calls) == calls
    with dense.store.connect() as c:
        assert c.execute("SELECT payload->>'indexing_status' AS status FROM chunk_sets WHERE id=%s",(saved["id"],)).fetchone()["status"] == "not_started"


def test_idempotency_different_scope_is_conflict_and_one_set_per_document(dense):
    from app.retrieval.providers import RetrievalError
    _,saved=selected(dense)
    doc,other=selected(dense)
    key=uuid4()
    first=dense.submit([saved["id"]],key)
    assert dense.submit([saved["id"]],key)["snapshot"]["id"] == first["snapshot"]["id"]
    with pytest.raises(RetrievalError, match="IDEMPOTENCY_CONFLICT"):
        dense.submit([other["id"]],key)
    with pytest.raises(RetrievalError, match="INVALID_REQUEST"):
        dense.submit([saved["id"],saved["id"]],uuid4())


def test_search_uses_canonical_text_and_fixed_filters_and_cache(dense):
    _,_,snapshot=ready(dense)
    key=uuid4()
    result=dense.search(snapshot["id"],"Illustrative context",key)
    assert result["results"] and all(x["text"] for x in result["results"])
    assert result["results"][0]["title"] == snapshot["members"][0]["title"]
    scope=dense.index.queries[0]
    assert "workspace_id" in scope and "generation_id" in scope and "version_id" in scope
    before=len(dense.embeddings.calls)
    cached=dense.search(snapshot["id"],"Illustrative context",uuid4())
    assert cached["cached"] and len(dense.embeddings.calls) == before
    assert dense.get_search(result["id"])["query_hash"] == result["query_hash"]
    assert dense.search(snapshot["id"],"Illustrative context",key)["id"] == result["id"]


def test_current_retraction_revokes_even_cached_results(dense):
    from app.retrieval.providers import RetrievalError
    doc,_,snapshot=ready(dense)
    result=dense.search(snapshot["id"],"Illustrative context",uuid4())
    with dense.store.connect() as c:
        c.execute("UPDATE documents SET metadata=%s WHERE id=%s",(Jsonb({"publication_status":"retraction_notice"}),doc))
    for operation in [lambda:dense.search(snapshot["id"],"Illustrative context",uuid4()),lambda:dense.get_search(result["id"])]:
        with pytest.raises(RetrievalError, match="SNAPSHOT_REVOKED"):
            operation()
    assert dense.get_snapshot(snapshot["id"])["status"] == "revoked"


def test_unknown_candidates_are_rejected_visibly(dense):
    _,_,snapshot=ready(dense)
    dense.index.extra_matches=[{"id":str(uuid4()),"score":1.0,"metadata":{"text":"never use this"}}]
    result=dense.search(snapshot["id"],"Illustrative context",uuid4())
    assert result["rejected_count"] == 1 and result["warnings"]
    assert all("never use this" not in x["text"] for x in result["results"])


def test_eventual_consistency_must_reconcile_before_ready(dense):
    _,saved=selected(dense)
    snapshot=dense.submit([saved["id"]],uuid4())["snapshot"]
    dense.index.delay=1
    dense.process_next()
    assert dense.get_snapshot(snapshot["id"])["status"] == "dense_ready"
    _,other=selected(dense)
    failed=dense.submit([other["id"]],uuid4())["snapshot"]
    dense.index.delay=100
    dense.process_next()
    assert dense.get_snapshot(failed["id"])["status"] == "failed"


def test_wrong_dimension_fails_before_upsert(dense):
    _,saved=selected(dense)
    dense.embeddings.embed=lambda texts:{"vectors":[[1.0] for _ in texts],"input_tokens":1}
    snapshot=dense.submit([saved["id"]],uuid4())["snapshot"]
    dense.process_next()
    assert dense.get_snapshot(snapshot["id"])["status"] == "failed"
    assert dense.index.records == {}


def test_workspace_isolation_and_concurrent_creation(dense):
    from app.retrieval.service import RetrievalService
    from app.retrieval.providers import RetrievalError
    _,saved=selected(dense)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:dense.submit([saved["id"]],uuid4()),range(2)))
    assert results[0]["snapshot"]["id"] == results[1]["snapshot"]["id"]
    other=RetrievalService(dense.settings.model_copy(update={"workspace_id":uuid4()}),embeddings=Embeddings(),index=Index())
    with pytest.raises(RetrievalError, match="NOT_FOUND"):
        other.get_snapshot(results[0]["snapshot"]["id"])
    with pytest.raises(RetrievalError, match="NOT_FOUND"):
        other.submit([saved["id"]],uuid4())


def test_retry_reuses_cached_vectors_and_is_bounded(dense):
    from app.retrieval.providers import RetrievalError
    _,saved=selected(dense)
    created=dense.submit([saved['id']],uuid4())['snapshot']
    dense.index.delay=100
    assert dense.process_next()
    failed=dense.get_snapshot(created['id'])
    assert failed['status']=='failed' and failed['retryable']
    count=len(dense.embeddings.calls)
    for attempt in (2,3):
        dense.retry(created['id']); dense.process_next()
        failed=dense.get_snapshot(created['id'])
        assert failed['attempt']==attempt and failed['status']=='failed'
    assert len(dense.embeddings.calls)==count and failed['usage']['cache_hits']>0
    with pytest.raises(RetrievalError,match='RETRY_NOT_ALLOWED'): dense.retry(created['id'])


def test_metadata_revision_creates_fresh_generation_and_reuses_embeddings(dense):
    from app.retrieval.providers import RetrievalError
    doc,saved,first=ready(dense)
    count=len(dense.embeddings.calls)
    with dense.store.connect() as c:
        revision=uuid4()
        c.execute("INSERT INTO document_metadata_revisions(id,workspace_id,document_id,revision,metadata,provenance) VALUES(%s,%s,%s,2,%s,'{}')",(revision,dense.settings.workspace_id,doc,Jsonb({'title':'Corrected illustrative title','publication_status':'not_checked'})))
        c.execute('UPDATE documents SET metadata_revision_id=%s,metadata=%s WHERE id=%s',(revision,Jsonb({'title':'Corrected illustrative title','publication_status':'not_checked'}),doc))
    with pytest.raises(RetrievalError,match='SNAPSHOT_REVOKED'): dense.search(first['id'],'Illustrative context',uuid4())
    second=dense.submit([saved['id']],uuid4())['snapshot']
    assert second['id']!=first['id'] and second['members'][0]['metadata_revision_id']==str(revision)
    dense.process_next()
    assert dense.get_snapshot(second['id'])['status']=='dense_ready'
    assert len(dense.embeddings.calls)==count


def test_corrupt_vector_cache_fails_closed_before_new_upsert(dense):
    doc,saved,first=ready(dense)
    with dense.store.connect() as c:
        c.execute('UPDATE dense_vectors SET vector=%s WHERE workspace_id=%s',(Jsonb([1.0]),dense.settings.workspace_id))
        revision=uuid4()
        c.execute("INSERT INTO document_metadata_revisions(id,workspace_id,document_id,revision,metadata,provenance) VALUES(%s,%s,%s,2,%s,'{}')",(revision,dense.settings.workspace_id,doc,Jsonb({'title':'New title'})))
        c.execute('UPDATE documents SET metadata_revision_id=%s WHERE id=%s',(revision,doc))
    second=dense.submit([saved['id']],uuid4())['snapshot']
    dense.process_next()
    assert dense.get_snapshot(second['id'])['status']=='failed'
    assert len(dense.index.records)==1


def test_uncertain_embedding_is_charged_and_not_automatically_retried(dense):
    from app.retrieval.providers import RetrievalError
    _,saved=selected(dense)
    calls=[]
    def timeout(texts):
        calls.append(texts)
        raise RetrievalError('embedding_unavailable',retryable=True)
    dense.embeddings.embed=timeout
    created=dense.submit([saved['id']],uuid4())['snapshot']
    dense.process_next()
    failed=dense.get_snapshot(created['id'])
    assert failed['status']=='failed' and not failed['retryable'] and failed['usage']['uncertain']
    assert not dense.process_next() and len(calls)==1
    with dense.store.connect() as c:
        reservation=c.execute('SELECT state,reserved_usd FROM dense_reservations WHERE workspace_id=%s',(dense.settings.workspace_id,)).fetchone()
    assert reservation['state']=='uncertain' and reservation['reserved_usd']>0


def test_budget_denial_precedes_external_embedding(dense):
    _,saved=selected(dense)
    created=dense.submit([saved['id']],uuid4())['snapshot']
    with dense.store.connect() as c:
        c.execute("INSERT INTO dense_reservations(id,workspace_id,operation_key,snapshot_id,reserved_usd,state) VALUES(%s,%s,'illustrative-cap',%s,5,'settled')",(uuid4(),dense.settings.workspace_id,created['id']))
    dense.process_next()
    failed=dense.get_snapshot(created['id'])
    assert failed['error_code']=='DENSE_BUDGET_EXCEEDED' and dense.embeddings.calls==[]


def test_failed_search_keeps_stages_and_hash_but_no_question(dense):
    from app.retrieval.providers import RetrievalError
    _,_,snapshot=ready(dense)
    def broken(*args,**kwargs): raise RuntimeError('private provider body')
    dense.index.query=broken
    question='Private illustrative question unique marker'
    key=uuid4()
    with pytest.raises(RetrievalError): dense.search(snapshot['id'],question,key)
    with dense.store.connect() as c:
        record=c.execute('SELECT query_hash,result,audit FROM dense_searches WHERE workspace_id=%s',(dense.settings.workspace_id,)).fetchone()
    assert record['result'] is None and record['audit']['events'][-1]['status']=='failed'
    assert question not in str(record) and 'private provider body' not in str(record)
    with pytest.raises(RetrievalError,match='SEARCH_INCOMPLETE'): dense.search(snapshot['id'],question,key)


def test_wrong_fingerprint_candidates_are_rejected(dense):
    _,_,snapshot=ready(dense)
    namespace=next(iter(dense.index.records))
    record=next(iter(dense.index.records[namespace].values()))
    record['metadata']['vector_fingerprint']='0'*64
    result=dense.search(snapshot['id'],'Illustrative context',uuid4())
    assert record['id'] not in {r['chunk_id'] for r in result['results']}
    assert result['rejected_count']>=1


def test_float32_storage_roundtrip_reconciles(dense):
    import struct
    dense.embeddings.embed=lambda texts:{'vectors':[[0.123456789]+[0.00123456789]*1535 for _ in texts],'input_tokens':1}
    original=dense.index.fetch
    def fetched(namespace,ids):
        records=original(namespace,ids)
        return {i:{**r,'values':[struct.unpack('f',struct.pack('f',v))[0] for v in r['values']]} for i,r in records.items()}
    dense.index.fetch=fetched
    _,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    dense.process_next()
    assert dense.get_snapshot(snapshot['id'])['status']=='dense_ready'


def test_worker_deadline_stops_before_provider_batches(dense,monkeypatch):
    import app.retrieval.service as module
    monkeypatch.setattr(module,'INDEX_TIMEOUT',-1,raising=False)
    _,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    dense.process_next()
    assert dense.get_snapshot(snapshot['id'])['status']=='failed'
    assert dense.embeddings.calls==[] and dense.index.records=={}


def test_missing_credentials_fail_without_uncertain_reservation(dense):
    from app.retrieval.providers import OpenAIEmbeddings
    dense.embeddings=OpenAIEmbeddings(dense.settings.model_copy(update={'openai_api_key':None}))
    _,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    dense.process_next()
    result=dense.get_snapshot(snapshot['id'])
    assert result['error_code']=='provider_not_configured' and result['retryable']
    assert not result['usage']['uncertain'] and result['usage']['embedding_calls']==0
    with dense.store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM dense_reservations WHERE workspace_id=%s',(dense.settings.workspace_id,)).fetchone()['n']==0


def test_operation_lock_has_a_bounded_admission_wait(dense):
    from app.retrieval.providers import RetrievalError
    with dense.store.serialized('illustrative-busy'):
        with pytest.raises(RetrievalError,match='DENSE_UNAVAILABLE'):
            with dense.store.serialized('illustrative-busy',wait_seconds=0): pass


def test_vectors_include_pinned_safe_source_metadata(dense):
    _,_,snapshot=ready(dense)
    record=next(iter(next(iter(dense.index.records.values())).values()))
    assert record['metadata']['source_type']=='unknown'
    assert record['metadata']['coverage']=='full_text'
    assert type(record['metadata']['quantitative_extraction_eligible']) is bool


def test_changed_index_configuration_revokes_old_ready_snapshot(dense):
    from app.retrieval.service import RetrievalService
    from app.retrieval.providers import RetrievalError
    _,_,snapshot=ready(dense)
    changed=RetrievalService(dense.settings.model_copy(update={'pinecone_index_name':'different-index'}),embeddings=dense.embeddings,index=dense.index)
    with pytest.raises(RetrievalError,match='SNAPSHOT_REVOKED'):
        changed.search(snapshot['id'],'Illustrative context',uuid4())


def test_query_limit_and_idempotency_conflicts_never_broaden_scope(dense):
    from app.retrieval.providers import RetrievalError
    _,_,snapshot=ready(dense)
    key=uuid4()
    dense.search(snapshot['id'],'Illustrative context',key)
    count=len(dense.embeddings.calls)
    with pytest.raises(RetrievalError,match='IDEMPOTENCY_CONFLICT'):
        dense.search(snapshot['id'],'Different illustrative question',key)
    with pytest.raises(RetrievalError,match='DENSE_LIMIT_EXCEEDED'):
        dense.search(snapshot['id'],' 🧬'*1000,uuid4())
    assert len(dense.embeddings.calls)==count


def test_real_api_contract_end_to_end_and_closed_inputs(dense):
    from fastapi.testclient import TestClient
    from app.main import create_app
    _,saved=selected(dense)
    with TestClient(create_app(dense.settings,retrieval=dense)) as client:
        options=client.get('/api/v1/dense/options')
        assert options.status_code==200 and options.json()['chunk_sets'][0]['chunk_set_id']==saved['id']
        response=client.post('/api/v1/corpus-snapshots',json={'chunk_set_ids':[saved['id']]},headers={'Idempotency-Key':str(uuid4())})
        assert response.status_code==202
        snapshot=response.json()['snapshot']
        assert client.get(response.json()['status_url']).json()==snapshot
        dense.process_next()
        body={'snapshot_id':snapshot['id'],'question':'Illustrative context'}
        headers={'Idempotency-Key':str(uuid4())}
        assert client.post('/api/v1/dense/search',json={**body,'filters':{}},headers=headers).status_code==422
        result=client.post('/api/v1/dense/search',json=body,headers=headers)
        assert result.status_code==200 and result.json()['results']
        assert client.get('/api/v1/dense/searches/'+result.json()['id']).json()==result.json()
        assert client.get('/api/v1/corpus-snapshots').json()['items'][0]['status']=='dense_ready'
        openapi=client.get('/openapi.json').json()
        schema=openapi['paths']['/api/v1/dense/search']['post']['requestBody']['content']['application/json']['schema']
        assert schema['additionalProperties'] is False and schema['properties']['question']['maxLength']==2000


@pytest.mark.parametrize('state',['removed','needs_review','quarantined','failed'])
def test_current_ineligible_document_state_revokes_cached_search(dense,state):
    from app.retrieval.providers import RetrievalError
    doc,_,snapshot=ready(dense)
    result=dense.search(snapshot['id'],'Illustrative context',uuid4())
    with dense.store.connect() as c: c.execute('UPDATE documents SET state=%s WHERE workspace_id=%s AND id=%s',(state,dense.settings.workspace_id,doc))
    with pytest.raises(RetrievalError,match='SNAPSHOT_REVOKED'): dense.get_search(result['id'])


def test_idempotent_search_replay_marks_reuse_and_preserves_original_audit(dense):
    _,_,snapshot=ready(dense)
    key=uuid4()
    original=dense.search(snapshot['id'],'Illustrative context',key)
    calls=len(dense.embeddings.calls); reads=len(dense.index.queries)
    replay=dense.search(snapshot['id'],'Illustrative context',key)
    assert replay['cached'] and replay['id']==original['id']
    assert not dense.get_search(original['id'])['cached']
    assert len(dense.embeddings.calls)==calls and len(dense.index.queries)==reads


def test_worker_propagates_operation_deadline_to_actual_provider_adapter(dense):
    import time
    from app.retrieval.providers import PineconeIndex
    class DeadlineIndex(Index,PineconeIndex):
        def validate_index(self):
            assert time.monotonic()<self.deadline<=time.monotonic()+121
            return super().validate_index()
    dense.index=DeadlineIndex()
    _,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    dense.process_next()
    assert dense.get_snapshot(snapshot['id'])['status']=='dense_ready'


def test_new_worker_resumes_durable_checkpoint_after_interruption(dense):
    from app.retrieval.service import RetrievalService
    _,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    original=dense.index.upsert
    def interrupted(*args): raise KeyboardInterrupt()
    dense.index.upsert=interrupted
    with pytest.raises(KeyboardInterrupt): dense.process_next()
    assert dense.get_snapshot(snapshot['id'])['attempt']==1
    assert dense.get_snapshot(snapshot['id'])['status']=='indexing'
    calls=len(dense.embeddings.calls)
    dense.index.upsert=original
    restarted=RetrievalService(dense.settings,embeddings=dense.embeddings,index=dense.index,reconcile_wait=lambda _:None)
    assert restarted.process_next()
    result=restarted.get_snapshot(snapshot['id'])
    assert result['status']=='dense_ready' and result['attempt']==2
    assert len(dense.embeddings.calls)==calls and result['usage']['cache_hits']>0


def test_abstract_scope_remains_abstract_and_one_set_per_document(dense):
    from app.retrieval.providers import RetrievalError
    doc,saved=selected(dense,version_changes={'access_level':'abstract_only'})
    other=ChunkingService(dense.settings).build(doc,saved['document_version_id'],config(max_tokens=300,overlap_tokens=50))['chunk_set']
    with pytest.raises(RetrievalError,match='INVALID_REQUEST'):
        dense.submit([saved['id'],other['id']],uuid4())
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    dense.process_next()
    result=dense.search(snapshot['id'],'Illustrative abstract',uuid4())
    assert all(r['coverage']=='abstract_only' for r in result['results'])


def crash_after_reservation_commit(service,monkeypatch,state):
    """Terminate after a real DB commit, without running a stage-finally save."""
    from contextlib import contextmanager
    original=service.store.connect
    @contextmanager
    def connection():
        with original() as c:
            yield c
        with original() as inspect:
            found=inspect.execute('SELECT 1 FROM dense_reservations WHERE workspace_id=%s AND state=%s LIMIT 1',(service.settings.workspace_id,state)).fetchone()
        if found: raise SystemExit('Illustrative hard process exit after committed ledger boundary')
    monkeypatch.setattr(service.store,'connect',connection)


def test_hard_exit_after_first_multibatch_settlement_recovers_owned_usage(dense,monkeypatch):
    from app.retrieval.service import RetrievalService, PRICE
    from app.retrieval.responses import Usage
    _,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    scope='index:'+snapshot['id']
    texts=[f'Unique illustrative embedding input {n}' for n in range(33)]
    with monkeypatch.context() as patch:
        crash_after_reservation_commit(dense,patch,'settled')
        with pytest.raises(SystemExit): dense._embed(texts,Usage().model_dump(),scope)
    assert len(dense.embeddings.calls)==1 and len(dense.embeddings.calls[0])==32
    # The durable stage checkpoint really is stale, as if no finally block ran.
    stale=dense.store.snapshot(snapshot['id'])['state']['usage']
    assert stale['embedding_calls']==0 and stale['input_tokens']==0
    restarted=RetrievalService(dense.settings,embeddings=dense.embeddings,index=dense.index)
    public=restarted.get_snapshot(snapshot['id'])
    first_tokens=sum(len(t.split()) for t in texts[:32])
    assert public['usage']['embedding_calls']==1 and public['usage']['input_tokens']==first_tokens
    assert public['usage']['estimated_embedding_usd']==pytest.approx(first_tokens*PRICE['input_per_million']/1000000)
    resumed_usage=Usage().model_dump()
    vectors=restarted._embed(texts,resumed_usage,scope)
    assert len(vectors)==33 and len(dense.embeddings.calls)==2 and len(dense.embeddings.calls[1])==1
    assert resumed_usage['embedding_calls']==2 and resumed_usage['input_tokens']==sum(len(t.split()) for t in texts)
    again=restarted.get_snapshot(snapshot['id'])['usage']
    assert again['embedding_calls']==2 and again['input_tokens']==resumed_usage['input_tokens']
    assert again['reserved_embedding_usd']>0 and not again['uncertain']
    traced=[]
    restarted.tracer=type('Trace',(),{'record_dense':lambda self,record:traced.append(record) or 'submitted'})()
    row=restarted.store.snapshot(snapshot['id'])
    restarted._trace(row,row['state'],'index')
    assert traced[0]['usage']['embedding_calls']==2 and traced[0]['usage']['input_tokens']==again['input_tokens']


def test_hard_exit_after_reservation_commit_recovers_uncertainty_without_resend(dense,monkeypatch):
    from app.retrieval.service import RetrievalService
    from app.retrieval.responses import Usage
    from app.retrieval.providers import RetrievalError
    _,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    scope='index:'+snapshot['id']
    with monkeypatch.context() as patch:
        crash_after_reservation_commit(dense,patch,'uncertain')
        with pytest.raises(SystemExit): dense._embed(['Illustrative uncertain input'],Usage().model_dump(),scope)
    assert dense.embeddings.calls==[]
    assert not dense.store.snapshot(snapshot['id'])['state']['usage']['uncertain']
    restarted=RetrievalService(dense.settings,embeddings=dense.embeddings,index=dense.index)
    recovered=restarted.get_snapshot(snapshot['id'])['usage']
    assert recovered['uncertain'] and recovered['embedding_calls']==1 and recovered['reserved_embedding_usd']>0
    assert recovered['input_tokens']==0 and recovered['estimated_embedding_usd']==0
    with pytest.raises(RetrievalError,match='EMBEDDING_UNCERTAIN'):
        # A changed missing-input batch cannot evade an uncertain owned charge.
        restarted._embed(['New input before','Illustrative uncertain input'],Usage().model_dump(),scope)
    assert dense.embeddings.calls==[]
    dense.process_next()
    failed=dense.get_snapshot(snapshot['id'])
    assert failed['status']=='failed' and failed['error_code']=='EMBEDDING_UNCERTAIN'
    assert failed['usage']['uncertain'] and failed['usage']['embedding_calls']==1 and not failed['retryable']


def test_search_usage_recovers_from_owned_ledger_without_double_count(dense):
    _,_,snapshot=ready(dense)
    result=dense.search(snapshot['id'],'Illustrative local question',uuid4())
    with dense.store.connect() as c:
        original=c.execute('SELECT result FROM dense_searches WHERE workspace_id=%s AND id=%s',(dense.settings.workspace_id,result['id'])).fetchone()['result']
        original['usage'].update(input_tokens=0,embedding_calls=0,estimated_embedding_usd=0,reserved_embedding_usd=0,uncertain=False)
        c.execute('UPDATE dense_searches SET result=%s WHERE workspace_id=%s AND id=%s',(Jsonb(original),dense.settings.workspace_id,result['id']))
    read=dense.get_search(result['id'])
    assert read['usage']['embedding_calls']==1 and read['usage']['input_tokens']==result['usage']['input_tokens']
    assert dense.get_search(result['id'])['usage']==read['usage']


def test_ledger_owner_is_required_and_bound_to_workspace(dense):
    import psycopg
    _,_,snapshot=ready(dense)
    with pytest.raises(psycopg.IntegrityError):
        with dense.store.connect() as c:
            c.execute("INSERT INTO dense_reservations(id,workspace_id,operation_key,reserved_usd,state) VALUES(%s,%s,'illustrative-unowned',0,'uncertain')",(uuid4(),dense.settings.workspace_id))
    from app.ingestion.store import IngestionStore
    other_settings=dense.settings.model_copy(update={'workspace_id':uuid4()})
    IngestionStore(other_settings).initialize()
    try:
        with pytest.raises(psycopg.IntegrityError):
            with dense.store.connect() as c:
                c.execute("INSERT INTO dense_reservations(id,workspace_id,operation_key,snapshot_id,reserved_usd,state) VALUES(%s,%s,'illustrative-wrong-owner',%s,0,'uncertain')",(uuid4(),other_settings.workspace_id,snapshot['id']))
    finally:
        with dense.store.connect() as c: c.execute('DELETE FROM ingestion_workspaces WHERE id=%s',(other_settings.workspace_id,))


@pytest.mark.parametrize('endpoint',['detail','list'])
@pytest.mark.parametrize('change',['index','source_state','metadata_revision'])
def test_ready_status_reads_return_revoked_after_current_scope_changes(dense,endpoint,change):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.retrieval.service import RetrievalService
    doc,_,snapshot=ready(dense)
    result=dense.search(snapshot['id'],'Illustrative context',uuid4())
    calls=len(dense.embeddings.calls); queries=len(dense.index.queries)
    current=dense
    if change=='index':
        current=RetrievalService(dense.settings.model_copy(update={'pinecone_index_name':'illustrative-changed-index'}),embeddings=dense.embeddings,index=dense.index)
    else:
        with dense.store.connect() as c:
            if change=='source_state':
                c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(dense.settings.workspace_id,doc))
            else:
                revision=uuid4()
                c.execute("INSERT INTO document_metadata_revisions(id,workspace_id,document_id,revision,metadata,provenance) VALUES(%s,%s,%s,2,%s,'{}')",(revision,dense.settings.workspace_id,doc,Jsonb({'title':'Corrected illustrative metadata','publication_status':'not_checked'})))
                c.execute('UPDATE documents SET metadata_revision_id=%s WHERE workspace_id=%s AND id=%s',(revision,dense.settings.workspace_id,doc))
    # No search or saved-result read occurs after the change; status is the seam.
    with TestClient(create_app(current.settings,retrieval=current)) as client:
        response=client.get('/api/v1/corpus-snapshots'+('/'+snapshot['id'] if endpoint=='detail' else ''))
    assert response.status_code==200
    refreshed=response.json() if endpoint=='detail' else response.json()['items'][0]
    assert refreshed['status']=='revoked' and refreshed['error_code']=='SNAPSHOT_REVOKED'
    assert refreshed['members']==snapshot['members'] and refreshed['configuration_hash']==snapshot['configuration_hash']
    assert current.store.snapshot(snapshot['id'])['state']['status']=='revoked'
    assert len(dense.embeddings.calls)==calls and len(dense.index.queries)==queries
    assert result['results']  # Existing browser results can now be invalidated by status.


@pytest.mark.parametrize('endpoint',['detail','list'])
def test_indexing_status_poll_does_not_revalidate_or_overwrite_worker_state(dense,endpoint):
    doc,saved=selected(dense)
    snapshot=dense.submit([saved['id']],uuid4())['snapshot']
    with dense.store.connect() as c:
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(dense.settings.workspace_id,doc))
    polled=dense.get_snapshot(snapshot['id']) if endpoint=='detail' else dense.list_snapshots()['items'][0]
    assert polled['status']=='indexing' and polled['events']==[] and polled['attempt']==0
    assert dense.store.snapshot(snapshot['id'])['state']['status']=='indexing'
    assert dense.embeddings.calls==[] and dense.index.records=={}
