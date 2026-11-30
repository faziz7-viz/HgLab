"""PostgreSQL LangGraph saver with strict serialization and a live connection."""
from contextlib import contextmanager
import os

import psycopg
from psycopg import sql
from psycopg.rows import dict_row


@contextmanager
def postgres_saver(database_url, *, schema='public'):
    # The saver reads this setting when it creates its serializer. Never enable
    # the permissive pickle fallback for local research data.
    os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'
    from langgraph.checkpoint.postgres import PostgresSaver

    with psycopg.connect(database_url, autocommit=True, row_factory=dict_row,
                         connect_timeout=2, options='-c statement_timeout=5000 -c lock_timeout=2000') as connection:
        connection.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
        connection.execute("SELECT pg_advisory_lock(hashtext('evidence-lab:langgraph-migration'))")
        try:
            saver = PostgresSaver(connection)
            saver.setup()
        finally:
            connection.execute("SELECT pg_advisory_unlock(hashtext('evidence-lab:langgraph-migration'))")
        yield saver
