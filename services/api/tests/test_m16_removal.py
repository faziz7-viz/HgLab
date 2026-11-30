from uuid import uuid4

import pytest

from app.ingestion.contracts import ImportInput, IngestionError
from app.ingestion.service import IngestionService
from app.retrieval.providers import RetrievalError
from test_ingestion_routes import api
from test_hybrid_service import hybrid, prepared, ask


def remove(client, doc, version=None, key=None):
    return client.post(f'/api/v1/documents/{doc}/remove', json={'confirm_document_id':doc,'expected_version_id':version},
                       headers={'Idempotency-Key':str(key or uuid4())})


def test_confirmation_idempotency_and_pending_source_cannot_publish(api):
    client, service = api
    payload = {'kind':'identifier','metadata':{'doi':'10.1234/m16-illustrative'}}
    imported = client.post('/api/v1/documents',json=payload,headers={'Idempotency-Key':str(uuid4())}).json()
    doc = imported['document_id']
    assert remove(client,doc,str(uuid4())).status_code==409
    assert remove(client,str(uuid4())).status_code==404
    key = uuid4()
    admitted = remove(client,doc,key=key)
    assert admitted.status_code==202
    view = admitted.json()
    assert view['withdrawn'] is True and view['status']=='pending' and view['version_id'] is None
    assert remove(client,doc,key=key).json()==view and remove(client,doc).json()==view
    assert remove(client,doc,str(uuid4()),key).status_code==409
    assert client.get(f'/api/v1/removals/{view["id"]}').json()==view
    assert client.get(f'/api/v1/documents/{doc}').status_code==404
    assert client.get('/api/v1/documents').json()['items']==[]
    assert client.post(f'/api/v1/jobs/{imported["job_id"]}/retry').status_code in (404,409)
    assert not service.process_next()
    new = client.post('/api/v1/documents',json=payload,headers={'Idempotency-Key':str(uuid4())}).json()
    assert new['document_id']!=doc and service.process_next()


def test_indexed_removal_hides_direct_and_derived_content_and_reconciles(hybrid):
    doc,chunkset,parent,snapshot = prepared(hybrid,text="Illustrative removal fixture "+str(uuid4()))
    search = ask(hybrid,snapshot)
    ingest = IngestionService(hybrid.settings)
    from app.ingestion.removal import RemovalService
    service = RemovalService(ingest,index=hybrid.dense.index)
    index = hybrid.dense.index
    removed = []
    def delete(namespace, ids):
        removed.extend(ids)
        for key in ids:
            index.records[namespace].pop(key,None)
    index.delete_ids = delete
    doc=str(doc)
    vid=chunkset['document_version_id']
    chunk = hybrid.dense.chunks.list_chunks(chunkset['id'])['items'][0]['id']
    span = ingest.store.spans(doc,vid)['items'][0]['id']
    handle = service.remove(doc,doc,vid,uuid4())
    assert ingest.store.detail(doc) is None and ingest.store.span(span) is None
    with pytest.raises(IngestionError,match='NOT_FOUND'):
        ingest.store.spans(doc,vid)
    for call in [lambda:hybrid.dense.chunks.list_chunks(chunkset['id']),lambda:hybrid.dense.chunks.detail(chunk),
                 lambda:hybrid.dense.chunks.list_sets(doc,vid)]:
        with pytest.raises(IngestionError,match='NOT_FOUND'): call()
    with pytest.raises(RetrievalError): ask(hybrid,snapshot)
    assert not hybrid.dense.options()['chunk_sets']
    assert hybrid.get_snapshot(snapshot['id'])['status']=='revoked'
    assert hybrid.dense.get_snapshot(parent['id'])['status']=='revoked'
    for _ in range(30):
        if not service.process_next(): break
    assert service.get(handle['id'])['status']=='complete'
    assert chunk in removed and not any(chunk in scoped for scoped in index.records.values())


