"""Atomic immutable chunk snapshots with workspace-scoped reads."""
from pathlib import Path

from psycopg.types.json import Jsonb

from app.ingestion.contracts import IngestionError
from app.ingestion.store import IngestionStore
from app.persistence import PostgresStore

from .responses import ChunkListItem


class ChunkingStore(PostgresStore):
    def __init__(self, settings):
        super().__init__(settings)
        self.settings = settings

    def initialize(self):
        IngestionStore(self.settings).initialize()
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m04-schema-initialize'))")
            c.execute(Path(__file__).with_name("schema.sql").read_text())

    def lock(self, c, version_id):
        # Tokenization can outlast the ordinary short-query timeout. Concurrent
        # requests wait for the same publication, never observe a partial set.
        c.execute("SET LOCAL statement_timeout='60s'")
        c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"{self._workspace}:{version_id}:chunks",))

    def version(self, c, document_id, version_id):
        row = c.execute("""SELECT v.*, d.metadata AS current_metadata, d.state AS current_state
            FROM document_versions v JOIN documents d ON d.id=v.document_id AND d.workspace_id=v.workspace_id
            WHERE v.id=%s AND v.document_id=%s AND v.workspace_id=%s AND d.state<>'removed' """, (version_id,document_id,self._workspace)).fetchone()
        if row is None:
            raise IngestionError("NOT_FOUND")
        return row

    def source_rows(self, c, version_id):
        return c.execute("SELECT id,workspace_id,document_version_id,ordinal,payload FROM source_spans WHERE document_version_id=%s AND workspace_id=%s ORDER BY ordinal LIMIT 5001", (version_id,self._workspace)).fetchall()

    def existing(self, c, version_id, config_hash):
        row = c.execute("SELECT payload FROM chunk_sets WHERE workspace_id=%s AND document_version_id=%s AND config_hash=%s", (self._workspace,version_id,config_hash)).fetchone()
        return row["payload"] if row else None

    def publish(self, c, chunk_set, chunks):
        c.execute("INSERT INTO chunk_sets(id,workspace_id,document_id,document_version_id,config_hash,payload,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s)",
            (chunk_set.id,self._workspace,chunk_set.document_id,chunk_set.document_version_id,chunk_set.config_hash,Jsonb(chunk_set.model_dump(mode="json")),chunk_set.created_at))
        with c.cursor() as cursor:
            cursor.executemany("INSERT INTO chunks(id,workspace_id,document_id,document_version_id,chunk_set_id,ordinal,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                [(chunk.id,self._workspace,chunk.document_id,chunk.document_version_id,chunk.chunk_set_id,chunk.ordinal,Jsonb(chunk.model_dump(mode="json"))) for chunk in chunks])

    def list_sets(self, document_id, version_id):
        with self.connect() as c:
            self.version(c,document_id,version_id)
            rows = c.execute("SELECT payload FROM chunk_sets WHERE workspace_id=%s AND document_id=%s AND document_version_id=%s ORDER BY created_at DESC,id LIMIT 100", (self._workspace,document_id,version_id)).fetchall()
        return {"items":[row["payload"] for row in rows],"next_cursor":None}

    def list_chunks(self, set_id, cursor=0, limit=20):
        with self.connect() as c:
            exists = c.execute("SELECT s.id FROM chunk_sets s JOIN documents d ON (d.workspace_id,d.id)=(s.workspace_id,s.document_id) WHERE s.id=%s AND s.workspace_id=%s AND d.state<>'removed' ", (set_id,self._workspace)).fetchone()
            if not exists:
                raise IngestionError("NOT_FOUND")
            rows = c.execute("SELECT payload FROM chunks WHERE chunk_set_id=%s AND workspace_id=%s AND ordinal>=%s ORDER BY ordinal LIMIT %s", (set_id,self._workspace,cursor,limit+1)).fetchall()
        fields = set(ChunkListItem.model_fields)
        return {"items":[{key:value for key,value in row["payload"].items() if key in fields} for row in rows[:limit]], "next_cursor":str(cursor+limit) if len(rows)>limit else None}

    def chunk(self, c, chunk_id):
        row = c.execute("""SELECT ch.payload, cs.payload AS chunk_set FROM chunks ch
            JOIN chunk_sets cs ON cs.id=ch.chunk_set_id AND cs.workspace_id=ch.workspace_id
             AND cs.document_id=ch.document_id AND cs.document_version_id=ch.document_version_id
            WHERE ch.id=%s AND ch.workspace_id=%s""", (chunk_id,self._workspace)).fetchone()
        if row is None:
            raise IngestionError("NOT_FOUND")
        return row
