"""Isolated PostgreSQL hybrid behavior; all source data is illustrative."""
from uuid import uuid4
from importlib.util import find_spec

import pytest
from psycopg.types.json import Jsonb

from app.config import Settings
from app.retrieval.providers import RetrievalError
from test_retrieval_service import Embeddings, Index, selected, ready


class ScopedIndex(Index):
    def query(self, namespace, vector, filters, top_k=40):
        self.queries.append(filters)
        scope = set(filters['chunk_id']['$in'])
        records = self.records.get(namespace, {})
        return {'matches': self.extra_matches + [
            {'id': identity, 'score': 0.9, 'metadata': record['metadata']}
            for identity, record in sorted(records.items()) if identity in scope
        ][:top_k], 'read_units': 1}


@pytest.fixture
def hybrid(tmp_path):
    assert find_spec('app.retrieval.hybrid_service'), 'Hybrid readiness/search service has not been implemented'
    from app.retrieval.hybrid_service import HybridService
    settings = Settings(workspace_id=uuid4(), langsmith_enabled=False, artifact_dir=tmp_path)
    service = HybridService(settings, embeddings=Embeddings(), index=ScopedIndex(), reconcile_wait=lambda _: None)
    service.store.initialize()
    yield service
    with service.store.connect() as connection:
        connection.execute('DELETE FROM ingestion_workspaces WHERE id=%s', (settings.workspace_id,))


def prepared(hybrid, **source):
    document, saved = selected(hybrid.dense, **source)
    parent = hybrid.dense.submit([saved['id']], uuid4())['snapshot']
    hybrid.dense.process_next()
    assert hybrid.dense.get_snapshot(parent['id'])['status'] == 'dense_ready'
    child = hybrid.submit(parent['id'], uuid4())['snapshot']
    assert child['status'] == 'indexing'
    hybrid.process_next()
    snapshot = hybrid.get_snapshot(child['id'])
    assert snapshot['status'] == 'ready', snapshot
    return document, saved, parent, snapshot


def ask(hybrid, snapshot, question='Illustrative context', filters=None, parameters=None, key=None):
    return hybrid.search(snapshot['id'], question, filters or {}, parameters or {}, key or uuid4())


def test_preparation_reconciles_both_indexes_without_embedding_or_provider_writes(hybrid):
    _, _, parent = ready(hybrid.dense)
    calls = len(hybrid.dense.embeddings.calls)
    before = str(hybrid.dense.index.records)
    snapshot = hybrid.submit(parent['id'], uuid4())['snapshot']
    assert snapshot['status'] == 'indexing'
    assert hybrid.process_next()
    result = hybrid.get_snapshot(snapshot['id'])
    assert result['status'] == 'ready'
    assert result['members'] == parent['members']
    assert len(hybrid.dense.embeddings.calls) == calls
    assert str(hybrid.dense.index.records) == before
    assert result['usage']['embedding_calls'] == result['usage']['write_units'] == 0
    assert {event['stage'] for event in result['events']} >= {'index_lexical', 'reconcile_dense', 'reconcile_lexical'}
    assert hybrid.submit(parent['id'], uuid4())['reused']


def test_parent_must_be_ready_and_preparation_failure_requires_explicit_retry(hybrid):
    _, saved = selected(hybrid.dense)
    parent = hybrid.dense.submit([saved['id']], uuid4())['snapshot']
    with pytest.raises(RetrievalError, match='SNAPSHOT_NOT_READY'):
        hybrid.submit(parent['id'], uuid4())
    hybrid.dense.process_next()
    snapshot = hybrid.submit(parent['id'], uuid4())['snapshot']
    hybrid.dense.index.delay = 100
    hybrid.process_next()
    failed = hybrid.get_snapshot(snapshot['id'])
    assert failed['status'] == 'failed' and failed['retryable']
    assert not hybrid.process_next()
    hybrid.dense.index.delay = 0
    hybrid.retry(snapshot['id'])
    hybrid.process_next()
    assert hybrid.get_snapshot(snapshot['id'])['status'] == 'ready'