def test_cleanup_removes_exclusive_artifacts_preserves_other_document_and_allows_retry(api):
    client, ingest=api
    for i in (1,2):
        body=ImportInput.model_validate({'kind':'identifier','metadata':{'doi':f'10.1234/m16-{i}'}})
        ingest.submit(body,str(uuid4()))
        assert ingest.process_next()
    jobs=ingest.store.list_documents()['items']
    doc=jobs[0]
    checkpoint=ingest.store.job(doc['latest_job_id'],private=True)['checkpoint']
    unique=ingest.artifacts.path(checkpoint['content_hash'])
    shared=ingest.artifacts.path(checkpoint['raw_text_hash'])
    assert unique.is_file() and shared.is_file()
    h=remove(client,doc['id'],doc['latest_version_id'])
    assert h.status_code==202
    from app.ingestion.removal import RemovalService
    service=RemovalService(ingest)
    # A non-regular target cannot be certified as deleted.
    retained=unique.with_suffix('.test')
    unique.rename(retained)
    unique.symlink_to(retained)
    for _ in range(30):
        if not service.process_next(): break
    handle=h.json()['id']
    assert service.get(handle)['status']=='failed' and service.get(handle)['retryable']
    unique.unlink()
    retained.rename(unique)
    assert client.post(f'/api/v1/removals/{handle}/retry').status_code==202
    for _ in range(30):
        if not service.process_next(): break
    assert not unique.exists() and shared.is_file()
    assert service.get(handle)['status']=='retained_shared'
    assert ingest.store.detail(jobs[1]['id']) and ingest.store.detail(doc['id']) is None


def test_cached_vectors_and_titles_leave_active_reads(hybrid):
    from app.ingestion.removal import RemovalService
    doc,chunkset,parent,snapshot=prepared(hybrid,text='One disposable source '+str(uuid4()),
                                          metadata_changes={'title':'Private removal-only title'})
    ingest=IngestionService(hybrid.settings)
    service=RemovalService(ingest,index=hybrid.dense.index)
    hybrid.dense.index.delete_ids=lambda namespace,ids:[hybrid.dense.index.records[namespace].pop(i,None) for i in ids]
    result=service.remove(doc,doc,chunkset['document_version_id'],uuid4())
    assert 'Private removal-only title' not in str(hybrid.get_snapshot(snapshot['id']))
    assert 'Private removal-only title' not in str(hybrid.dense.get_snapshot(parent['id']))
    for _ in range(30):
        if not service.process_next(result['id']): break
    with ingest.store.connect() as c:
        assert not c.execute('SELECT 1 FROM dense_vectors WHERE workspace_id=%s',(ingest.settings.workspace_id,)).fetchone()


from test_context_service import context
from test_evidence_service import evidence
from test_brief_service import paper,create,verify,export


@pytest.mark.parametrize('paper',['outside_registry'],indirect=True)
def test_registry_origin_withdrawal_removes_quotes_and_blocks_dependent_exports(paper):
    from app.ingestion.removal import RemovalService
    ingest=IngestionService(paper['settings'])
    index=paper['reviews'].hybrid.dense.index
    index.delete_ids=lambda namespace,ids:[index.records[namespace].pop(i,None) for i in ids]
    class Graph:
        def __init__(self): self.scopes=[]
        def remove(self,w,d,s): self.scopes.append((str(w),d,s))
    graph=Graph()
    service=RemovalService(ingest,index=index,graph=graph)
    b=verify(paper,create(paper))
    saved=export(paper,b)
    doc=paper['outside_document']
    view=ingest.store.detail(doc)
    with ingest.store.connect() as c:
        assertion_ids=[r['id'] for r in c.execute("SELECT id FROM registry_assertions WHERE workspace_id=%s AND payload->>'document_id'=%s",
                                  (paper['settings'].workspace_id,str(doc))).fetchall()]
        assert assertion_ids
    handle=service.remove(doc,doc,view['document']['latest_version_id'],uuid4())
    assert paper['service'].get_export(saved['id'])['content'] is None
    for _ in range(80):
        if not service.process_next(handle['id']): break
    assert service.get(handle['id'])['status'] in ('retained_shared','complete')
    assert graph.scopes and all(w==str(paper['settings'].workspace_id) for w,_,_ in graph.scopes)
    with ingest.store.connect() as c:
        assert not c.execute('SELECT 1 FROM registry_assertions WHERE id=ANY(%s)',(assertion_ids,)).fetchone()
        records=paper['registry'].store.current(c,c.execute("SELECT id FROM registry_datasets WHERE workspace_id=%s AND kind='research'",(paper['settings'].workspace_id,)).fetchone()['id'])
        assert all(not set(map(str,assertion_ids)).intersection(r['source_assertion_ids']) for r in records)


