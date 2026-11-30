"""Offset-bearing saved artifacts must reopen without rewriting their content.

Only database reads are replaced by in-memory rows; the production service
readback, closed contracts, pin checks, and context selection run unchanged.
"""
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.context.contracts import ContextResult
from app.context.service import CONFIG_HASH, ContextService
from app.retrieval.filters import FilterSpec
from app.retrieval.hybrid_contracts import HybridSearchResult, Parameters
from app.retrieval.hybrid_service import HybridService
from app.retrieval.responses import Usage
from app.retrieval.service import digest


def uid(value):
    return str(UUID(int=value))


def saved_search():
    return {
        'id': uid(1), 'snapshot_id': uid(2),
        'created_at': '2026-11-28T08:49:13.167792-05:00',
        'query_hash': 'a' * 64, 'configuration_hash': 'b' * 64,
        'filters': FilterSpec().model_dump(), 'parameters': Parameters().model_dump(),
        'cached': False, 'retrieval_mode': 'hybrid',
        'branches': {name: {'status': 'skipped_empty_scope', 'hits': []}
                     for name in ('dense', 'lexical')},
        'results': [],
        'scope_counts': {key: 0 for key in ('total_documents', 'total_chunks',
                        'eligible_documents', 'eligible_chunks',
                        'excluded_unknown_documents', 'excluded_unknown_chunks')},
        'candidate_count': 0, 'rejected_count': 0, 'warnings': [],
        'usage': Usage().model_dump(),
        'events': [{'id': uid(3), 'stage': 'fuse', 'status': 'succeeded',
                    'started_at': '2026-11-28T08:49:18.004174-05:00',
                    'ended_at': '2026-11-28T08:49:18.612395-05:00',
                    'elapsed_ms': 608.221, 'counts': {}}],
        'trace_id': uid(4), 'trace_delivery_status': 'disabled',
    }


def saved_context():
    return {
        'id': uid(5), 'search_id': uid(1), 'snapshot_id': uid(2),
        'query_hash': 'a' * 64, 'configuration_hash': CONFIG_HASH,
        'created_at': '2026-11-28T08:49:19.457510-05:00',
        'cached': False, 'mode': 'empty', 'model': 'bge-reranker-v2-m3',
        'warnings': [], 'candidates': [], 'context_chunk_ids': [], 'context_tokens': 0,
        'usage': {'rerank_calls': 0, 'rerank_units': None, 'estimated_rerank_usd': 0,
                  'reserved_rerank_usd': 0, 'uncertain': False, 'cost_status': 'partial'},
        'trace_id': uid(6), 'trace_delivery_status': 'disabled',
    }


class ReadOnlyStore:
    def __init__(self, table, row, snapshot=None):
        self.table, self.row, self.saved_snapshot = table, row, snapshot

    @contextmanager
    def connect(self):
        yield self

    def execute(self, query, params):
        assert query == f'SELECT * FROM {self.table} WHERE workspace_id=%s AND id=%s'
        assert params == (uid(7), self.row['id'])
        return SimpleNamespace(fetchone=lambda: deepcopy(self.row))

    def snapshot(self, identity):
        assert identity == self.saved_snapshot['id']
        return deepcopy(self.saved_snapshot)


def test_saved_workflow_search_and_context_reopen_in_utc_without_mutation():
    search, context = saved_search(), saved_context()
    original_search, original_context = deepcopy(search), deepcopy(context)
    hybrid = object.__new__(HybridService)
    hybrid.settings = SimpleNamespace(workspace_id=uid(7))
    snapshot = {'id': uid(2), 'configuration_hash': 'b' * 64}
    request = hybrid._request(snapshot, search['query_hash'], FilterSpec(), Parameters())
    hybrid.store = ReadOnlyStore('hybrid_searches', {
        'id': uid(1), 'snapshot_id': uid(2), 'query_hash': search['query_hash'],
        'request': request, 'request_hash': digest(request), 'result': search,
        'audit': {'branches': search['branches']},
    }, snapshot)
    hybrid._resolved = lambda row, spec: (None, [], [])
    hybrid.dense = SimpleNamespace(_recover_usage=lambda *_: None)
    service = object.__new__(ContextService)
    service.settings, service.hybrid = hybrid.settings, hybrid
    service.store = ReadOnlyStore('contexts', {
        'id': uid(5), 'search_id': uid(1), 'result': context,
        'request_hash': digest({'search_id': uid(1), 'query_hash': 'a' * 64,
                                'configuration_hash': CONFIG_HASH}),
    })

    reopened = hybrid.get_search(uid(1))
    assert reopened['created_at'] == '2026-11-28T13:49:13.167792Z'
    assert reopened['events'][0]['started_at'] == '2026-11-28T13:49:18.004174Z'
    assert reopened['events'][0]['ended_at'] == '2026-11-28T13:49:18.612395Z'
    assert service.get(uid(5))['created_at'] == '2026-11-28T13:49:19.457510Z'
    assert search == original_search and context == original_context
    assert {k: v for k, v in reopened.items() if k not in ('created_at', 'events')} == {
        k: v for k, v in search.items() if k not in ('created_at', 'events')}


@pytest.mark.parametrize('stamp,want', [
    ('2026-11-29T00:49:13+11:00', '2026-11-28T13:49:13Z'),
    ('2026-11-28T13:49:13+00:00', '2026-11-28T13:49:13Z'),
    ('2026-11-28T13:49:13Z', '2026-11-28T13:49:13Z'),
])
def test_closed_search_and_context_serialization_preserves_the_instant(stamp, want):
    search, context = saved_search(), saved_context()
    search['created_at'] = context['created_at'] = stamp
    search['events'][0].update(started_at=stamp, ended_at=None, status='running')
    result = HybridSearchResult.model_validate(search).model_dump(mode='json')
    assert result['created_at'] == result['events'][0]['started_at'] == want
    assert result['events'][0]['ended_at'] is None
    assert ContextResult.model_validate(context).model_dump(mode='json')['created_at'] == want


@pytest.mark.parametrize('field', ['search_created', 'stage_started', 'stage_ended', 'context_created'])
def test_readback_rejects_naive_timestamps_instead_of_guessing_timezone(field):
    search, context = saved_search(), saved_context()
    naive = '2026-11-28T08:49:13'
    if field == 'context_created':
        context['created_at'] = naive
        with pytest.raises(ValidationError):
            ContextResult.model_validate(context)
    else:
        if field == 'search_created': search['created_at'] = naive
        else: search['events'][0]['started_at' if field == 'stage_started' else 'ended_at'] = naive
        with pytest.raises(ValidationError):
            HybridSearchResult.model_validate(search)
