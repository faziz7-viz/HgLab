from uuid import uuid4
import pytest
from test_hybrid_service import hybrid, prepared, ask
from app.retrieval.providers import RetrievalError

class Reranker:
    def __init__(self, response=None):
        self.calls = 0
        self.response = response
    def rerank(self, question, candidates):
        self.calls += 1
        if isinstance(self.response, Exception):
            raise self.response
        return self.response if self.response is not None else {'model':'bge-reranker-v2-m3', 'data': [{'index': i, 'score': 1.0-i/100} for i in range(min(10,len(candidates)))], 'usage': {'rerank_units': 1}}

@pytest.fixture
def context(hybrid):
    from app.context.service import ContextService
    service = ContextService(hybrid.settings, hybrid=hybrid, reranker=Reranker())
    service.store.initialize()
    return service

def test_context_is_cached_and_preserves_canonical_candidates(context, hybrid):
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    first = context.create(search['id'], 'Illustrative context', uuid4())
    assert first['mode'] == 'reranked' and first['candidates'][0]['candidate'] == search['results'][0]
    second = context.create(search['id'], 'Illustrative context', uuid4())
    assert second['cached'] and second['id'] == first['id'] and context.reranker.calls == 1
    assert context.get(first['id']) == first

def test_wrong_question_and_revocation_fail_closed(context, hybrid):
    document, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    with pytest.raises(RetrievalError, match='INVALID_REQUEST'):
        context.create(search['id'], 'wrong', uuid4())
    result = context.create(search['id'], 'Illustrative context', uuid4())
    with hybrid.store.connect() as connection:
        connection.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
    with pytest.raises(RetrievalError, match='SNAPSHOT_REVOKED'):
        context.get(result['id'])

@pytest.mark.parametrize('response', [
    {'model':'bge-reranker-v2-m3', 'data': [{'index': True, 'score': 0.2}]},
    {'model':'bge-reranker-v2-m3', 'data': [{'index': 99, 'score': 0.2}]},
    {'model':'bge-reranker-v2-m3', 'data': [{'index': 0, 'score': float('nan')}]},
    {'model':'bge-reranker-v2-m3', 'data': [{'index': 0, 'score': 0.2}, {'index': 0, 'score': 0.1}]},
    TimeoutError('secret'),
])
def test_malformed_or_uncertain_provider_falls_back_without_retry(context, hybrid, response):
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    context.reranker.response = response
    result = context.create(search['id'], 'Illustrative context', uuid4())
    assert result['mode'] == 'fused_fallback'
    assert all(c['rerank_rank'] is None and c['rerank_score'] is None for c in result['candidates'])
    assert result['usage']['uncertain'] and context.reranker.calls == 1
    assert context.create(search['id'], 'Illustrative context', uuid4())['cached']
    assert context.reranker.calls == 1

def test_empty_search_never_calls_reranker(context, hybrid):
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot, filters={'year_min': 2200})
    result = context.create(search['id'], 'Illustrative context', uuid4())
    assert result['mode'] == 'empty' and result['context_chunk_ids'] == []
    assert context.reranker.calls == 0 and result['usage']['reserved_rerank_usd'] == 0

def test_scope_change_during_reranking_never_returns_or_saves_evidence(context, hybrid):
    document, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    original = context.reranker.rerank
    def remove(*args):
        response = original(*args)
        with hybrid.store.connect() as c:
            c.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
        return response
    context.reranker.rerank = remove
    with pytest.raises(RetrievalError, match='SNAPSHOT_REVOKED'):
        context.create(search['id'], 'Illustrative context', uuid4())

