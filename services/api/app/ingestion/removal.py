"""Workspace-bound source withdrawal and resumable, exact-target cleanup."""
from uuid import UUID, uuid4

from .contracts import IngestionError

STORES = ('database','artifacts','vectors','graph')
# Every field here is written by ingestion. Digests in arbitrary user metadata
# are never interpreted as artifact references.
ARTIFACT_REFS = """
 SELECT v.document_id,v.workspace_id,v.artifact_root_hash,x.hash FROM document_versions v
 CROSS JOIN LATERAL (VALUES(v.content_hash),(v.payload->>'parsed_artifact_hash'),
 (v.payload->>'normalized_artifact_hash'),(v.payload->>'raw_text_hash')) x(hash)
 UNION ALL
 SELECT j.document_id,j.workspace_id,j.artifact_root_hash,x.hash FROM ingestion_jobs j CROSS JOIN LATERAL
 (VALUES(j.payload->>'upload_hash'),(j.checkpoint->>'content_hash'),(j.checkpoint->>'parsed_result_hash'),
 (j.checkpoint->>'raw_text_hash'),(j.checkpoint->>'normalized_text_hash')) x(hash)
"""


def identity(value):
    try:
        return UUID(str(value))
    except (TypeError,ValueError):
        raise IngestionError('INVALID_REQUEST') from None