@pytest.mark.parametrize('change', ['missing', 'metadata', 'vector', 'count'])
def test_dense_ready_parent_does_not_replace_dense_reconciliation(hybrid, change):
    _, _, parent = ready(hybrid.dense)
    namespace = next(iter(hybrid.dense.index.records))
    records = hybrid.dense.index.records[namespace]
    record = next(iter(records.values()))
    if change == 'missing':
        records.pop(record['id'])
    elif change == 'metadata':
        record['metadata']['coverage'] = 'abstract_only'
    elif change == 'vector':
        record['values'] = [0.5] + [0.0] * 1535
    else:
        records[str(uuid4())] = record
    snapshot = hybrid.submit(parent['id'], uuid4())['snapshot']
    hybrid.process_next()
    assert hybrid.get_snapshot(snapshot['id'])['status'] == 'failed'


def test_hybrid_search_has_scoped_branches_canonical_text_and_fusion(hybrid):
    _, _, parent, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot)
    assert result['retrieval_mode'] == 'hybrid'
    assert result['results'] and result['branches']['dense']['status'] == 'succeeded'
    assert result['branches']['lexical']['hits']
    scope = hybrid.dense.index.queries[-1]
    assert scope['generation_id']['$eq'] == parent['id']
    assert set(scope['chunk_id']['$in']) == {candidate['chunk_id'] for candidate in result['results']}
    for candidate in result['results']:
        expected = sum(1 / (60 + candidate[key]) for key in ('dense_rank', 'lexical_rank') if candidate[key])
        assert candidate['score'] == pytest.approx(expected)
        assert candidate['text'] and candidate['dense_score'] == 0.9
    assert result['candidate_count'] == len(result['results'])
    assert result['scope_counts']['eligible_chunks'] == snapshot['chunk_count']
    assert hybrid.get_search(result['id']) == result