def test_selection_limits_and_ties():
    from app.context.selection import select
    from app.chunking.splitter import count_tokens
    candidates = [{'chunk_id':f'{i:02}', 'document_id':str(i//3), 'text':'evidence', 'token_count':count_tokens('evidence')} for i in range(12)]
    rows, selected, tokens = select(candidates, {i: 1.0 for i in reversed(range(10))})
    assert selected == ['00', '01', '03', '04', '06', '07', '09']
    assert rows[2]['exclusion_reason'] == 'document_limit'
    assert rows[10]['exclusion_reason'] == 'not_in_rerank_top_n'
    assert [row['rerank_rank'] for row in rows[:10]] == list(range(1,11))
    assert tokens > 0

def test_budget_reservation_is_shared_with_dense(context, hybrid):
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    with context.store.connect() as c:
        c.execute("INSERT INTO context_reservations(id,workspace_id,context_id,reserved_usd,state) SELECT %s,%s,id,5,'uncertain' FROM contexts WHERE false", (uuid4(),hybrid.settings.workspace_id))
    # Daily admission checks the shared ledger before egress.
    from app.context import service
    original = service.total
    service.total = lambda *_: 5
    try:
        with pytest.raises(RetrievalError, match='CONTEXT_BUDGET_EXCEEDED'):
            context.create(search['id'], 'Illustrative context', uuid4())
        assert context.reranker.calls == 0
    finally:
        service.total = original

def test_concurrent_context_admission_uses_one_shared_daily_ledger(context, hybrid, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.context import budget
    _, _, _, snapshot = prepared(hybrid)
    first = ask(hybrid, snapshot)
    second = ask(hybrid, snapshot, parameters={'rrf_k': 20})
    monkeypatch.setattr(budget, 'm00_cost', lambda _: 4.997)
    def run(search):
        try: return context.create(search['id'], 'Illustrative context', uuid4())['mode']
        except RetrievalError as error: return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, [first, second]))
    assert sorted(outcomes) == ['CONTEXT_BUDGET_EXCEEDED', 'reranked']
    assert context.reranker.calls == 1
    with context.store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM context_reservations WHERE workspace_id=%s', (hybrid.settings.workspace_id,)).fetchone()['n'] == 1

def test_selection_rejects_incorrect_canonical_token_count():
    from app.context.selection import select
    with pytest.raises(RetrievalError, match='FILTER_SCOPE_MISMATCH'):
        select([{'chunk_id':str(uuid4()), 'document_id':str(uuid4()), 'text':'evidence', 'token_count':999}], None)

def test_budget_denial_can_retry_same_key_when_budget_becomes_available(context, hybrid, monkeypatch):
    from app.context import budget
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    key = uuid4()
    monkeypatch.setattr(budget, 'm00_cost', lambda _: 5)
    with pytest.raises(RetrievalError, match='CONTEXT_BUDGET_EXCEEDED'):
        context.create(search['id'], 'Illustrative context', key)
    monkeypatch.setattr(budget, 'm00_cost', lambda _: 0)
    assert context.create(search['id'], 'Illustrative context', key)['mode'] == 'reranked'

def test_dense_and_context_concurrent_admission_share_daily_budget(context, hybrid, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.context import budget
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    monkeypatch.setattr(budget, 'm00_cost', lambda _: 4.998)
    def rerank():
        try: return context.create(search['id'], 'Illustrative context', uuid4())['mode']
        except RetrievalError as error: return error.code
    def dense():
        try: return ask(hybrid, snapshot, question='Another new query')['retrieval_mode']
        except RetrievalError as error: return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(rerank), pool.submit(dense)
        outcomes = {a.result(), b.result()}
    assert outcomes in ({'reranked','DENSE_BUDGET_EXCEEDED'}, {'hybrid','CONTEXT_BUDGET_EXCEEDED'})
    with context.store.connect() as c:
        assert budget.total(c, hybrid.settings.workspace_id) <= 5

def test_context_audit_survives_trace_outage_and_contains_no_source_text(context, hybrid):
    class BrokenTracer:
        def record_context(self, *args): raise RuntimeError('SECRET_TRACE_ERROR')
    context.tracer = BrokenTracer()
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    result = context.create(search['id'], 'Illustrative context', uuid4())
    assert result['trace_delivery_status'] == 'failed'
    with context.store.connect() as c:
        audit = c.execute('SELECT audit FROM contexts WHERE id=%s AND workspace_id=%s', (result['id'],hybrid.settings.workspace_id)).fetchone()['audit']
    assert audit['trace_delivery_status'] == 'failed'
    assert {event['stage'] for event in audit['events']} == {'validate_scope','rerank','select_context','finalize'}
    assert all(event['started_at'] and event['ended_at'] and event['status'] == 'succeeded' for event in audit['events'])
    assert 'Illustrative context' not in str(audit) and 'SECRET_TRACE_ERROR' not in str(audit)
    assert all(candidate['candidate']['text'] not in str(audit) for candidate in result['candidates'])

def test_context_failed_scope_revalidation_is_recorded_without_result(context, hybrid):
    document, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    original = context.reranker.rerank
    def remove(*args):
        response = original(*args)
        with hybrid.store.connect() as c:
            c.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
        return response
    context.reranker.rerank = remove
    with pytest.raises(RetrievalError, match='SNAPSHOT_REVOKED'):
        context.create(search['id'], 'Illustrative context', uuid4())
    with context.store.connect() as c:
        row = c.execute('SELECT audit,result FROM contexts WHERE workspace_id=%s', (hybrid.settings.workspace_id,)).fetchone()
    assert row['result'] is None
    assert any(e['stage']=='finalize' and e['status']=='failed' for e in row['audit']['events'])
