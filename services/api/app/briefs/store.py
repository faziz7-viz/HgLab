from pathlib import Path
from app.persistence import PostgresStore

class BriefStore(PostgresStore):
    def initialize(self):
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('m12-schema-initialize'))")
            connection.execute(Path(__file__).with_name('schema.sql').read_text())
