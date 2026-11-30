"""Append-only registry persistence; callers hold the dataset transaction lock."""
from pathlib import Path
from uuid import uuid4
from psycopg.types.json import Jsonb
from app.evidence.store import EvidenceStore
from app.retrieval.providers import RetrievalError
from app.retrieval.service import now

TYPES = ('study', 'document_study', 'analysis', 'cohort', 'cohort_use', 'overlap_assertion', 'meta_membership')

class RegistryStore(EvidenceStore):
    def initialize(self):
        super().initialize()
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m09-schema-initialize'))")
            c.execute(Path(__file__).with_name('schema.sql').read_text())

    def research_dataset(self, c):
        c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'{self._workspace}:registry-dataset',))
        row = c.execute("SELECT * FROM registry_datasets WHERE workspace_id=%s AND kind='research'", (self._workspace,)).fetchone()
        if not row:
            row = c.execute("INSERT INTO registry_datasets(id,workspace_id,kind,label) VALUES(%s,%s,'research','Research registry') RETURNING *", (uuid4(), self._workspace)).fetchone()
        return row

    def lock(self, c, dataset_id):
        row = c.execute('SELECT * FROM registry_datasets WHERE id=%s AND workspace_id=%s FOR UPDATE', (dataset_id, self._workspace)).fetchone()
        if not row: raise RetrievalError('NOT_FOUND')
        return row

    def current(self, c, dataset_id):
        return [row['payload'] for row in c.execute('''SELECT DISTINCT ON (r.record_id) r.payload FROM registry_record_revisions r
            WHERE r.dataset_id=%s AND r.workspace_id=%s AND NOT EXISTS(SELECT 1 FROM source_removal_registry t
              WHERE t.dataset_id=r.dataset_id AND t.kind IN ('registry_record_revisions','hidden_registry_head')
              AND t.record_id=r.record_id AND t.revision>=r.revision)
            ORDER BY r.record_id,r.revision DESC''', (dataset_id, self._workspace)).fetchall()]

    def append_record(self, c, dataset_id, record_id, expected_revision_id, kind, data, assertions, ambiguous, *, status='proposed', review=None, revision_id=None):
        head = self.lock(c, dataset_id)
        current = self.current(c, dataset_id)
        previous = next((r for r in current if r['id'] == str(record_id)), None) if record_id else None
        if record_id and (not previous or previous['revision_id'] != str(expected_revision_id) or previous['type'] != kind):
            raise RetrievalError('REGISTRY_CONFLICT')
        if not record_id and len(current) >= 200: raise RetrievalError('REGISTRY_LIMIT_REACHED')
        record = {'id': str(record_id or uuid4()), 'dataset_id': str(dataset_id), 'type': kind,
                  'revision_id': str(revision_id or uuid4()), 'revision': previous['revision'] + 1 if previous else 1,
                  'status': status, 'data': data, 'source_assertion_ids': [str(i) for i in assertions],
                  'identity_ambiguity': ambiguous, 'created_at': now(), 'latest_review': review}
        c.execute('INSERT INTO registry_record_revisions(id,workspace_id,dataset_id,record_id,type,revision,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                  (record['revision_id'], self._workspace, dataset_id, record['id'], kind, record['revision'], Jsonb(record)))
        c.execute('UPDATE registry_datasets SET revision=%s WHERE id=%s', (head['revision'] + 1, dataset_id))
        return record

    def snapshot(self, c, dataset_id):
        head = self.lock(c, dataset_id)
        existing = c.execute('SELECT payload FROM registry_snapshots WHERE dataset_id=%s AND revision=%s', (dataset_id, head['revision'])).fetchone()
        if existing: return existing['payload']
        records = self.current(c, dataset_id)
        snapshot = {'id': str(uuid4()), 'dataset_id': str(dataset_id), 'revision': head['revision'],
                    'record_revision_ids': sorted(r['revision_id'] for r in records), 'graph_projection_revision': None, 'created_at': now()}
        names = {'study':'study_revision_ids','document_study':'document_study_link_revision_ids','analysis':'analysis_revision_ids',
                 'cohort':'cohort_revision_ids','cohort_use':'cohort_use_revision_ids','overlap_assertion':'overlap_assertion_revision_ids',
                 'meta_membership':'meta_membership_revision_ids'}
        for kind, field in names.items(): snapshot[field] = sorted(r['revision_id'] for r in records if r['type'] == kind)
        c.execute('INSERT INTO registry_snapshots(id,workspace_id,dataset_id,revision,payload) VALUES(%s,%s,%s,%s,%s)',
                  (snapshot['id'], self._workspace, dataset_id, head['revision'], Jsonb(snapshot)))
        from app.graph.store import enqueue_snapshot
        enqueue_snapshot(c, self._workspace, snapshot)
        return snapshot
