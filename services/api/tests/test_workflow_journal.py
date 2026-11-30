from uuid import uuid4

import pytest

from test_hybrid_service import hybrid
from app.workflows.journal import CallJournal, OutcomeUnknown


def test_received_response_replays_without_second_egress(hybrid):
    journal = CallJournal(hybrid.settings)
    journal.initialize()
    run_id = uuid4()
    calls = []
    def provider():
        calls.append(1)
        return {'items': []}, {'input_tokens': 3, 'output_tokens': 1}
    with journal.owned(run_id):
        first = journal.invoke_once(run_id, 'extract', 1, 'a' * 64, provider)
        second = journal.invoke_once(run_id, 'extract', 1, 'a' * 64, provider)
    assert first == second == ({'items': []}, {'input_tokens': 3, 'output_tokens': 1})
    assert len(calls) == 1


def test_submitted_without_response_never_reissues(hybrid):
    journal = CallJournal(hybrid.settings)
    journal.initialize()
    run_id = uuid4()
    with journal.owned(run_id):
        with pytest.raises(RuntimeError):
            journal.invoke_once(run_id, 'extract', 1, 'a' * 64, lambda: (_ for _ in ()).throw(RuntimeError()))
        with pytest.raises(OutcomeUnknown):
            journal.invoke_once(run_id, 'extract', 1, 'a' * 64, lambda: pytest.fail('reissued'))


def test_raw_response_is_durable_before_any_parsing(hybrid):
    journal = CallJournal(hybrid.settings)
    journal.initialize()
    run_id = uuid4()
    raw = b'{"status":"completed","output":[]}'
    with journal.owned(run_id):
        assert journal.invoke_raw_once(run_id, 'draft', 1, 'b' * 64, lambda: raw) == raw
        assert journal.invoke_raw_once(run_id, 'draft', 1, 'b' * 64, lambda: pytest.fail('reissued')) == raw
