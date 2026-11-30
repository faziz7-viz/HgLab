"""Durable M06 state, scoped to the same local workspace as the M05 parent."""
from contextlib import contextmanager
from pathlib import Path

from psycopg.types.json import Jsonb

from .hybrid_contracts import HybridStage, Parameters, Counts
from .providers import RetrievalError
from .responses import Usage
from .service import digest
from .store import RetrievalStore


def _search_audit(payload):
    """Project local diagnostics without duplicating question or source content."""
    fields = ('id', 'snapshot_id', 'created_at', 'query_hash', 'configuration_hash', 'cached',
              'retrieval_mode', 'candidate_count', 'rejected_count', 'trace_id',
              'trace_delivery_status', 'status', 'error_code')
    audit = {field: payload[field] for field in fields if field in payload}
    audit['filter_hash'] = digest(payload['filters'])
    audit['parameters'] = Parameters.model_validate(payload['parameters']).model_dump()
    audit['scope_counts'] = Counts.model_validate(payload['scope_counts']).model_dump()
    audit['usage'] = Usage.model_validate(payload['usage']).model_dump()
    audit['events'] = [HybridStage.model_validate(event).model_dump(mode='json') for event in payload['events']]
    audit['branches'] = {
        name: {
            'status': payload['branches'][name]['status'],
            'hits': [{field: hit[field] for field in ('chunk_id', 'rank', 'score', 'exact_match_count')}
                     for hit in payload['branches'][name]['hits']],
        }
        for name in ('dense', 'lexical')
    }
    candidates = payload['results']
    audit.update(
        candidate_ids=[candidate['chunk_id'] for candidate in candidates],
        candidate_ranks=[candidate['rank'] for candidate in candidates],
        dense_ranks=[candidate['dense_rank'] for candidate in candidates],
        lexical_ranks=[candidate['lexical_rank'] for candidate in candidates],
    )
    return audit


class HybridStore(RetrievalStore):
    @contextmanager
    def connect(self):
        with super().connect() as connection:
            connection.execute("SELECT set_config('statement_timeout','5000',true)")
            yield connection

    def initialize(self):
        super().initialize()
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('m06-schema-initialize'))")
            connection.execute(Path(__file__).with_name('hybrid_schema.sql').read_text())

    def snapshot(self, identity):
        with self.connect() as connection:
            row = connection.execute(
                'SELECT s.*,st.status,st.payload AS state FROM hybrid_snapshots s '
                'JOIN hybrid_snapshot_states st ON st.snapshot_id=s.id AND st.workspace_id=s.workspace_id '
                'WHERE s.workspace_id=%s AND s.id=%s', (self._workspace, identity)
            ).fetchone()
        if not row:
            raise RetrievalError('NOT_FOUND')
        return row

    def save_state(self, identity, payload):
        with self.connect() as connection:
            connection.execute(
                "UPDATE hybrid_snapshot_states SET status=%s,payload=%s WHERE snapshot_id=%s AND workspace_id=%s "
                "AND (status<>'revoked' OR %s='revoked')",
                (payload['status'], Jsonb(payload), identity, self._workspace, payload['status']),
            )

    def revoke(self, row):
        row['state'].update(status='revoked', retryable=False, error_code='SNAPSHOT_REVOKED')
        with self.connect() as connection:
            connection.execute(
                "UPDATE hybrid_snapshot_states SET status='revoked',payload=%s WHERE snapshot_id=%s AND workspace_id=%s",
                (Jsonb(row['state']), row['id'], self._workspace),
            )
            connection.execute("UPDATE hybrid_searches s SET result=NULL FROM hybrid_snapshot_states st "
                               "WHERE (s.workspace_id,s.snapshot_id)=(st.workspace_id,st.snapshot_id) AND NOT st.metadata_superseded "
                               "AND s.snapshot_id=%s AND s.workspace_id=%s", (row['id'], self._workspace))

    def save_search(self, payload, *, completed=False):
        audit = _search_audit(payload)
        with self.connect() as connection:
            if completed:
                # Lock the state before the search row, matching revoke's lock
                # order. A late completion can never restore a revoked result.
                state = connection.execute(
                    'SELECT status FROM hybrid_snapshot_states WHERE snapshot_id=%s AND workspace_id=%s FOR UPDATE',
                    (payload['snapshot_id'], self._workspace),
                ).fetchone()
                if state and state['status'] == 'ready':
                    connection.execute('UPDATE hybrid_searches SET audit=%s,result=%s WHERE id=%s AND workspace_id=%s',
                                       (Jsonb(audit), Jsonb(payload), payload['id'], self._workspace))
            else:
                connection.execute('UPDATE hybrid_searches SET audit=%s WHERE id=%s AND workspace_id=%s',
                                   (Jsonb(audit), payload['id'], self._workspace))