def test_blocked_worker_cannot_republish_after_removal(api):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from app.ingestion.removal import RemovalService
    client,ingest=api
    submitted=ingest.submit(ImportInput.model_validate({'kind':'identifier','metadata':{'doi':'10.1234/concurrency'}}),str(uuid4()))
    before,done=Event(),Event()
    publish=ingest.store.publish
    def paused(*args,**kwargs):
        before.set()
        assert done.wait(7)
        return publish(*args,**kwargs)
    ingest.store.publish=paused
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker=pool.submit(ingest.process_next)
        try:
            assert before.wait(5)
            handle=remove(client,submitted['document_id']).json()
            assert handle['withdrawn'] and ingest.store.detail(submitted['document_id']) is None
            cleaner=RemovalService(ingest)
            for _ in range(20):
                if not cleaner.process_next(handle['id']): break
        finally:
            done.set()
        assert worker.result(timeout=5)
    with ingest.store.connect() as c:
        assert c.execute('SELECT state FROM documents WHERE id=%s',(submitted['document_id'],)).fetchone()['state']=='removed'
        assert not c.execute('SELECT id FROM document_versions WHERE document_id=%s',(submitted['document_id'],)).fetchone()


def test_delayed_vector_visibility_requires_explicit_retry_and_exact_target(hybrid):
    from app.ingestion.removal import RemovalService
    doc,chunkset,parent,snapshot=prepared(hybrid,text='Private synthetic vector '+str(uuid4()))
    peer,other,peer_parent,_=prepared(hybrid,text='Independent synthetic vector '+str(uuid4()))
    idx=hybrid.dense.index
    peer_ns=hybrid.dense.store.snapshot(peer_parent['id'])['namespace']
    namespace=hybrid.dense.store.snapshot(parent['id'])['namespace']
    original_other=dict(idx.records[peer_ns])
    called=[]
    def late(namespace,ids): called.append((namespace,list(ids)))
    idx.delete_ids=late
    cleaner=RemovalService(IngestionService(hybrid.settings),index=idx)
    handle=cleaner.remove(doc,doc,chunkset['document_version_id'],uuid4())['id']
    for _ in range(20):
        if not cleaner.process_next(handle): break
    failed=cleaner.get(handle)
    assert failed['status']=='failed' and failed['stores']['vectors']=='failed'
    assert len(called)==1 and called[0][0]==namespace
    idx.delete_ids=lambda ns,ids:[idx.records[ns].pop(i,None) for i in ids]
    cleaner.retry(handle)
    for _ in range(20):
        if not cleaner.process_next(handle): break
    assert cleaner.get(handle)['stores']['vectors']=='verified'
    assert idx.records[peer_ns]==original_other


def test_graph_cleanup_rejects_relationships_crossing_scope_without_detach():
    from app.graph.provider import GraphProvider
    from contextlib import nullcontext
    w,d,s=uuid4(),uuid4(),uuid4()
    calls=[]
    class Tx:
        def run(self,cypher,**params):
            calls.append((cypher,params))
            assert params=={'scope':f'{w}:{d}:{s}'}
            if 'DETACH' in cypher:
                pytest.fail('Deletion must preserve relationships that cannot be proven local')
            return self
        def consume(self): return None
        def single(self): return {'remaining':1}
        def commit(self): pass
    class Session:
        def begin_transaction(self,timeout): return nullcontext(Tx())
    graph=GraphProvider.__new__(GraphProvider)
    graph._session=lambda:nullcontext(Session())
    with pytest.raises(RuntimeError): graph.remove(w,d,s)
    assert any('remaining' in cypher for cypher,_ in calls)


