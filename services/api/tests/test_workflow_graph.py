from threading import Barrier
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver

from app.workflows.graph import build_graph


def test_dense_and_lexical_branches_run_concurrently_and_join_once():
    barrier = Barrier(2, timeout=5)
    seen = []
    def node(name):
        def run(state):
            seen.append(name)
            if name in ('retrieve_dense', 'retrieve_lexical'):
                barrier.wait()
                return {f'{name.removeprefix("retrieve_")}_result_ref': str(uuid4())}
            if name == 'fuse':
                assert state['dense_result_ref'] and state['lexical_result_ref']
            return {}
        return run
    graph = build_graph(node, InMemorySaver())
    state = {'schema_version':'m11-state-v1','run_id':str(uuid4()),'workspace_id':str(uuid4()),
             'profile_id':'papers-m11-v1','configuration_hash':'a'*64}
    graph.invoke(state, {'configurable': {'thread_id':state['run_id']}}, durability='sync')
    assert seen.count('fuse') == 1


def test_real_postgres_saver_persists_checkpoints_across_connections():
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row
    from app.config import Settings
    from app.workflows.checkpoints import postgres_saver

    url = Settings().database_url.get_secret_value()
    schema = 'm11_test_' + uuid4().hex
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as connection:
        connection.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    identity = str(uuid4())
    state = {'schema_version':'m11-state-v1','run_id':identity,'workspace_id':str(uuid4()),
             'profile_id':'papers-m11-v1','configuration_hash':'a'*64}
    config = {'configurable': {'thread_id': identity}}
    try:
        with postgres_saver(url, schema=schema) as saver:
            graph = build_graph(lambda name: lambda state: {}, saver)
            graph.invoke(state, config, durability='sync')
        with postgres_saver(url, schema=schema) as saver:
            checkpoints = list(saver.list(config))
            assert len(checkpoints) > 2
            assert checkpoints[0].checkpoint['channel_values']['run_id'] == identity
    finally:
        with psycopg.connect(url, autocommit=True) as connection:
            connection.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
