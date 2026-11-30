from pathlib import Path
from app.retrieval.hybrid_store import HybridStore

class ContextStore(HybridStore):
    def initialize(self):
        super().initialize()
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('m07-schema-initialize'))")
            connection.execute(Path(__file__).with_name('schema.sql').read_text())

    def save_audit(self, identity, audit):
        from psycopg.types.json import Jsonb
        with self.connect() as connection:
            connection.execute('UPDATE contexts SET audit=%s WHERE workspace_id=%s AND id=%s',
                               (Jsonb(audit), self._workspace, identity))