def test_dense_final_write_cannot_restore_withdrawn_passage(hybrid,monkeypatch):
    from app.ingestion.removal import RemovalService
    doc,chunkset,parent,_=prepared(hybrid,text='Synthetic delayed answer '+str(uuid4()))
    dense=hybrid.dense
    from test_retrieval_service import Index
    monkeypatch.setattr(dense.index,"query",Index.query.__get__(dense.index))
    cleaner=RemovalService(IngestionService(hybrid.settings),index=dense.index)
    trace=dense._trace
    called=[]
    def withdraw_after_final_check(row,payload,operation):
        if operation=='search' and not called:
            called.append(cleaner.remove(doc,doc,chunkset['document_version_id'],uuid4()))
        return trace(row,payload,operation)
    monkeypatch.setattr(dense,'_trace',withdraw_after_final_check)
    with pytest.raises(RetrievalError,match='SNAPSHOT_REVOKED'):
        dense.search(parent['id'],'Illustrative retrieval',uuid4())
    assert called[0]['withdrawn'] is True
    with dense.store.connect() as c:
        assert not c.execute('SELECT 1 FROM dense_searches WHERE workspace_id=%s AND snapshot_id=%s AND result IS NOT NULL',
                             (dense.settings.workspace_id,parent['id'])).fetchone()


def test_wrong_vector_owner_never_deleted(hybrid):
    from app.ingestion.removal import RemovalService
    doc,chunkset,parent,_=prepared(hybrid,text='Synthetic owner mismatch '+str(uuid4()))
    index=hybrid.dense.index
    namespace=hybrid.dense.store.snapshot(parent['id'])['namespace']
    target=next(iter(index.records[namespace]))
    index.records[namespace][target]['metadata']['document_id']=str(uuid4())
    deleted=[]
    def record_delete(ns,ids):
        deleted.extend(ids)
        for i in ids: index.records[ns].pop(i,None)
    index.delete_ids=record_delete
    cleaner=RemovalService(IngestionService(hybrid.settings),index=index)
    handle=cleaner.remove(doc,doc,chunkset['document_version_id'],uuid4())['id']
    for _ in range(20):
        if not cleaner.process_next(handle): break
    assert cleaner.get(handle)['stores']['vectors']=='failed'
    assert not deleted and target in index.records[namespace]


def test_wrong_artifact_root_cannot_certify_absence(api,tmp_path):
    from app.ingestion.removal import RemovalService
    client,ingest=api
    body=ImportInput.model_validate({'kind':'identifier','metadata':{'doi':'10.1234/'+str(uuid4())}})
    doc=ingest.submit(body,str(uuid4()))['document_id']
    assert ingest.process_next()
    source=ingest.store.detail(doc)['document']
    checkpoint=ingest.store.job(source['latest_job_id'],private=True)['checkpoint']
    original=ingest.artifacts.path(checkpoint['content_hash'])
    assert original.is_file()
    other=IngestionService(ingest.settings.model_copy(update={'artifact_dir':tmp_path/'other-root'}))
    other.store.initialize()
    wrong=RemovalService(other)
    rid=wrong.remove(doc,doc,source['latest_version_id'],uuid4())['id']
    for _ in range(30):
        if not wrong.process_next(rid): break
    assert wrong.get(rid)['stores']['artifacts']=='failed' and original.is_file()
    correct=RemovalService(ingest)
    correct.retry(rid)
    for _ in range(30):
        if not correct.process_next(rid): break
    assert correct.get(rid)['stores']['artifacts'] in ('verified','retained_shared') and not original.exists()


