"""Low-level provider response journal. Not an execution authorization gate.

A worker must additionally enforce run ownership, budget, source eligibility,
absolute deadlines and cancellation at every egress boundary.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import base64
import re
from uuid import UUID

from psycopg.types.json import Jsonb
from app.persistence import PostgresStore


class OutcomeUnknown(RuntimeError):
    pass


class CallJournal(PostgresStore):
    def initialize(self):
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m11-journal-initialize'))")
            c.execute('''CREATE TABLE IF NOT EXISTS review_call_journal (
                workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
                run_id uuid NOT NULL, operation text NOT NULL, revision integer NOT NULL,
                request_hash text NOT NULL, state text NOT NULL,
                response jsonb, usage jsonb, response_hash text,
                PRIMARY KEY (workspace_id, run_id, operation, revision),
                CHECK (revision BETWEEN 1 AND 2),
                CHECK (state IN ('submitted','received')),
                CHECK ((state='submitted' AND response IS NULL AND usage IS NULL AND response_hash IS NULL)
                    OR (state='received' AND response IS NOT NULL AND usage IS NOT NULL AND response_hash IS NOT NULL))
            )''')
            c.execute('ALTER TABLE review_call_journal ADD COLUMN IF NOT EXISTS submitted_at timestamptz')
            c.execute('ALTER TABLE review_call_journal ADD COLUMN IF NOT EXISTS received_at timestamptz')

    @contextmanager
    def owned(self, run_id):
        # Session lock remains held even when the journal's short transactions commit.
        run_id = UUID(str(run_id))
        connection = self.connect()
        key = f'{self._workspace}:review:{run_id}'
        try:
            row = connection.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired', (key,)).fetchone()
            if not row['acquired']:
                raise RuntimeError('Run is already owned')
            self._owner = (run_id, connection)
            yield
        finally:
            self._owner = None
            connection.close()

    def invoke_once(self, run_id, operation, revision, request_hash, provider):
        run_id = UUID(str(run_id))
        if not getattr(self, '_owner', None) or self._owner[0] != run_id:
            raise RuntimeError('Run ownership required')
        # Validate the live session before beginning a new call. This does not
        # replace the worker's fencing-token and eligibility checks.
        self._owner[1].execute('SELECT 1')
        if operation not in {'embedding', 'dense_query', 'rerank', 'extract', 'draft', 'support', 'repair', 'recheck'}:
            raise ValueError('Invalid operation')
        if type(revision) is not int or revision not in (1, 2) or not isinstance(request_hash, str) or not re.fullmatch('[0-9a-f]{64}', request_hash):
            raise ValueError('Invalid call identity')
        with self.connect() as c:
            row = c.execute('SELECT * FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s FOR UPDATE',
                            (self._workspace, run_id, operation, revision)).fetchone()
            if row:
                if row['request_hash'] != request_hash:
                    raise ValueError('Call fingerprint mismatch')
                if row['state'] != 'received':
                    raise OutcomeUnknown('Provider outcome unknown')
                payload = {'response': row['response'], 'usage': row['usage']}
                if self._hash(payload) != row['response_hash']:
                    raise ValueError('Response integrity mismatch')
                return row['response'], row['usage']
            c.execute("INSERT INTO review_call_journal(workspace_id,run_id,operation,revision,request_hash,state,submitted_at) VALUES(%s,%s,%s,%s,%s,'submitted',statement_timestamp())",
                      (self._workspace, run_id, operation, revision, request_hash))
        response, usage = provider()
        payload = {'response': response, 'usage': usage}
        encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
        if not isinstance(response, dict) or not isinstance(usage, dict) or len(encoded) > 134000:
            raise ValueError('Invalid response envelope')
        with self.connect() as c:
            c.execute("UPDATE review_call_journal SET state='received',response=%s,usage=%s,response_hash=%s,received_at=statement_timestamp() WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s AND state='submitted'",
                      (Jsonb(response), Jsonb(usage), sha256(encoded).hexdigest(), self._workspace, run_id, operation, revision))
        return response, usage

    def invoke_raw_once(self, run_id, operation, revision, request_hash, provider):
        def receive():
            raw = provider()
            if not isinstance(raw, bytes) or len(raw) > 100000:
                raise ValueError('Invalid response envelope')
            return {'raw_base64': base64.b64encode(raw).decode('ascii')}, {}
        stored, _ = self.invoke_once(run_id, operation, revision, request_hash, receive)
        try:
            raw = base64.b64decode(stored['raw_base64'], validate=True)
        except (ValueError, KeyError, TypeError):
            raise ValueError('Invalid response envelope') from None
        if len(raw) > 100000:
            raise ValueError('Invalid response envelope')
        return raw

    @staticmethod
    def _hash(payload):
        return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
