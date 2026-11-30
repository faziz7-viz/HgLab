"""Targeted workers use isolated illustrative sources and provider doubles only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event
from uuid import uuid4

import pytest

from app.config import Settings
from app.retrieval.hybrid_service import HybridService
from app.retrieval.providers import RetrievalError
from app.retrieval.service import RetrievalService
from test_retrieval_service import Embeddings, Index, selected


@pytest.fixture(params=['dense', 'hybrid'])
def processor(request, tmp_path):
    settings = Settings(workspace_id=uuid4(), langsmith_enabled=False, artifact_dir=tmp_path)
    cls = RetrievalService if request.param == 'dense' else HybridService
    service = cls(settings, embeddings=Embeddings(), index=Index(), reconcile_wait=lambda _: None)
    service.store.initialize()
    yield service
    with service.store.connect() as connection:
        connection.execute('DELETE FROM ingestion_workspaces WHERE id=%s', (settings.workspace_id,))


def dense_service(service):
    return service.dense if isinstance(service, HybridService) else service


def pending(service):
    dense = dense_service(service)
    document, saved = selected(dense)
    parent = dense.submit([saved['id']], uuid4())['snapshot']
    if isinstance(service, HybridService):
        # Only this isolated fixture's dense queue has work at this point.
        assert dense.process_next()
        snapshot = service.submit(parent['id'], uuid4())['snapshot']
    else:
        snapshot = parent
    return {'id': snapshot['id'], 'document': document, 'parent': parent['id']}


def queued_pair(service):
    # The ordinary queue orders by UUID, not submission time. Target the latter
    # UUID so falling back to process_next would consume the unrelated job.
    return sorted([pending(service), pending(service)], key=lambda item: item['id'])


def checkpoint(service, identity):
    return deepcopy(service.store.snapshot(identity)['state'])


def provider_state(service):
    dense = dense_service(service)
    return deepcopy((dense.embeddings.calls, dense.index.records, dense.index.queries))


def test_targeted_processing_leaves_earlier_queue_job_unchanged(processor):
    earlier, target = queued_pair(processor)
    original = checkpoint(processor, earlier['id'])
    assert processor.process_snapshot(target['id']) is True
    result = processor.get_snapshot(target['id'])
    assert result['status'] == ('ready' if isinstance(processor, HybridService) else 'dense_ready')
    assert result['attempt'] == 1
    assert checkpoint(processor, earlier['id']) == original
    if isinstance(processor, HybridService):
        with processor.store.connect() as connection:
            assert connection.execute('SELECT count(*) AS n FROM hybrid_lexical_rows WHERE workspace_id=%s AND snapshot_id=%s',
                                      (processor.settings.workspace_id, earlier['id'])).fetchone()['n'] == 0
    else:
        namespace = processor.store.snapshot(earlier['id'])['namespace']
        assert namespace not in processor.index.records
    # Ordinary dispatch still consumes the pending job after the explicit one.
    assert processor.process_next() is True
    assert processor.get_snapshot(earlier['id'])['attempt'] == 1
    assert processor.process_next() is False


@pytest.mark.parametrize('identity', [None, '', 'not-a-uuid'])
def test_invalid_target_never_falls_back_to_queue(processor, identity):
    target = pending(processor)
    before = checkpoint(processor, target['id'])
    providers = provider_state(processor)
    with pytest.raises(RetrievalError, match='INVALID_REQUEST'):
        processor.process_snapshot(identity)
    assert checkpoint(processor, target['id']) == before
    assert provider_state(processor) == providers


def test_unknown_target_never_falls_back_even_while_worker_lock_is_busy(processor):
    target = pending(processor)
    before = checkpoint(processor, target['id'])
    providers = provider_state(processor)
    label = 'hybrid' if isinstance(processor, HybridService) else 'operations'
    with processor.store.serialized(label):
        with pytest.raises(RetrievalError, match='NOT_FOUND'):
            processor.process_snapshot(uuid4())
    with pytest.raises(RetrievalError, match='NOT_FOUND'):
        processor.process_snapshot(uuid4())
    assert checkpoint(processor, target['id']) == before
    assert provider_state(processor) == providers


def test_foreign_target_is_not_found_and_changes_neither_workspace(processor, tmp_path):
    local = pending(processor)
    settings = processor.settings.model_copy(update={'workspace_id': uuid4(), 'artifact_dir': tmp_path / 'foreign'})
    other = type(processor)(settings, embeddings=Embeddings(), index=Index(), reconcile_wait=lambda _: None)
    other.store.initialize()
    try:
        foreign = pending(other)
        local_before = checkpoint(processor, local['id'])
        foreign_before = checkpoint(other, foreign['id'])
        providers = provider_state(processor)
        with pytest.raises(RetrievalError, match='NOT_FOUND'):
            processor.process_snapshot(foreign['id'])
        assert checkpoint(processor, local['id']) == local_before
        assert checkpoint(other, foreign['id']) == foreign_before
        assert provider_state(processor) == providers
    finally:
        with other.store.connect() as connection:
            connection.execute('DELETE FROM ingestion_workspaces WHERE id=%s', (settings.workspace_id,))


def test_terminal_ready_target_is_noop_with_another_pending_job(processor):
    earlier, target = queued_pair(processor)
    assert processor.process_snapshot(target['id']) is True
    earlier_before = checkpoint(processor, earlier['id'])
    terminal_before = checkpoint(processor, target['id'])
    providers = provider_state(processor)
    assert processor.process_snapshot(target['id']) is False
    assert checkpoint(processor, earlier['id']) == earlier_before
    assert checkpoint(processor, target['id']) == terminal_before
    assert provider_state(processor) == providers


def test_target_reconciliation_failure_and_terminal_retry_do_not_consume_queue(processor):
    earlier, target = queued_pair(processor)
    original = checkpoint(processor, earlier['id'])
    dense_service(processor).index.delay = 100
    assert processor.process_snapshot(target['id']) is True
    failed = processor.get_snapshot(target['id'])
    assert failed['status'] == 'failed' and failed['error_code'] == 'RECONCILIATION_INCOMPLETE'
    assert failed['attempt'] == 1 and failed['retryable']
    assert checkpoint(processor, earlier['id']) == original
    providers = provider_state(processor)
    terminal = checkpoint(processor, target['id'])
    assert processor.process_snapshot(target['id']) is False
    assert checkpoint(processor, target['id']) == terminal
    assert checkpoint(processor, earlier['id']) == original
    assert provider_state(processor) == providers
    # Only the existing explicit retry can reopen a failed target; it keeps the
    # same journal and cached vectors and does not take the unrelated job.
    dense_service(processor).index.delay = 0
    processor.retry(target['id'])
    assert processor.process_snapshot(target['id']) is True
    assert processor.get_snapshot(target['id'])['attempt'] == 2
    assert checkpoint(processor, earlier['id']) == original
    assert dense_service(processor).embeddings.calls == providers[0]


def test_target_source_revocation_fails_closed_without_consuming_queue(processor):
    earlier, target = queued_pair(processor)
    original = checkpoint(processor, earlier['id'])
    providers = provider_state(processor)
    with processor.store.connect() as connection:
        connection.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",
                           (processor.settings.workspace_id, target['document']))
    assert processor.process_snapshot(target['id']) is True
    revoked = processor.get_snapshot(target['id'])
    assert revoked['status'] == 'revoked' and revoked['error_code'] == 'SNAPSHOT_REVOKED'
    assert revoked['attempt'] == 1 and not revoked['retryable']
    terminal = checkpoint(processor, target['id'])
    assert processor.process_snapshot(target['id']) is False
    assert checkpoint(processor, target['id']) == terminal
    assert checkpoint(processor, earlier['id']) == original
    assert provider_state(processor) == providers


def test_concurrent_target_and_queue_workers_cannot_duplicate_or_steal_work(processor):
    earlier, target = queued_pair(processor)
    earlier_before = checkpoint(processor, earlier['id'])
    dense = dense_service(processor)
    # Block at the external index boundary while the actual DB ownership lock is
    # held. The second service has an independent DB connection and shared fake
    # provider state, as separate worker processes would share a provider index.
    entered, release = Event(), Event()
    original_validate = dense.index.validate_index
    calls = []
    def blocked_validate():
        calls.append(True)
        entered.set()
        if not release.wait(10):
            raise RuntimeError('isolated test worker was not released')
        return original_validate()
    dense.index.validate_index = blocked_validate
    competing = type(processor)(processor.settings, embeddings=dense.embeddings, index=dense.index,
                               reconcile_wait=lambda _: None)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(processor.process_snapshot, target['id'])
        try:
            assert entered.wait(10), 'first worker did not reach its owned provider boundary'
            assert competing.process_snapshot(target['id']) is False
            assert competing.process_next() is False
            assert checkpoint(processor, earlier['id']) == earlier_before
        finally:
            release.set()
        assert first.result(timeout=10) is True
    assert calls == [True]
    assert processor.get_snapshot(target['id'])['attempt'] == 1
    assert competing.process_snapshot(target['id']) is False
    assert checkpoint(processor, earlier['id']) == earlier_before