def test_delete_alias_requires_same_closed_confirmation(api):
    client,ingest=api
    job=ingest.submit(ImportInput.model_validate({'kind':'identifier','metadata':{'doi':'10.1234/alias'}}),str(uuid4()))
    doc=job['document_id']
    path=f'/api/v1/documents/{doc}'
    key=str(uuid4())
    body={'confirm_document_id':doc,'expected_version_id':None}
    assert client.request('DELETE',path,json=body,headers={'Origin':'https://outside.invalid','Idempotency-Key':key}).status_code==403
    accepted=client.request('DELETE',path,json=body,headers={'Idempotency-Key':key})
    assert accepted.status_code==202 and accepted.json()==remove(client,doc,key=key).json()


@pytest.mark.parametrize('paper',['outside_registry'],indirect=True)
def test_transitive_registry_withdrawal_preserves_independent_snapshot_and_graph_queue(paper,monkeypatch):
    from app.registry.contracts import AssertionInput,RecordInput
    from app.ingestion.removal import RemovalService
    from app.graph import worker
    import sys
    reg=paper['registry']
    draft=paper['draft']
    cite=draft['citations'][0]
    b=reg.create_assertion(AssertionInput(draft_id=draft['id'],chunk_id=cite['chunk_id'],source_span_id=cite['source_span_id'],
                                         quote=cite['quote'],statement=cite['quote']))
    with reg.store.connect() as c:
        dataset=reg.store.research_dataset(c)['id']
        outside=reg.store.current(c,dataset)[0]
    def record(kind,data):
        return reg.save_record(RecordInput(draft_id=draft['id'],record_id=None,expected_revision_id=None,type=kind,
                    data=data,source_assertion_ids=[b['id']],identity_ambiguity=False))
    independent=record('study',{'label':'Independent surviving study','design':None,'identity_basis':None,'potential_duplicate_ids':[]})
    linked=record('document_study',{'document_id':b['document_id'],'study_id':outside['id']})
    duplicated=record('study',{'label':'Related study','design':None,'identity_basis':None,'potential_duplicate_ids':[outside['id']]})
    child=record('document_study',{'document_id':b['document_id'],'study_id':duplicated['id']})
    with reg.store.connect() as c: old=reg.store.snapshot(c,dataset)
    cleaner=RemovalService(IngestionService(paper['settings']))
    doc=paper['outside_document']
    cleaner.remove(doc,doc,cleaner.store.detail(doc)['document']['latest_version_id'],uuid4())
    with reg.store.connect() as c:
        new=reg.store.snapshot(c,dataset)
        visible={r['id'] for r in reg.store.current(c,dataset)}
        assert {outside['id'],linked['id'],duplicated['id'],child['id']}.isdisjoint(visible)
        assert independent['id'] in visible
        assert {r['id'] for r in reg._snapshot_detail(c,new['id'])['records']}==visible
        c.execute("UPDATE graph_events SET status='completed' WHERE workspace_id=%s AND snapshot_id NOT IN(%s,%s)",
                  (paper['settings'].workspace_id,old['id'],new['id']))
        next_id=c.execute('SELECT id FROM graph_events WHERE workspace_id=%s AND snapshot_id=%s',(paper['settings'].workspace_id,new['id'])).fetchone()['id']
    picked=[]
    monkeypatch.setattr(worker,'Settings',lambda:paper['settings'])
    monkeypatch.setattr(worker,'run_event',lambda settings,ident,**kw: picked.append(ident) or True)
    monkeypatch.setattr(sys,'argv',['graph-worker','--once'])
    worker.main()
    assert picked==[next_id]


