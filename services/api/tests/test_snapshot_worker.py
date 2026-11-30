"""Worker dispatch checks use in-memory queues and never contact providers or a DB."""
from types import SimpleNamespace

import pytest

from app.jobs import worker


@pytest.fixture
def queues(monkeypatch):
    pending = {name: [name] for name in ('removal', 'import', 'dense', 'hybrid')}
    events = []

    def processor(name):
        def process_next():
            events.append(name)
            if pending[name]:
                pending[name].pop(0)
                return True
            return False
        return process_next

    tracer = SimpleNamespace(close=lambda: events.append('close'))
    ingestion = SimpleNamespace(tracer=tracer, process_next=processor('import'))
    retrieval = SimpleNamespace(index=object(), process_next=processor('dense'))
    hybrid = SimpleNamespace(
        store=SimpleNamespace(initialize=lambda: events.append('initialize')),
        process_next=processor('hybrid'),
    )

    def removals(service, *, index):
        assert service is ingestion and index is retrieval.index
        events.append('removal constructed')
        return SimpleNamespace(process_next=processor('removal'))

    monkeypatch.setattr(worker, 'Settings', lambda: object())
    monkeypatch.setattr(worker, 'IngestionService', lambda settings: ingestion)
    monkeypatch.setattr(worker, 'RetrievalService', lambda settings, *, tracer: retrieval)
    monkeypatch.setattr(worker, 'HybridService', lambda settings, *, tracer: hybrid)
    monkeypatch.setattr(worker, 'RemovalService', removals)
    return SimpleNamespace(pending=pending, events=events, retrieval=retrieval)


@pytest.mark.parametrize('snapshots_only', [False, True])
def test_once_processes_each_selected_queue_without_short_circuiting(monkeypatch, queues, snapshots_only):
    monkeypatch.setattr('sys.argv', ['worker', '--once'] + (['--snapshots-only'] if snapshots_only else []))
    monkeypatch.setattr(worker.time, 'sleep', lambda _: pytest.fail('--once must not sleep'))

    worker.main()

    assert queues.pending['dense'] == []
    assert queues.pending['hybrid'] == []
    if snapshots_only:
        assert queues.pending['import'] == ['import']
        assert queues.pending['removal'] == ['removal']
        assert queues.events == ['initialize', 'dense', 'hybrid', 'close']
    else:
        assert queues.pending['import'] == []
        assert queues.pending['removal'] == []
        assert queues.events == ['initialize', 'removal constructed', 'removal', 'import', 'dense', 'hybrid', 'close']


def test_snapshot_worker_keeps_polling_then_closes_on_interrupt(monkeypatch, queues):
    monkeypatch.setattr('sys.argv', ['worker', '--snapshots-only'])

    def interrupt(delay):
        assert delay == 1
        queues.events.append('sleep')
        raise KeyboardInterrupt

    monkeypatch.setattr(worker.time, 'sleep', interrupt)
    worker.main()

    assert queues.events == ['initialize', 'dense', 'hybrid', 'dense', 'hybrid', 'sleep', 'close']
    assert queues.pending['import'] == ['import']
    assert queues.pending['removal'] == ['removal']


def test_snapshot_worker_sanitizes_errors_and_closes_tracer(monkeypatch, queues, capsys):
    monkeypatch.setattr('sys.argv', ['worker', '--snapshots-only', '--once'])

    def fail():
        raise RuntimeError('private database credentials')

    queues.retrieval.process_next = fail
    worker.main()

    output = capsys.readouterr()
    assert 'retried after recovery' in output.out
    assert 'private database credentials' not in output.out + output.err
    assert queues.events[-1] == 'close'
    assert queues.pending['import'] == ['import']
    assert queues.pending['removal'] == ['removal']