def test_empty_scope_has_no_provider_or_embedding_calls(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    calls = len(hybrid.dense.embeddings.calls)
    result = ask(hybrid, snapshot, filters={'year_min': 2200})
    assert result['results'] == [] and result['candidate_count'] == 0
    assert all(branch['status'] == 'skipped_empty_scope' for branch in result['branches'].values())
    assert result['scope_counts']['excluded_unknown_chunks'] == snapshot['chunk_count']
    assert len(hybrid.dense.embeddings.calls) == calls and hybrid.dense.index.queries == []


def test_cache_binds_complete_request_and_reuses_query_vector(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    key = uuid4()
    first = ask(hybrid, snapshot, key=key)
    calls = len(hybrid.dense.embeddings.calls)
    repeated = ask(hybrid, snapshot)
    assert repeated['cached'] and repeated['id'] == first['id']
    changed = ask(hybrid, snapshot, parameters={'rrf_k': 20, 'dense_top_k': 1})
    assert changed['id'] != first['id'] and changed['parameters']['rrf_k'] == 20
    assert len(hybrid.dense.embeddings.calls) == calls
    assert changed['usage']['embedding_calls'] == 0 and changed['usage']['cache_hits'] == 1
    with pytest.raises(RetrievalError, match='IDEMPOTENCY_CONFLICT'):
        ask(hybrid, snapshot, filters={'include_unknown': True}, key=key)


@pytest.mark.parametrize('endpoint', ['status', 'list', 'saved', 'search'])
def test_current_scope_revokes_without_changing_frozen_members(hybrid, endpoint):
    document, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot)
    with hybrid.store.connect() as connection:
        connection.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s", (hybrid.settings.workspace_id, document))
    if endpoint == 'status':
        assert hybrid.get_snapshot(snapshot['id'])['status'] == 'revoked'
    elif endpoint == 'list':
        assert hybrid.list_snapshots()['items'][0]['status'] == 'revoked'
    else:
        with pytest.raises(RetrievalError, match='SNAPSHOT_REVOKED'):
            hybrid.get_search(result['id']) if endpoint == 'saved' else ask(hybrid, snapshot)
    revoked = hybrid.get_snapshot(snapshot['id'])
    assert revoked['members'] == snapshot['members']
    with hybrid.store.connect() as connection:
        assert connection.execute('SELECT result FROM hybrid_searches WHERE id=%s', (result['id'],)).fetchone()['result'] is None


def test_post_query_scope_change_fails_closed(hybrid):
    document, _, _, snapshot = prepared(hybrid)
    original = hybrid.dense.index.query
    def change(*args, **kwargs):
        result = original(*args, **kwargs)
        with hybrid.store.connect() as connection:
            connection.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
        return result
    hybrid.dense.index.query = change
    with pytest.raises(RetrievalError, match='SNAPSHOT_REVOKED'):
        ask(hybrid, snapshot)


@pytest.mark.parametrize('branch', ['dense', 'lexical'])
def test_branch_failure_is_not_an_empty_success_and_audits_omit_question(hybrid, branch):
    _, _, _, snapshot = prepared(hybrid)
    def fail(*args, **kwargs):
        raise RuntimeError('private provider body and secret')
    if branch == 'dense':
        hybrid.dense.index.query = fail
    else:
        hybrid.lexical.search = fail
    question = 'Private illustrative query marker'
    with pytest.raises(RetrievalError):
        ask(hybrid, snapshot, question=question)
    with hybrid.store.connect() as connection:
        saved = connection.execute('SELECT result,audit FROM hybrid_searches WHERE workspace_id=%s', (hybrid.settings.workspace_id,)).fetchone()
    assert saved['result'] is None and saved['audit']['events'][-1]['status'] == 'failed'
    assert question not in str(saved) and 'private provider' not in str(saved)


def test_saved_result_tampering_fails_closed(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot)
    result['filters']['include_unknown'] = True
    with hybrid.store.connect() as connection:
        connection.execute('UPDATE hybrid_searches SET result=%s WHERE id=%s', (Jsonb(result), result['id']))
    with pytest.raises(RetrievalError, match='FILTER_SCOPE_MISMATCH'):
        hybrid.get_search(result['id'])


def test_query_ledger_owner_recovers_usage_and_uncertainty_without_resending(hybrid):
    from app.retrieval.responses import Usage
    _, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot)
    with hybrid.store.connect() as connection:
        reservation = connection.execute('SELECT * FROM dense_reservations WHERE hybrid_search_id=%s', (result['id'],)).fetchone()
        assert reservation['snapshot_id'] is None and reservation['search_id'] is None
        connection.execute("UPDATE dense_reservations SET state='uncertain',actual_usd=NULL,input_tokens=NULL WHERE id=%s", (reservation['id'],))
    calls = len(hybrid.dense.embeddings.calls)
    with pytest.raises(RetrievalError, match='EMBEDDING_UNCERTAIN'):
        hybrid.dense._embed(['Different illustrative input'], Usage().model_dump(), 'hybrid_search:' + result['id'])
    assert len(hybrid.dense.embeddings.calls) == calls
    assert hybrid.get_search(result['id'])['usage']['uncertain']


def test_hybrid_query_receives_quarter_dollar_budget(hybrid):
    from app.retrieval.responses import Usage
    _, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot)
    with hybrid.store.connect() as connection:
        connection.execute("UPDATE dense_reservations SET reserved_usd=0.25,actual_usd=0.25 WHERE hybrid_search_id=%s", (result['id'],))
    calls = len(hybrid.dense.embeddings.calls)
    with pytest.raises(RetrievalError, match='DENSE_BUDGET_EXCEEDED'):
        hybrid.dense._embed(['New illustrative query'], Usage().model_dump(), 'hybrid_search:' + result['id'])
    assert len(hybrid.dense.embeddings.calls) == calls