class RemovalService:
    def __init__(self, ingestion, *, index=None, graph=None):
        self.store = ingestion.store
        self.settings = ingestion.settings
        self.artifacts = ingestion.artifacts
        self.workspace = self.settings.workspace_id
        self.index = index
        self.graph = graph

    def _view(self,c,row):
        progress = c.execute('SELECT store,status FROM source_removal_targets WHERE removal_id=%s GROUP BY store,status',
                             (row['id'],)).fetchall()
        stores = {}
        for name in STORES:
            states = {s['status'] for s in progress if s['store']==name}
            stores[name] = next((s for s in ('failed','pending','retained_shared') if s in states),'verified')
        return dict(schema_version='m16-removal-v1',id=str(row['id']),document_id=str(row['document_id']),
                    version_id=str(row['version_id']) if row['version_id'] else None,withdrawn=True,status=row['status'],
                    attempt=row['attempt'],retryable=row['status']=='failed',stores=stores,retention='local_audit_and_external_copies')

    def _row(self,c,rid):
        row = c.execute('SELECT * FROM source_removals WHERE workspace_id=%s AND id=%s',(self.workspace,identity(rid))).fetchone()
        if not row:
            raise IngestionError('NOT_FOUND')
        return row

    def get(self,rid):
        with self.store.connect() as c:
            return self._view(c,self._row(c,rid))

    def remove(self,doc,confirmation,version,key):
        doc,confirmation,key = map(identity,(doc,confirmation,key))
        version = identity(version) if version is not None else None
        if confirmation != doc:
            raise IngestionError('INVALID_REQUEST')
        w = self.workspace
        with self.store.connect() as c:
            self.store._lock(c)
            bound = c.execute('SELECT r.* FROM source_removal_keys k JOIN source_removals r ON '
                              '(k.workspace_id,k.removal_id)=(r.workspace_id,r.id) WHERE k.workspace_id=%s AND k.key=%s',
                              (w,key)).fetchone()
            if bound:
                if (bound['document_id'],bound['version_id']) != (doc,version):
                    raise IngestionError('IDEMPOTENCY_CONFLICT')
                return self._view(c,bound)
            # Registry publishers take the dataset lock before sharing source rows.
            c.execute("SELECT id FROM registry_datasets WHERE workspace_id=%s AND kind='research' FOR UPDATE",(w,))
            document = c.execute('SELECT state,latest_version_id FROM documents WHERE workspace_id=%s AND id=%s FOR UPDATE',
                                 (w,doc)).fetchone()
            if not document:
                raise IngestionError('NOT_FOUND')
            row = c.execute('SELECT * FROM source_removals WHERE workspace_id=%s AND document_id=%s',(w,doc)).fetchone()
            if row:
                if row['version_id']!=version:
                    raise IngestionError('REMOVAL_CONFLICT')
            else:
                if document['state']=='removed' or document['latest_version_id']!=version:
                    raise IngestionError('REMOVAL_CONFLICT')
                row = c.execute('INSERT INTO source_removals(id,workspace_id,document_id,version_id,artifact_root_hash) VALUES(%s,%s,%s,%s,%s) RETURNING *',
                                (uuid4(),w,doc,version,self.artifacts.root_hash())).fetchone()
                self._inventory(c,row)
                self._registry_inventory(c,row)
                # M11/M12/M15 triggers still see every original membership here.
                c.execute("UPDATE documents SET state='removed',metadata='{}',warnings='[]' WHERE workspace_id=%s AND id=%s",(w,doc))
                c.execute("UPDATE ingestion_jobs SET status='failed',retryable=false,error_code='NOT_FOUND',"
                          "input_hash='removed:'||id::text,completed_at=COALESCE(completed_at,now()) WHERE workspace_id=%s AND document_id=%s",(w,doc))
                self._revoke(c,doc)
            c.execute('INSERT INTO source_removal_keys(workspace_id,key,removal_id) VALUES(%s,%s,%s)',(w,key,row['id']))
            return self._view(c,row)

    def _inventory(self,c,row):
        w,doc,rid = self.workspace,row['document_id'],row['id']
        c.execute("INSERT INTO source_removal_targets VALUES(%s,'database','','source','pending')",(rid,))
        c.execute("INSERT INTO source_removal_targets SELECT DISTINCT %s,'artifacts',COALESCE(artifact_root_hash, "
                  "(SELECT CASE WHEN count(*)=1 THEN min(root_hash) END FROM source_artifact_roots ar "
                  "WHERE ar.workspace_id=refs.workspace_id),'unknown'),hash,'pending' FROM ("+
                  ARTIFACT_REFS+") refs WHERE workspace_id=%s AND document_id=%s AND hash IS NOT NULL ON CONFLICT DO NOTHING",(rid,w,doc))
        c.execute("""INSERT INTO source_removal_targets SELECT DISTINCT %s,'vectors',s.id::text,ch.id::text,'pending'
            FROM dense_snapshots s JOIN dense_members m ON (m.workspace_id,m.snapshot_id)=(s.workspace_id,s.id)
            JOIN chunks ch ON (ch.workspace_id,ch.chunk_set_id)=(m.workspace_id,m.chunk_set_id)
            WHERE s.workspace_id=%s AND m.document_id=%s ON CONFLICT DO NOTHING""",(rid,w,doc))
        # The registry can cite an outside document through an assertion's
        # original frozen corpus. Cover that dependency even after a graph write
        # interrupted before it could publish its receipt.
        c.execute("""INSERT INTO source_removal_targets SELECT DISTINCT %s,'graph',e.dataset_id::text,e.snapshot_id::text,'pending'
          FROM graph_events e JOIN registry_snapshots s ON s.id=e.snapshot_id AND s.workspace_id=e.workspace_id
          JOIN registry_record_revisions r ON r.workspace_id=e.workspace_id AND r.dataset_id=e.dataset_id
             AND s.payload->'record_revision_ids' ? r.id::text
          JOIN registry_assertions a ON a.workspace_id=e.workspace_id AND a.dataset_id=e.dataset_id
             AND r.payload->'source_assertion_ids' ? a.id::text
          WHERE e.workspace_id=%s AND (a.payload->>'document_id'=%s OR EXISTS (
             SELECT 1 FROM evidence_drafts d JOIN contexts cx ON cx.workspace_id=d.workspace_id AND cx.id=d.context_id
             JOIN hybrid_searches hs ON hs.id=cx.search_id AND hs.workspace_id=cx.workspace_id
             JOIN hybrid_snapshots h ON h.id=hs.snapshot_id AND h.workspace_id=hs.workspace_id
             JOIN dense_members m ON m.workspace_id=h.workspace_id AND m.snapshot_id=h.dense_snapshot_id
             WHERE d.workspace_id=e.workspace_id AND d.id::text=a.payload->>'_draft_id' AND m.document_id=%s))
          ON CONFLICT DO NOTHING""",(rid,w,str(doc),doc))
        c.execute("""INSERT INTO source_removal_targets SELECT DISTINCT %s,'graph',e.dataset_id::text,e.snapshot_id::text,'pending'
          FROM graph_events e JOIN graph_receipts r ON r.event_id=e.id
          WHERE e.workspace_id=%s AND EXISTS(SELECT 1 FROM jsonb_array_elements(r.manifest->'nodes') n
          WHERE n->>'type'='Document' AND n->>'id'=%s) ON CONFLICT DO NOTHING""",(rid,w,str(doc)))

    def _registry_inventory(self,c,row):
        rid,w,doc=row['id'],self.workspace,row['document_id']
        c.execute("""INSERT INTO source_removal_registry(removal_id,kind,id,dataset_id)
          SELECT %s,'registry_assertions',a.id,a.dataset_id FROM registry_assertions a
          JOIN registry_datasets dataset ON dataset.id=a.dataset_id AND dataset.kind='research'
          WHERE a.workspace_id=%s AND (a.payload->>'document_id'=%s OR EXISTS(
            SELECT 1 FROM evidence_drafts d JOIN contexts cx ON cx.id=d.context_id AND cx.workspace_id=d.workspace_id
            JOIN hybrid_searches sr ON sr.id=cx.search_id AND sr.workspace_id=cx.workspace_id
            JOIN hybrid_snapshots h ON h.id=sr.snapshot_id AND h.workspace_id=sr.workspace_id
            JOIN dense_members m ON m.workspace_id=h.workspace_id AND m.snapshot_id=h.dense_snapshot_id
            WHERE d.workspace_id=a.workspace_id AND d.id::text=a.payload->>'_draft_id' AND m.document_id=%s))""",
            (rid,w,str(doc),doc))
        c.execute("""INSERT INTO source_removal_registry SELECT %s,'registry_record_revisions',r.id,r.dataset_id,r.record_id,r.revision
            FROM registry_record_revisions r WHERE r.workspace_id=%s AND EXISTS (SELECT 1 FROM source_removal_registry t
            WHERE t.removal_id=%s AND t.kind='registry_assertions' AND r.payload->'source_assertion_ids' ? t.id::text)""",
            (rid,w,rid))
        # Stable-ID links resolve against a different pinned revision in each
        # snapshot. Hide dangling heads from future snapshots without deleting
        # the independently supported link or its review from earlier ones.
        c.execute("""WITH RECURSIVE records AS MATERIALIZED (
              SELECT r.* FROM registry_record_revisions r JOIN registry_datasets d ON r.dataset_id=d.id
              WHERE r.workspace_id=%s AND d.kind='research'),
            heads AS (SELECT DISTINCT ON(record_id) * FROM records ORDER BY record_id,revision DESC),
            edges AS MATERIALIZED (
              SELECT r.id,dep FROM heads r CROSS JOIN LATERAL (
                SELECT jsonb_array_elements_text(r.payload#>'{data,potential_duplicate_ids}') AS dep
                UNION ALL SELECT x FROM (VALUES(r.payload#>>'{data,study_id}'),(r.payload#>>'{data,analysis_id}'),
                  (r.payload#>>'{data,cohort_id}'),(r.payload#>>'{data,left_cohort_use_id}'),(r.payload#>>'{data,right_cohort_use_id}'),
                  (r.payload#>>'{data,parent_analysis_id}'),(r.payload#>>'{data,member_analysis_id}')) AS refs(x)
                WHERE x IS NOT NULL) AS fields),
            lost(record_id) AS (
              SELECT h.record_id FROM heads h JOIN source_removal_registry t ON t.id=h.id
               WHERE t.removal_id=%s AND t.kind='registry_record_revisions'
              UNION
              SELECT h.record_id FROM heads h JOIN edges e ON e.id=h.id JOIN lost l ON e.dep=l.record_id::text)
            INSERT INTO source_removal_registry
              SELECT %s,'hidden_registry_head',h.id,h.dataset_id,h.record_id,h.revision FROM heads h
              JOIN lost l ON l.record_id=h.record_id WHERE EXISTS (SELECT 1 FROM edges e JOIN lost parent
                  ON e.dep=parent.record_id::text WHERE e.id=h.id) ON CONFLICT DO NOTHING""",(w,rid,rid))
        c.execute("""INSERT INTO source_removal_registry(removal_id,kind,id,dataset_id)
            SELECT %s,'registry_reviews',r.id,r.dataset_id FROM registry_reviews r WHERE r.workspace_id=%s
            AND EXISTS(SELECT 1 FROM source_removal_registry t WHERE t.removal_id=%s AND t.kind='registry_record_revisions'
            AND t.id::text IN (r.payload->>'from_revision_id',r.payload->>'result_revision_id'))""",(rid,w,rid))
        c.execute("""UPDATE registry_datasets SET revision=revision+1 WHERE workspace_id=%s AND id IN (
             SELECT dataset_id FROM source_removal_registry WHERE removal_id=%s)""",(w,rid))

    def _revoke(self,c,doc):
        w = self.workspace
        dense = 'SELECT snapshot_id FROM dense_members WHERE workspace_id=%s AND document_id=%s'
        hybrid = 'SELECT id FROM hybrid_snapshots WHERE dense_snapshot_id IN ('+dense+')'
        for table,selection in (('dense_snapshot_states',dense),('hybrid_snapshot_states',hybrid)):
            c.execute("UPDATE "+table+" SET status='revoked',payload=payload || "
                      """'{"status":"revoked","retryable":false,"error_code":"SNAPSHOT_REVOKED"}'::jsonb """
                      "WHERE workspace_id=%s AND snapshot_id IN ("+selection+")",(w,w,doc))
        from app.retrieval.store import DENSE_AUDIT_FIELDS
        c.execute('UPDATE dense_searches SET result=NULL,audit=COALESCE((SELECT jsonb_object_agg(key,value) '
                  "FROM jsonb_each(audit) WHERE key=ANY(%s)), '{}'::jsonb) WHERE workspace_id=%s AND snapshot_id IN ("+dense+')',
                  (list(DENSE_AUDIT_FIELDS),w,w,doc))
        c.execute('UPDATE hybrid_searches SET result=NULL WHERE workspace_id=%s AND snapshot_id IN ('+hybrid+')',(w,w,doc))

    def retry(self,rid):
        with self.store.connect() as c:
            self.store._lock(c)
            row = self._row(c,rid)
            if row['status']=='failed':
                c.execute("UPDATE source_removal_targets SET status='pending' WHERE removal_id=%s AND status='failed'",(row['id'],))
                c.execute("UPDATE source_removals SET status='pending' WHERE id=%s",(row['id'],))
            elif row['status'] not in ('pending','running'):
                raise IngestionError('RETRY_NOT_ALLOWED')
            return self._view(c,self._row(c,rid))

    def _database(self,c,row):
        doc,w,rid = row['document_id'],self.workspace,row['id']
        self._writer_lock(c,f'{w}:dense:operations')
        self._writer_lock(c,f'{w}:dense:hybrid')
        # Index cache hashes normalize line endings and strip outer whitespace.
        # Preserve a hash when an independent active chunk still owns it.
        from app.retrieval.providers import input_hash
        exclusive={input_hash(r['text']) for r in c.execute("SELECT payload->>'embedding_input' AS text FROM chunks "
                  "WHERE workspace_id=%s AND document_id=%s",(w,doc))}
        if exclusive:
            for r in c.execute("SELECT ch.payload->>'embedding_input' AS text FROM chunks ch JOIN documents d ON "
                 "(d.id,d.workspace_id)=(ch.document_id,ch.workspace_id) WHERE ch.workspace_id=%s AND d.state<>'removed'",(w,)):
                exclusive.discard(input_hash(r['text']))
            c.execute('DELETE FROM dense_vectors WHERE workspace_id=%s AND input_hash=ANY(%s)',(w,list(exclusive)))
        c.execute("""UPDATE graph_results g SET payload='{"source_unavailable":true}' WHERE g.workspace_id=%s AND
           (EXISTS(SELECT 1 FROM source_removal_targets t WHERE t.removal_id=%s AND t.store='graph'
             AND t.scope=g.payload->>'dataset_id' AND t.target=g.payload->>'evidence_registry_snapshot_id')
           OR EXISTS(SELECT 1 FROM jsonb_array_elements(g.payload->'nodes') n
             WHERE n->>'type'='Document' AND n->>'id'=%s))""",(w,rid,str(doc)))
        # An interrupted job created before separate head markers may have
        # classified a stable-ID dependency as quoted source content. Recheck
        # original assertion ownership before executing that durable inventory.
        c.execute("""UPDATE source_removal_registry t SET kind='hidden_registry_head'
           FROM registry_record_revisions r WHERE t.removal_id=%s AND t.kind='registry_record_revisions' AND t.id=r.id
           AND NOT EXISTS(SELECT 1 FROM source_removal_registry a WHERE a.removal_id=t.removal_id
              AND a.kind='registry_assertions' AND r.payload->'source_assertion_ids' ? a.id::text)""",(rid,))
        c.execute("""DELETE FROM source_removal_registry t USING registry_reviews v WHERE t.removal_id=%s
           AND t.kind='registry_reviews' AND t.id=v.id AND NOT EXISTS(SELECT 1 FROM source_removal_registry direct
              WHERE direct.removal_id=t.removal_id AND direct.kind='registry_record_revisions'
              AND direct.id::text IN (v.payload->>'from_revision_id',v.payload->>'result_revision_id'))""",(rid,))
        for table in ('registry_reviews','registry_record_revisions','registry_assertions'):
            c.execute('DELETE FROM '+table+' WHERE workspace_id=%s AND id IN '
                      '(SELECT id FROM source_removal_registry WHERE removal_id=%s AND kind=%s)',(w,rid,table))
        chunks = 'SELECT id FROM chunks WHERE workspace_id=%s AND document_id=%s'
        c.execute('DELETE FROM hybrid_lexical_rows WHERE workspace_id=%s AND chunk_id IN ('+chunks+')',(w,w,doc))
        # Keep accounting/identity rows, but discard private scientific payloads.
        contexts = """SELECT cx.id FROM contexts cx JOIN hybrid_searches sr ON sr.id=cx.search_id AND sr.workspace_id=cx.workspace_id
                      JOIN hybrid_snapshots h ON h.id=sr.snapshot_id AND h.workspace_id=sr.workspace_id
                      JOIN dense_members m ON m.snapshot_id=h.dense_snapshot_id AND m.workspace_id=h.workspace_id
                      WHERE cx.workspace_id=%s AND m.document_id=%s"""
        drafts = 'SELECT id FROM evidence_drafts WHERE context_id IN ('+contexts+')'
        for table in ('evidence_stage_history','evidence_draft_revisions'):
            c.execute('DELETE FROM '+table+' WHERE workspace_id=%s AND draft_id IN ('+drafts+')',(w,w,doc))
        c.execute("UPDATE evidence_drafts SET result='{}' WHERE workspace_id=%s AND id IN ("+drafts+")",(w,w,doc))
        c.execute('UPDATE contexts SET result=NULL WHERE workspace_id=%s AND id IN ('+contexts+')',(w,w,doc))
        c.execute("UPDATE documents SET latest_version_id=NULL,metadata_revision_id=NULL WHERE workspace_id=%s AND id=%s AND state='removed'",(w,doc))
        c.execute("UPDATE ingestion_jobs SET payload='{}',checkpoint='{}',version_id=NULL WHERE workspace_id=%s AND document_id=%s",(w,doc))
        c.execute('DELETE FROM document_metadata_revisions WHERE workspace_id=%s AND document_id=%s',(w,doc))
        if c.execute('SELECT 1 FROM document_versions WHERE workspace_id=%s AND document_id=%s',(w,doc)).fetchone():
            raise RuntimeError('Removal reconciliation failed')

    def _artifacts(self,c,row,scope,target):
        c.execute("SELECT pg_advisory_xact_lock(hashtext('m16-artifact-publication'))")
        root=self.artifacts.root_hash()
        if scope != root:
            raise IngestionError('ARTIFACT_UNAVAILABLE')
        # Unknown pre-migration owners conservatively share this root. Owners
        # proven to use another root cannot retain a copy in this directory.
        if c.execute("SELECT 1 FROM ("+ARTIFACT_REFS+") refs WHERE hash=%s AND (workspace_id,document_id)<>(%s,%s) AND "
                     "(artifact_root_hash=%s OR (artifact_root_hash IS NULL AND (NOT EXISTS(SELECT 1 FROM source_artifact_roots ar WHERE ar.workspace_id=refs.workspace_id) OR "
                     "EXISTS(SELECT 1 FROM source_artifact_roots ar WHERE ar.workspace_id=refs.workspace_id AND ar.root_hash IN ('unknown',%s))))) LIMIT 1",
                     (target,self.workspace,row['document_id'],root,root)).fetchone():
            return 'retained_shared'
        self.artifacts.unlink_verified(target)
        return 'verified'

    def _vectors(self,c,row,scope,targets):
        from app.retrieval.providers import PineconeIndex
        w = self.workspace
        self._writer_lock(c,f'{w}:dense:operations')
        saved = c.execute('SELECT namespace,index_name FROM dense_snapshots WHERE workspace_id=%s AND id=%s',(w,identity(scope))).fetchone()
        if not saved or saved['index_name']!=self.settings.pinecone_index_name or saved['namespace']!=f'w-{w}-g-{scope}':
            raise RuntimeError('Vector scope unavailable')
        provider = self.index or PineconeIndex(self.settings)
        provider.validate_index()
        existing=provider.fetch(saved['namespace'],targets)
        for key,record in existing.items():
            meta=record['metadata']
            if (key not in targets or record['id']!=key or meta.get('chunk_id')!=key
                    or meta.get('workspace_id')!=str(w) or meta.get('generation_id')!=scope
                    or meta.get('document_id')!=str(row['document_id'])):
                raise RuntimeError('Vector owner mismatch')
        provider.delete_ids(saved['namespace'],targets)
        if provider.fetch(saved['namespace'],targets):
            raise RuntimeError('Vector verification pending')

    def _graph(self,c,scope,target):
        from app.graph.provider import GraphProvider
        w = self.workspace
        self._writer_lock(c,f'{w}:graph:{target}')
        # Lock and lookup the full tuple before any remote mutation.
        if not c.execute('SELECT 1 FROM graph_events WHERE workspace_id=%s AND dataset_id=%s AND snapshot_id=%s',
                         (w,identity(scope),identity(target))).fetchone():
            raise RuntimeError('Graph scope unavailable')
        provider = self.graph or GraphProvider(self.settings)
        try:
            provider.remove(w,scope,target)
        finally:
            if self.graph is None: provider.close()

    @staticmethod
    def _writer_lock(c,key):
        if not c.execute('SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS held',(key,)).fetchone()['held']:
            raise BlockingIOError('Writer active')

    def process_next(self,job_id=None):
        # Each invocation owns at most one unit (up to 32 exact vector IDs).
        # Session ownership ends on crash. The same durable unit is safe to retry.
        w = self.workspace
        with self.store.connect() as c:
            key=f'{w}:source-removal-worker'
            if not c.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS held',(key,)).fetchone()['held']:
                return False
            row=c.execute("SELECT * FROM source_removals WHERE workspace_id=%s AND (%s::uuid IS NULL OR id=%s::uuid) AND status IN ('pending','running') ORDER BY created_at LIMIT 1",(w,job_id,job_id)).fetchone()
            if not row: return False
            rid=row['id']
            if row['status']=='pending':
                c.execute("UPDATE source_removals SET status='running',attempt=attempt+1 WHERE id=%s",(rid,))
                c.commit()
            t=c.execute("""SELECT store,scope,target FROM source_removal_targets WHERE removal_id=%s AND status='pending'
                ORDER BY CASE store WHEN 'database' THEN 1 WHEN 'artifacts' THEN 2 WHEN 'vectors' THEN 3 ELSE 4 END,scope,target LIMIT 1""",(rid,)).fetchone()
            if not t: raise RuntimeError('Removal targets missing')
            store,scope,target=t['store'],t['scope'],t['target']
            ids=[target]
            try:
                status='verified'
                if store=='database': self._database(c,row)
                elif store=='artifacts': status=self._artifacts(c,row,scope,target)
                elif store=='graph': self._graph(c,scope,target)
                elif store=='vectors':
                    ids=[r['target'] for r in c.execute("SELECT target FROM source_removal_targets WHERE removal_id=%s AND store='vectors' "
                        "AND scope=%s AND status='pending' ORDER BY target LIMIT 32",(rid,scope)).fetchall()]
                    self._vectors(c,row,scope,ids)
                else: raise RuntimeError('Invalid removal target')
            except BlockingIOError:
                c.rollback()
                return False
            except Exception:
                c.rollback()
                status='failed'
            c.execute('UPDATE source_removal_targets SET status=%s WHERE removal_id=%s AND store=%s AND scope=%s AND target=ANY(%s)',
                      (status,rid,store,scope,ids))
            states={s['status'] for s in c.execute('SELECT DISTINCT status FROM source_removal_targets WHERE removal_id=%s',(rid,)).fetchall()}
            job=('running' if 'pending' in states else 'failed' if 'failed' in states else
                 'retained_shared' if 'retained_shared' in states else 'complete')
            c.execute('UPDATE source_removals SET status=%s WHERE id=%s',(job,rid))
            return True