@pytest.mark.parametrize('paper',['origin_corpus'],indirect=True)
def test_late_assertion_cannot_publish_quote_from_invalidated_origin(paper):
    import psycopg
    from psycopg.types.json import Jsonb
    from app.ingestion.removal import RemovalService
    reg=paper['registry']
    doc=paper['outside_document']
    with reg.store.connect() as c:
        row=c.execute('SELECT dataset_id,payload FROM registry_assertions WHERE workspace_id=%s LIMIT 1',
                      (paper['settings'].workspace_id,)).fetchone()
        assert row['payload']['document_id']!=str(doc)
    cleaner=RemovalService(IngestionService(paper['settings']))
    cleaner.remove(doc,doc,cleaner.store.detail(doc)['document']['latest_version_id'],uuid4())
    identity=uuid4()
    with pytest.raises(psycopg.Error):
        with reg.store.connect() as c:
            c.execute('INSERT INTO registry_assertions(id,workspace_id,dataset_id,payload) VALUES (%s,%s,%s,%s)',
                      (identity,paper['settings'].workspace_id,row['dataset_id'],Jsonb({**row['payload'],'id':str(identity)})))

    with reg.store.connect() as c:
        target=c.execute("SELECT t.scope,t.target FROM source_removal_targets t JOIN source_removals r ON r.id=t.removal_id "
                         "WHERE r.document_id=%s AND t.store='graph' LIMIT 1",(doc,)).fetchone()
        assert target
    with pytest.raises(psycopg.Error):
        with reg.store.connect() as c:
            c.execute("INSERT INTO graph_results(id,workspace_id,assessment_id,key,request_hash,response_hash,payload) "
                      "VALUES(%s,%s,%s,%s,%s,%s,%s)",(uuid4(),paper['settings'].workspace_id,uuid4(),uuid4(),'0'*64,'0'*64,
                      Jsonb({'dataset_id':target['scope'],'evidence_registry_snapshot_id':target['target'],'nodes':[],
                             'assertions':[row['payload']]})))


def test_withdrawal_scrubs_existing_search_audit_and_new_calls_store_usage_only(hybrid):
    from psycopg.types.json import Jsonb
    from app.ingestion.removal import RemovalService
    marker='Private dense audit regression '+str(uuid4())
    doc,chunkset,parent,_=prepared(hybrid,text=marker)
    dense=hybrid.dense
    from test_retrieval_service import Index
    dense.index.query=Index.query.__get__(dense.index)
    search=dense.search(parent['id'],'Find the illustrative passage',uuid4())
    assert marker in str(search['results'])
    with dense.store.connect() as c:
        fresh=c.execute('SELECT audit FROM dense_searches WHERE id=%s',(search['id'],)).fetchone()['audit']
        assert marker not in str(fresh) and 'usage' in fresh
        c.execute('UPDATE dense_searches SET audit=%s WHERE id=%s',(Jsonb(search),search['id']))
    cleaner=RemovalService(IngestionService(hybrid.settings),index=dense.index)
    cleaner.remove(doc,doc,chunkset['document_version_id'],uuid4())
    with dense.store.connect() as c:
        scrubbed=c.execute('SELECT audit,result FROM dense_searches WHERE id=%s',(search['id'],)).fetchone()
        assert scrubbed['result'] is None and marker not in str(scrubbed['audit']) and 'usage' in scrubbed['audit']


