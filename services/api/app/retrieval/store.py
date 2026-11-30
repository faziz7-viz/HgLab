"""Small durable dense store; every read is scoped to one local workspace."""
from contextlib import contextmanager
from pathlib import Path
import time
from psycopg.types.json import Jsonb
from app.chunking.store import ChunkingStore
from .providers import RetrievalError

DENSE_AUDIT_FIELDS = ('id','snapshot_id','created_at','query_hash','configuration_hash','cached','candidate_count',
                      'rejected_count','usage','events','trace_id','trace_delivery_status')


class RetrievalStore(ChunkingStore):
    def initialize(self):
        super().initialize()
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m05-schema-initialize'))")
            c.execute(Path(__file__).with_name('schema.sql').read_text())

    @contextmanager
    def serialized(self, label='operations', blocking=True, wait_seconds=5):
        with self.connect() as c:
            key=f'{self._workspace}:dense:{label}'
            if blocking:
                deadline=time.monotonic()+wait_seconds
                acquired=False
                while not acquired:
                    acquired=c.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired',(key,)).fetchone()['acquired']
                    if acquired: break
                    if time.monotonic()>=deadline: raise RetrievalError('DENSE_UNAVAILABLE',retryable=True)
                    time.sleep(min(0.02,max(0,deadline-time.monotonic())))
            else:
                acquired=c.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired',(key,)).fetchone()['acquired']
            try: yield acquired
            finally:
                if acquired: c.execute('SELECT pg_advisory_unlock(hashtext(%s))',(key,))

    def snapshot(self, identity):
        with self.connect() as c:
            row=c.execute('SELECT s.*, st.status, st.payload AS state FROM dense_snapshots s JOIN dense_snapshot_states st ON st.snapshot_id=s.id AND st.workspace_id=s.workspace_id WHERE s.workspace_id=%s AND s.id=%s',(self._workspace,identity)).fetchone()
        if not row: raise RetrievalError('NOT_FOUND')
        return row

    def public_frozen(self,row):
        frozen = row['frozen']
        if row['state']['status']=='revoked':
            ids=[member['document_id'] for member in frozen['members']]
            with self.connect() as c:
                removed={str(r['document_id']) for r in c.execute("SELECT document_id FROM source_removals WHERE workspace_id=%s "
                         "AND document_id=ANY(%s::uuid[])",(self._workspace,ids))}
            frozen={**frozen,'members':[{**m,'title':'Removed source'} if m['document_id'] in removed else m for m in frozen['members']]}
        return frozen

    def save_state(self, identity, payload):
        with self.connect() as c:
            c.execute("UPDATE dense_snapshot_states SET status=%s,payload=%s WHERE snapshot_id=%s AND workspace_id=%s AND (status<>'revoked' OR %s='revoked')",(payload['status'],Jsonb(payload),identity,self._workspace,payload['status']))

    def idempotent(self, operation, key, request_hash):
        with self.connect() as c:
            row=c.execute('SELECT request_hash,object_id FROM dense_idempotency WHERE workspace_id=%s AND operation=%s AND key=%s',(self._workspace,operation,key)).fetchone()
        if row and row['request_hash']!=request_hash: raise RetrievalError('IDEMPOTENCY_CONFLICT')
        return row['object_id'] if row else None

    def bind_key(self,c,operation,key,request_hash,identity):
        c.execute('INSERT INTO dense_idempotency(workspace_id,operation,key,request_hash,object_id) VALUES(%s,%s,%s,%s,%s)',(self._workspace,operation,key,request_hash,identity))
