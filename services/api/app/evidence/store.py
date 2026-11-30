from pathlib import Path
from app.context.store import ContextStore

class EvidenceStore(ContextStore):
    def initialize(self):
        super().initialize()
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m08-schema-initialize'))")
            c.execute(Path(__file__).with_name('schema.sql').read_text())
            c.execute('ALTER TABLE evidence_drafts ADD COLUMN IF NOT EXISTS workflow_run_id uuid')
            c.execute('CREATE UNIQUE INDEX IF NOT EXISTS evidence_drafts_workflow_owner ON evidence_drafts(workspace_id,workflow_run_id) WHERE workflow_run_id IS NOT NULL')
            c.execute(Path(__file__).parent.parent.joinpath('registry', 'schema.sql').read_text())
            c.execute(Path(__file__).parent.parent.joinpath('graph', 'schema.sql').read_text())
            from uuid import uuid4
            c.execute("INSERT INTO registry_datasets(id,workspace_id,kind,label) VALUES(%s,%s,'research','Research registry') ON CONFLICT DO NOTHING",(uuid4(),self._workspace))

    def interrupt_active(self):
        # No call is replayed; uncertain per-call reservations remain conserved.
        from psycopg.types.json import Jsonb
        from app.retrieval.service import now
        with self.connect() as c:
            rows=c.execute("SELECT id,result,audit FROM evidence_drafts WHERE workspace_id=%s AND status IN ('queued','running') AND workflow_run_id IS NULL FOR UPDATE",(self._workspace,)).fetchall()
            for row in rows:
                result=row['result'];stamp=now()
                result.update(status='failed',answer_status='insufficient',finished_at=stamp)
                result.setdefault('warnings',[]).append('Draft was interrupted and cannot be replayed automatically.')
                for event in result.get('stages',[]):
                    if event['status']=='running': event.update(status='failed',ended_at=stamp)
                usage=result.get('usage',{})
                calls=c.execute("SELECT count(*) FILTER (WHERE state='uncertain') AS uncertain,COALESCE(sum(actual_usd),0) AS actual FROM evidence_call_reservations WHERE workspace_id=%s AND draft_id=%s",(self._workspace,row['id'])).fetchone()
                if usage:
                    usage['uncertain']=bool(calls['uncertain'])
                if not calls['uncertain']:
                    c.execute("UPDATE evidence_reservations SET state='settled',actual_usd=%s WHERE workspace_id=%s AND draft_id=%s",(calls['actual'],self._workspace,row['id']))
                audit=row['audit'];audit.update(status='failed',answer_status='insufficient',finished_at=stamp,interrupted=True)
                if usage: audit['usage']=usage
                if 'stages' in result: audit['stages']=result['stages']
                c.execute("UPDATE evidence_drafts SET status='failed',result=%s,audit=%s WHERE id=%s AND workspace_id=%s",(Jsonb(result),Jsonb(audit),row['id'],self._workspace))

    def selected_mappings(self, context):
        from app.retrieval.providers import RetrievalError
        selected = set(context['context_chunk_ids'])
        candidates = {entry['candidate']['chunk_id']:entry['candidate'] for entry in context['candidates'] if entry['included']}
        if selected != set(candidates): raise RetrievalError('FILTER_SCOPE_MISMATCH')
        mappings = []
        with self.connect() as c:
            for identity in context['context_chunk_ids']:
                from app.graph.deadline import check as graph_deadline_check
                graph_deadline_check(3)
                row = c.execute('''SELECT ch.payload AS chunk, dm.metadata_revision_id, md.metadata
                    FROM chunks ch JOIN hybrid_snapshots hs ON hs.id=%s AND hs.workspace_id=ch.workspace_id
                    JOIN dense_members dm ON dm.snapshot_id=hs.dense_snapshot_id AND dm.workspace_id=ch.workspace_id AND dm.chunk_set_id=ch.chunk_set_id
                    JOIN document_metadata_revisions md ON md.id=dm.metadata_revision_id AND md.workspace_id=ch.workspace_id
                    WHERE ch.id=%s AND ch.workspace_id=%s''', (context['snapshot_id'],identity,self._workspace)).fetchone()
                if not row: raise RetrievalError('FILTER_SCOPE_MISMATCH')
                chunk, candidate = row['chunk'], candidates[identity]
                if chunk['text'] != candidate['text'] or chunk['document_id'] != candidate['document_id'] or chunk['document_version_id'] != candidate['version_id']: raise RetrievalError('FILTER_SCOPE_MISMATCH')
                for part in chunk['span_mappings']:
                    graph_deadline_check(3)
                    span = c.execute('SELECT payload FROM source_spans WHERE id=%s AND workspace_id=%s AND document_version_id=%s', (part['source_span_id'],self._workspace,chunk['document_version_id'])).fetchone()
                    if not span: raise RetrievalError('FILTER_SCOPE_MISMATCH')
                    value = {'chunk_id':identity, 'source_span_id':part['source_span_id'], 'chunk_text':chunk['text'], 'span_text':span['payload']['raw_text'],
                             'chunk_start':part['chunk_start'],'chunk_end':part['chunk_end'],'source_start':part['source_start'],'source_end':part['source_end'],
                             'coverage':candidate['coverage'], 'quantitative_extraction_eligible':candidate['quantitative_extraction_eligible'],
                             'document_id':candidate['document_id'],'version_id':candidate['version_id'],'metadata_revision_id':str(row['metadata_revision_id']),
                             'title':row['metadata'].get('title'), 'doi':row['metadata'].get('doi'), 'canonical_url':row['metadata'].get('canonical_url'), 'role':part['role']}
                    if value['span_text'][part['source_start']:part['source_end']] != value['chunk_text'][part['chunk_start']:part['chunk_end']]: raise RetrievalError('FILTER_SCOPE_MISMATCH')
                    mappings.append(value)
        return mappings