def test_withdrawal_preserves_archived_independently_supported_registry_and_brief(paper,hybrid,context):
    from app.ingestion.removal import RemovalService
    from app.registry.contracts import AssertionInput,RecordInput,ReviewInput

    registry=paper['registry']
    reviews=paper['reviews']
    briefs=paper['service']
    def assertion(draft):
        cite=draft['citations'][0]
        return registry.create_assertion(AssertionInput(draft_id=draft['id'],chunk_id=cite['chunk_id'],
                source_span_id=cite['source_span_id'],quote=cite['quote'],statement=cite['quote']))

    _,_,_,corpus_b=prepared(hybrid,text='Illustrative context primary source. '+' '.join('primaryword'+chr(97+i) for i in range(20)))
    search_b=ask(hybrid,corpus_b)
    context.create(search_b['id'],'Illustrative context',uuid4())
    run_b=paper['run'](snapshot_override=corpus_b)
    draft_b=reviews.evidence_view(run_b,paper['evidence'],registry)['draft']
    b=assertion(draft_b)
    data={'label':'Independently supported study','design':None,'identity_basis':None,'potential_duplicate_ids':[]}
    original=registry.save_record(RecordInput(draft_id=draft_b['id'],record_id=None,expected_revision_id=None,
                  type='study',data=data,source_assertion_ids=[b['id']],identity_ambiguity=False))
    link=registry.save_record(RecordInput(draft_id=draft_b['id'],record_id=None,expected_revision_id=None,
                  type='document_study',data={'document_id':b['document_id'],'study_id':original['id']},
                  source_assertion_ids=[b['id']],identity_ambiguity=False))
    reviewed_link=registry.review(ReviewInput(draft_id=draft_b['id'],record_id=link['id'],expected_revision_id=link['revision_id'],
                                    decision='accept',method='agent_assessment',human_attestation=False,reason='Checked B-only source'))
    archive_search=ask(hybrid,corpus_b,filters={'include_unknown':True})
    context.create(archive_search['id'],'Illustrative context',uuid4())
    archived_run=paper['run'](filters={'include_unknown':True},snapshot_override=corpus_b)
    archived_draft=reviews.evidence_view(archived_run,paper['evidence'],registry)['draft']
    body={'run_id':archived_run,'claims':[{'claim_id':c['id'],'text':c['claim_text']} for c in archived_draft['claims']],
          'notes':'','acknowledge_partial':True}
    archived=verify(paper,briefs.create(body,uuid4())['brief'])
    assert archived['status']=='verified', [i['code'] for i in archived['issues']]
    saved=export(paper,archived,'json')
    before=registry.snapshot_detail(reviews.get(archived_run)['registry_snapshot_id'])
    assert sorted(r['revision_id'] for r in before['records'])==sorted([original['revision_id'],reviewed_link['revision_id']])

    doc_a,chunkset,_,corpus_a=prepared(hybrid,text='Separate illustrative source for dependency closure. '+' '.join('secondaryword'+chr(97+i) for i in range(20)))
    search=ask(hybrid,corpus_a)
    context.create(search['id'],'Illustrative context',uuid4())
    run_a=paper['run'](snapshot_override=corpus_a)
    draft_a=reviews.evidence_view(run_a,paper['evidence'],registry)['draft']
    a=assertion(draft_a)
    assert a['document_id']==str(doc_a) and str(doc_a)!=b['document_id']
    updated=registry.save_record(RecordInput(draft_id=draft_a['id'],record_id=original['id'],expected_revision_id=original['revision_id'],
                    type='study',data={**data,'label':'Updated on source A'},source_assertion_ids=[a['id']],identity_ambiguity=False))
    with registry.store.connect() as c:
        touched=registry.store.snapshot(c,original['dataset_id'])
        assert sorted(touched['record_revision_ids'])==sorted([updated['revision_id'],reviewed_link['revision_id']])

    index=hybrid.dense.index
    index.delete_ids=lambda ns,ids:[index.records[ns].pop(i,None) for i in ids]
    class Graph:
        def remove(self,workspace,dataset,snapshot):
            assert str(workspace)==str(paper['settings'].workspace_id) and dataset==original['dataset_id']
            assert snapshot!=before['snapshot']['id']
    cleaner=RemovalService(IngestionService(paper['settings']),index=index,graph=Graph())
    rid=cleaner.remove(doc_a,doc_a,chunkset['document_version_id'],uuid4())['id']
    for _ in range(40):
        if not cleaner.process_next(rid): break
    assert cleaner.get(rid)['status'] in ('complete','retained_shared')
    with registry.store.connect() as c:
        assert not c.execute('SELECT id FROM registry_record_revisions WHERE id=%s',(updated['revision_id'],)).fetchone()
        assert not c.execute('SELECT id FROM registry_assertions WHERE id=%s',(a['id'],)).fetchone()
        current=registry.store.snapshot(c,original['dataset_id'])
    assert registry.snapshot_detail(current['id'])['records']==[]
    assert registry.snapshot_detail(before['snapshot']['id'])==before
    assert briefs.get(archived['id'])['status']=='verified'
    after=briefs.get_export(saved['id'])
    assert after['availability']=='available' and after['content']==saved['content'] and after['content_sha256']==saved['content_sha256']