def test_uncertain_embedding_blocks_same_request_with_new_idempotency_key(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    calls = []
    def uncertain(texts):
        calls.append(texts)
        raise RetrievalError('embedding_unavailable', retryable=True)
    hybrid.dense.embeddings.embed = uncertain
    question = 'New illustrative uncertain query'
    key = uuid4()
    with pytest.raises(RetrievalError, match='embedding_unavailable'):
        ask(hybrid, snapshot, question=question, key=key)
    for retry_key in (key, uuid4()):
        with pytest.raises(RetrievalError, match='EMBEDDING_UNCERTAIN'):
            ask(hybrid, snapshot, question=question, key=retry_key)
    with pytest.raises(RetrievalError, match='EMBEDDING_UNCERTAIN'):
        ask(hybrid, snapshot, question=question, filters={'include_unknown': True}, parameters={'rrf_k': 1})
    assert len(calls) == 1


def test_incomplete_lexical_projection_blocks_search_without_any_provider_calls(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    with hybrid.store.connect() as connection:
        connection.execute('DELETE FROM hybrid_lexical_rows WHERE snapshot_id=%s', (snapshot['id'],))
    calls = len(hybrid.dense.embeddings.calls)
    with pytest.raises(RetrievalError, match='RECONCILIATION_INCOMPLETE'):
        ask(hybrid, snapshot)
    assert len(hybrid.dense.embeddings.calls) == calls and hybrid.dense.index.queries == []


def test_sql_scope_cannot_silently_drop_a_canonical_eligible_id(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    original = hybrid.lexical.eligible_ids
    hybrid.lexical.eligible_ids = lambda *args: original(*args)[1:]
    with pytest.raises(RetrievalError, match='FILTER_SCOPE_MISMATCH'):
        ask(hybrid, snapshot)
    assert hybrid.dense.index.queries == []


def test_successful_empty_lexical_branch_contributes_zero(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot, question='zzzzunmatchedwordzzzz')
    assert result['branches']['lexical'] == {'status': 'succeeded', 'hits': []}
    assert result['results'] and all(candidate['lexical_rank'] is None for candidate in result['results'])


def test_process_restart_preserves_prepared_projection_and_snapshot_identity(hybrid):
    from app.retrieval.hybrid_service import HybridService
    _, _, parent = ready(hybrid.dense)
    key = uuid4()
    original = hybrid.submit(parent['id'], key)['snapshot']
    restarted = HybridService(hybrid.settings, embeddings=hybrid.dense.embeddings, index=hybrid.dense.index, reconcile_wait=lambda _: None)
    restarted.store.initialize()
    assert restarted.submit(parent['id'], key)['snapshot']['id'] == original['id']
    assert restarted.process_next()
    assert restarted.get_snapshot(original['id'])['status'] == 'ready'
    assert not hybrid.process_next()


def test_hybrid_trace_is_safe_and_delivery_failure_keeps_local_success(hybrid):
    records = []
    class Tracer:
        def record_hybrid(self, record):
            records.append(record)
            raise RuntimeError('private delivery failure')
    hybrid.tracer = Tracer()
    _, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot, question='Private illustrative query marker')
    assert result['trace_delivery_status'] == 'failed' and result['results']
    assert records[0]['operation'] == 'index' and records[1]['operation'] == 'search'
    assert records[0]['usage']['embedding_calls'] == 0
    assert records[1]['parameters']['rrf_k'] == 60 and len(records[1]['filter_hash']) == 64
    assert 'Private illustrative query marker' not in str(records) and 'text' not in records[1]


def test_dense_uncertain_query_cannot_be_resent_through_hybrid(hybrid):
    _, _, parent, snapshot = prepared(hybrid)
    calls = []
    def uncertain(texts):
        calls.append(texts)
        raise RetrievalError('embedding_unavailable', retryable=True)
    hybrid.dense.embeddings.embed = uncertain
    question = 'Illustrative unresolved M05 query'
    with pytest.raises(RetrievalError, match='embedding_unavailable'):
        hybrid.dense.search(parent['id'], question, uuid4())
    with pytest.raises(RetrievalError, match='EMBEDDING_UNCERTAIN'):
        ask(hybrid, snapshot, question=question)
    assert len(calls) == 1


def test_hybrid_uncertain_query_cannot_be_resent_through_dense_with_new_key(hybrid):
    _, _, parent, snapshot = prepared(hybrid)
    calls = []
    def uncertain(texts):
        calls.append(texts)
        raise RetrievalError('embedding_unavailable', retryable=True)
    hybrid.dense.embeddings.embed = uncertain
    question = 'Illustrative unresolved M06 query'
    with pytest.raises(RetrievalError, match='embedding_unavailable'):
        ask(hybrid, snapshot, question=question)
    with pytest.raises(RetrievalError, match='EMBEDDING_UNCERTAIN'):
        hybrid.dense.search(parent['id'], question, uuid4())
    assert len(calls) == 1


def test_shared_embedding_boundary_blocks_cross_owner_uncertainty(hybrid):
    from app.retrieval.responses import Usage
    _, _, parent, snapshot = prepared(hybrid)
    calls = []
    def uncertain(texts):
        calls.append(texts)
        raise RetrievalError('embedding_unavailable', retryable=True)
    hybrid.dense.embeddings.embed = uncertain
    question = 'Illustrative uncertain boundary query'
    with pytest.raises(RetrievalError, match='embedding_unavailable'):
        hybrid.dense.search(parent['id'], question, uuid4())
    # A durable new hybrid owner bypasses the route-level advisory check. The
    # shared reservation boundary must still reject it while holding budget lock.
    owner = uuid4()
    with hybrid.store.connect() as connection:
        connection.execute('INSERT INTO hybrid_searches(id,workspace_id,snapshot_id,query_hash,request_hash,request) VALUES(%s,%s,%s,%s,%s,%s)',
                           (owner, hybrid.settings.workspace_id, snapshot['id'], '0' * 64, '1' * 64, Jsonb({})))
    with pytest.raises(RetrievalError, match='EMBEDDING_UNCERTAIN'):
        hybrid.dense._embed([question], Usage().model_dump(), 'hybrid_search:' + str(owner))
    assert len(calls) == 1


def test_dense_search_still_initializes_and_embeds_without_hybrid_schema(tmp_path, monkeypatch):
    from psycopg import sql
    from app.persistence import PostgresStore
    from app.retrieval.service import RetrievalService
    settings = Settings(workspace_id=uuid4(), langsmith_enabled=False, artifact_dir=tmp_path)
    original_connect = PostgresStore.connect
    schema = 'm05_only_' + uuid4().hex
    store = PostgresStore(settings)
    with original_connect(store) as connection:
        connection.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    def isolated_connect(self):
        connection = original_connect(self)
        connection.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
        return connection
    try:
        with monkeypatch.context() as patch:
            patch.setattr(PostgresStore, 'connect', isolated_connect)
            dense = RetrievalService(settings, embeddings=Embeddings(), index=Index(), reconcile_wait=lambda _: None)
            dense.store.initialize()
            _, _, snapshot = ready(dense)
            with dense.store.connect() as connection:
                assert connection.execute("SELECT to_regclass('hybrid_searches') AS relation").fetchone()['relation'] is None
                assert not connection.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=%s AND table_name='dense_reservations' AND column_name='hybrid_search_id'", (schema,)).fetchone()
            result = dense.search(snapshot['id'], 'Illustrative standalone M05 question', uuid4())
            assert result['results'] and result['usage']['embedding_calls'] == 1
    finally:
        with original_connect(store) as connection:
            connection.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


@pytest.mark.parametrize('field', ['parameters', 'branches', 'results', 'scope_counts'])
def test_cached_configuration_branch_ranks_canonical_text_and_scope_are_bound(hybrid, field):
    _, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid, snapshot)
    if field == 'parameters':
        result[field]['fused_top_k'] = 1
    elif field == 'branches':
        result[field]['lexical']['hits'][0]['score'] += 1
    elif field == 'results':
        result[field][0]['text'] = 'Tampered illustrative passage'
    else:
        result[field]['eligible_chunks'] += 1
    with hybrid.store.connect() as connection:
        connection.execute('UPDATE hybrid_searches SET result=%s WHERE id=%s', (Jsonb(result), result['id']))
    with pytest.raises(RetrievalError, match='FILTER_SCOPE_MISMATCH'):
        hybrid.get_search(result['id'])


def test_hybrid_attempts_are_explicit_and_bounded_at_three(hybrid):
    _, _, parent = ready(hybrid.dense)
    snapshot = hybrid.submit(parent['id'], uuid4())['snapshot']
    hybrid.dense.index.delay = 100
    for attempt in (1, 2, 3):
        assert hybrid.process_next()
        failed = hybrid.get_snapshot(snapshot['id'])
        assert failed['status'] == 'failed' and failed['attempt'] == attempt
        if attempt < 3:
            assert failed['retryable']
            assert not hybrid.process_next()
            hybrid.retry(snapshot['id'])
    assert not failed['retryable']
    with pytest.raises(RetrievalError, match='RETRY_NOT_ALLOWED'):
        hybrid.retry(snapshot['id'])


def test_status_revocation_during_final_trace_cannot_be_overwritten_by_worker(hybrid):
    document, _, parent = ready(hybrid.dense)
    snapshot = hybrid.submit(parent['id'], uuid4())['snapshot']
    class Tracer:
        def record_hybrid(self, record):
            with hybrid.store.connect() as connection:
                connection.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
            assert hybrid.get_snapshot(snapshot['id'])['status'] == 'revoked'
            return 'submitted'
    hybrid.tracer = Tracer()
    hybrid.process_next()
    assert hybrid.store.snapshot(snapshot['id'])['state']['status'] == 'revoked'


def test_search_trace_race_cannot_restore_cleared_revoked_results(hybrid):
    document, _, _, snapshot = prepared(hybrid)
    class Tracer:
        def record_hybrid(self, record):
            with hybrid.store.connect() as connection:
                connection.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
            assert hybrid.get_snapshot(snapshot['id'])['status'] == 'revoked'
            return 'submitted'
    hybrid.tracer = Tracer()
    with pytest.raises(RetrievalError, match='SNAPSHOT_REVOKED'):
        ask(hybrid, snapshot)
    with hybrid.store.connect() as connection:
        rows = connection.execute('SELECT result FROM hybrid_searches WHERE workspace_id=%s', (hybrid.settings.workspace_id,)).fetchall()
    assert rows and all(row['result'] is None for row in rows)


@pytest.mark.parametrize('fail_after_fusion', [False, True])
def test_audit_projection_omits_passages_at_every_checkpoint_and_after_revocation(hybrid, monkeypatch, fail_after_fusion):
    passage = 'Illustrative distinctpassagemarker retained only in canonical results.'
    question = 'Illustrative distinctquerymarker'
    document, _, _, snapshot = prepared(hybrid, text=passage)
    checkpoints = []
    original_save = hybrid.store.save_search
    def capture(payload, *, completed=False):
        original_save(payload, completed=completed)
        with hybrid.store.connect() as connection:
            saved = connection.execute('SELECT audit,result FROM hybrid_searches WHERE id=%s', (payload['id'],)).fetchone()
        checkpoints.append((completed, saved))
    monkeypatch.setattr(hybrid.store, 'save_search', capture)
    if fail_after_fusion:
        original_resolve = hybrid._resolved
        resolutions = 0
        def fail_on_finalization(*args):
            nonlocal resolutions
            resolutions += 1
            if resolutions == 2:
                raise RetrievalError('FILTER_SCOPE_MISMATCH')
            return original_resolve(*args)
        monkeypatch.setattr(hybrid, '_resolved', fail_on_finalization)
        with pytest.raises(RetrievalError, match='FILTER_SCOPE_MISMATCH'):
            ask(hybrid, snapshot, question=question)
        assert checkpoints[-1][1]['result'] is None
        assert checkpoints[-1][1]['audit']['events'][-1]['status'] == 'failed'
    else:
        result = ask(hybrid, snapshot, question=question)
        assert result['results'][0]['text'] == passage
        assert hybrid.get_search(result['id']) == result
        assert ask(hybrid, snapshot, question=question)['cached']
        inspected = hybrid.dense.chunks.detail(result['results'][0]['chunk_id'])
        assert inspected['chunk']['text'] == passage
        assert any(completed for completed, _ in checkpoints)
    assert len(checkpoints) > 3
    for _, saved in checkpoints:
        audit = saved['audit']
        assert passage not in str(audit) and 'distinctpassagemarker' not in str(audit)
        assert question not in str(audit) and 'distinctquerymarker' not in str(audit)
        assert 'title' not in str(audit) and 'source_url' not in str(audit) and 'section_path' not in str(audit)
    final_audit = checkpoints[-1][1]['audit']
    assert final_audit['branches']['dense']['hits'][0]['rank'] == 1
    assert final_audit['candidate_ids'] == [final_audit['branches']['dense']['hits'][0]['chunk_id']]
    assert final_audit['candidate_ranks'] == [1] and len(final_audit['filter_hash']) == 64
    with hybrid.store.connect() as connection:
        connection.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
    assert hybrid.get_snapshot(snapshot['id'])['status'] == 'revoked'
    with hybrid.store.connect() as connection:
        revoked = connection.execute('SELECT audit,result FROM hybrid_searches WHERE workspace_id=%s', (hybrid.settings.workspace_id,)).fetchone()
    assert revoked['result'] is None and revoked['audit'] == final_audit
    assert passage not in str(revoked['audit']) and question not in str(revoked['audit'])


def test_dense_response_validation_is_replayable_without_another_provider_query(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    result = ask(hybrid,snapshot)
    row = hybrid.store.snapshot(snapshot['id'])
    from app.retrieval.filters import FilterSpec
    parent, items, identities = hybrid._resolved(row, FilterSpec())
    records = hybrid.dense.index.records[parent['namespace']]
    response = {'matches':[{'id':identity,'score':0.9,'metadata':record['metadata']}
                            for identity,record in sorted(records.items()) if identity in set(identities)], 'read_units':1}
    before = len(hybrid.dense.index.queries)
    payload = {'usage':{'read_units':0},'rejected_count':0,'warnings':[]}
    hits = hybrid._validated_dense_hits(parent,items,identities,response,40,payload)
    assert hits == result['branches']['dense']['hits']
    assert len(hybrid.dense.index.queries) == before


def test_corrected_metadata_revokes_only_affected_scope_and_indexes_new_reviewed_constraints(hybrid):
    from app.ingestion.contracts import MetadataCorrection, CurrentMetadata
    from app.retrieval.filters import FilterSpec
    doc, chunks, old_dense, old_hybrid = prepared(hybrid)
    from app.ingestion.store import IngestionStore
    store = IngestionStore(hybrid.settings)
    original = store.detail(doc)["document"]
    metadata = CurrentMetadata.model_validate(original["metadata"]).model_dump(mode="json")
    metadata.update(variant_ids=["rs123"], study_types=["Study design X"])
    request = MetadataCorrection(expected_metadata_revision_id=original["metadata_revision_id"],
                                 reason="Checked illustrative source", metadata=metadata)
    receipt = store.correct_metadata(doc, request, uuid4())
    assert hybrid.store.snapshot(old_hybrid["id"])["status"] == "revoked"
    assert hybrid.dense.store.snapshot(old_dense["id"])["status"] == "revoked"
    with pytest.raises(RetrievalError, match="SNAPSHOT_REVOKED"):
        ask(hybrid, old_hybrid)
    fresh = hybrid.dense.submit([chunks["id"]], uuid4())["snapshot"]
    assert fresh["members"][0]["metadata_revision_id"] == str(receipt["metadata_revision_id"])
    assert hybrid.dense.process_next()
    child = hybrid.submit(fresh["id"], uuid4())["snapshot"]
    assert hybrid.process_next()
    row = hybrid.store.snapshot(child["id"])
    for variants, types, expected in [(["RS123"],["Study design X"],True),(["rs456"],["Study design X"],False),
                                     (["rs123"],["unrelated"],False)]:
        _, _, ids = hybrid._resolved(row, FilterSpec(variant_ids=variants,study_types=types))
        assert bool(ids) is expected
    result = ask(hybrid, child, filters={"variant_ids":["RS123"], "study_types":["Study design X"]})
    assert result["branches"]["dense"]["hits"] and result["branches"]["lexical"]["hits"]
    calls_before_empty_scope = len(hybrid.dense.embeddings.calls)
    empty = ask(hybrid, child, filters={"variant_ids":["rs456"]})
    assert all(branch["status"] == "skipped_empty_scope" for branch in empty["branches"].values())
    assert len(hybrid.dense.embeddings.calls) == calls_before_empty_scope
    assert set(hybrid.options()["unavailable_metadata"]) == {"human_status","target_ids","phenotype_ids","ancestries"}


def test_library_indexes_current_pins_reports_failures_and_keeps_last_success(hybrid):
    from app.ingestion.contracts import CurrentMetadata, MetadataCorrection
    from app.ingestion.service import IngestionService
    from app.ingestion.store import IngestionStore
    from test_ingestion_service import XML, body

    library = IngestionStore(hybrid.settings)
    doc, chunks = selected(hybrid.dense, metadata_changes={"doi":"10.1234/example"})
    other, extra = selected(hybrid.dense)
    original_version = chunks["document_version_id"]
    def check(status, last_version):
        row = library.detail(doc)["document"]
        summary = next(x for x in library.list_documents()["items"] if x["id"]==str(doc))
        assert (row["indexing_status"],row["last_indexed_version_id"]) == (status,last_version)
        assert summary == row

    check("not_started",None)
    failed_snapshot = hybrid.dense.submit([chunks["id"],extra["id"]],uuid4())["snapshot"]
    with hybrid.store.connect() as c:
        c.execute("""UPDATE dense_snapshot_states SET status='failed',
                  payload=payload || '{"status":"failed","error_code":"DENSE_STAGE_INCOMPLETE"}'::jsonb
                  WHERE snapshot_id=%s AND workspace_id=%s""",(failed_snapshot["id"],hybrid.settings.workspace_id))
    check("failed",None)
    parent = hybrid.dense.submit([chunks["id"]],uuid4())["snapshot"]
    check("sync_pending",None)  # A current attempt can still succeed.
    assert hybrid.dense.process_next()
    check("sync_pending",None)  # Dense-only success is insufficient.
    hybrid.submit(parent["id"],uuid4())
    check("sync_pending",None)
    assert hybrid.process_next()
    check("indexed",original_version)  # The other failed attempt cannot hide ready membership.
    current = library.detail(doc)["document"]
    values = CurrentMetadata.model_validate(current["metadata"]).model_dump(mode="json")
    library.correct_metadata(doc, MetadataCorrection(expected_metadata_revision_id=current["metadata_revision_id"],
        reason="Illustrative source check",metadata={**values,"human_status":"human"}),uuid4())
    check("sync_pending",original_version)
    # Better source bytes are published while the explicitly reviewed metadata remains the head.
    ingestion = IngestionService(hybrid.settings,fetcher=lambda url,hosts:(XML,"application/xml",url))
    ingestion.submit(body(), str(uuid4()))
    assert ingestion.process_next()
    updated = library.detail(doc)["document"]
    assert updated["latest_version_id"] != original_version
    assert updated["latest_version_access_level"] == "full_text"
    check("sync_pending",original_version)
    fresh_parent = hybrid.dense.submit([chunks["id"]],uuid4())["snapshot"]
    assert hybrid.dense.process_next()
    hybrid.submit(fresh_parent["id"],uuid4())
    assert hybrid.process_next()
    check("sync_pending",original_version)  # A newly indexed *old* version is still historical.
    from app.chunking.contracts import ChunkConfig
    active_chunks = hybrid.dense.chunks.build(doc,updated["latest_version_id"],ChunkConfig())["chunk_set"]
    active = hybrid.dense.submit([active_chunks["id"]],uuid4())["snapshot"]
    assert hybrid.dense.process_next()
    hybrid.submit(active["id"],uuid4())
    assert hybrid.process_next()
    check("indexed",updated["latest_version_id"])


def test_library_withholds_readiness_when_another_snapshot_member_is_unavailable(hybrid):
    from app.ingestion.store import IngestionStore
    doc, first = selected(hybrid.dense)
    peer, second = selected(hybrid.dense)
    parent = hybrid.dense.submit([first["id"],second["id"]],uuid4())["snapshot"]
    assert hybrid.dense.process_next()
    hybrid.submit(parent["id"],uuid4())
    assert hybrid.process_next()
    library = IngestionStore(hybrid.settings)
    assert library.detail(doc)["document"]["indexing_status"] == "indexed"
    # A terminal source-state change may precede the next snapshot reconciliation.
    with hybrid.store.connect() as c:
        c.execute("UPDATE documents SET state='quarantined' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,peer))
    summary = library.detail(doc)["document"]
    assert summary["last_indexed_version_id"] == first["document_version_id"]
    assert summary["indexing_status"] == "sync_pending"
