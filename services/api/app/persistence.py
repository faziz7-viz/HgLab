"""Small, parameterized PostgreSQL store. No scientific records yet."""
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.config import Settings
from app.contracts import DiagnosticRecord, Delivery
from app.graph.deadline import DeadlineConnection, check_connect


class PostgresStore:
    def __init__(self, settings: Settings):
        self._url = settings.database_url.get_secret_value()
        self._workspace = settings.workspace_id

    def connect(self):
        check_connect()
        return DeadlineConnection.connect(self._url, connect_timeout=2, options="-c statement_timeout=2000", row_factory=dict_row)

    def initialize(self):
        with self.connect() as connection:
            connection.execute(Path(__file__).with_name("schema.sql").read_text())

    def ping(self):
        with self.connect() as connection:
            connection.execute("SELECT request_id FROM diagnostic_requests LIMIT 1")

    def save(self, record: DiagnosticRecord):
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO diagnostic_requests (request_id, workspace_id, trace_id, status, trace_delivery_status, created_at, code, message, retryable) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (record.request_id, self._workspace, record.trace_id, record.status, record.trace_delivery_status, record.created_at, record.code, record.message, record.retryable),
            )

    def get(self, request_id: UUID):
        with self.connect() as connection:
            row = connection.execute("SELECT request_id, trace_id, status, trace_delivery_status, created_at, code, message, retryable FROM diagnostic_requests WHERE request_id=%s AND workspace_id=%s", (request_id, self._workspace)).fetchone()
            return DiagnosticRecord(**row) if row else None

    def set_trace_delivery(self, request_id: UUID, status: Delivery):
        with self.connect() as connection:
            connection.execute("UPDATE diagnostic_requests SET trace_delivery_status=%s WHERE request_id=%s AND workspace_id=%s", (status, request_id, self._workspace))


if __name__ == "__main__":
    try:
        PostgresStore(Settings()).initialize()
    except Exception:
        raise SystemExit("Database initialization failed. Check local configuration and database status; details suppressed to protect credentials.") from None
    print("Diagnostic schema ready.")
