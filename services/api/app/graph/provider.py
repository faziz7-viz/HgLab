"""Bounded local Neo4j access. All Cypher is fixed and parameterized."""
from neo4j import GraphDatabase
from .manifest import digest

RELATIONS = ('REPORTS', 'HAS_ANALYSIS', 'USES', 'FROM_RESOURCE', 'OVERLAP_ASSERTION', 'INCLUDES_ANALYSIS')

class GraphProvider:
    def __init__(self, settings):
        self.settings = settings
        self.driver = None
        if settings.neo4j_enabled:
            self.driver = GraphDatabase.driver(settings.neo4j_uri,
                auth=(settings.neo4j_username, settings.neo4j_password.get_secret_value()),
                telemetry_disabled=True, max_transaction_retry_time=0, connection_timeout=3,
                connection_acquisition_timeout=3, max_connection_pool_size=4)

    def close(self):
        if self.driver: self.driver.close()

    def _session(self):
        if not self.driver: raise RuntimeError('Graph disabled')
        return self.driver.session(database=self.settings.neo4j_database)

    @staticmethod
    def _scope(workspace, dataset, snapshot):
        return f'{workspace}:{dataset}:{snapshot}'

    def write(self, workspace, dataset, snapshot, revision, manifest):
        scope = self._scope(workspace, dataset, snapshot)
        with self._session() as session:
            with session.begin_transaction(timeout=5) as tx:
                tx.run('CREATE CONSTRAINT graph_node_key IF NOT EXISTS FOR (n:M10Node) REQUIRE (n.scope, n.id) IS UNIQUE').consume()
                tx.run('CREATE CONSTRAINT graph_projection_key IF NOT EXISTS FOR (p:M10Projection) REQUIRE p.scope IS UNIQUE').consume()
                tx.commit()
            with session.begin_transaction(timeout=5) as tx:
                tx.run('MATCH (n:M10Node {scope:$scope}) DETACH DELETE n', scope=scope).consume()
                for kind in ('Document','Study','Analysis','Cohort','CohortUse'):
                    rows=[n for n in manifest['nodes'] if n['type']==kind]
                    tx.run(f'UNWIND $nodes AS row CREATE (:M10Node:{kind} {{scope:$scope,id:row.id,kind:row.type,revision:row.record_revision_id}})',scope=scope,nodes=rows).consume()
                for typ in RELATIONS:
                    rows = [e for e in manifest['edges'] if e['type']==typ]
                    tx.run(f'''UNWIND $rows AS row MATCH (a:M10Node {{scope:$scope,id:row.source}}), (b:M10Node {{scope:$scope,id:row.target}})
                        CREATE (a)-[:{typ} {{scope:$scope,id:row.id,record_id:row.record_id,revision:row.record_revision_id,assertions:row.source_assertion_ids,relation:row.relation}}]->(b)''',scope=scope,rows=rows).consume()
                tx.run('MERGE (p:M10Projection {scope:$scope}) SET p.revision=$revision, p.version=$version, p.manifest_hash=$hash, p.node_count=$nodes, p.edge_count=$edges',scope=scope,revision=revision,version='m10-v1',hash=digest(manifest),nodes=len(manifest['nodes']),edges=len(manifest['edges'])).consume()
                tx.commit()

    def remove(self, workspace, dataset, snapshot):
        scope = self._scope(workspace,dataset,snapshot)
        with self._session() as session:
            with session.begin_transaction(timeout=5) as tx:
                # Delete only relationships whose endpoints and own scope match.
                # Ordinary node deletion fails atomically if a foreign edge remains.
                tx.run('MATCH (a:M10Node {scope:$scope})-[r {scope:$scope}]->(b:M10Node {scope:$scope}) DELETE r',
                       scope=scope).consume()
                tx.run('MATCH (n:M10Node {scope:$scope}) DELETE n',scope=scope).consume()
                tx.run('MATCH (n:M10Projection {scope:$scope}) DELETE n',scope=scope).consume()
                tx.commit()
            with session.begin_transaction(timeout=5) as tx:
                row=tx.run('OPTIONAL MATCH (n {scope:$scope}) WHERE n:M10Node OR n:M10Projection WITH count(n) AS nodes OPTIONAL MATCH ()-[r {scope:$scope}]->() RETURN nodes+count(r) AS remaining',
                           scope=scope).single()
                if row is None or row['remaining']!=0: raise RuntimeError('Graph removal incomplete')

    def read(self, workspace, dataset, snapshot, revision, *, timeout_s=5):
        scope = self._scope(workspace, dataset, snapshot)
        with self._session() as session:
            with session.begin_transaction(timeout=timeout_s) as tx:
                projection=tx.run('MATCH (p:M10Projection {scope:$scope}) RETURN p.revision AS revision,p.version AS version,p.manifest_hash AS hash,p.node_count AS nodes,p.edge_count AS edges',scope=scope).single()
                if not projection or projection['revision'] != revision or projection['version'] != 'm10-v1': raise RuntimeError('Projection missing')
                node_rows=list(tx.run('MATCH (n:M10Node {scope:$scope}) RETURN n.id AS id,n.kind AS kind,n.revision AS revision,labels(n) AS labels ORDER BY id LIMIT 401',scope=scope))
                if any(set(r['labels']) != {'M10Node',r['kind']} for r in node_rows): raise RuntimeError('Projection label mismatch')
                nodes=[{'id':r['id'],'type':r['kind'],'record_revision_id':r['revision']} for r in node_rows]
                edges=[{'id':r['id'],'type':r['kind'],'source':r['source'],'target':r['target'],'record_id':r['record_id'],'record_revision_id':r['revision'],'source_assertion_ids':r['assertions'],'relation':r['relation']} for r in tx.run('''MATCH (a:M10Node {scope:$scope})-[e]->(b:M10Node)
                    RETURN e.id AS id,type(e) AS kind,a.id AS source,b.id AS target,e.record_id AS record_id,e.revision AS revision,e.assertions AS assertions,e.relation AS relation,e.scope AS edge_scope,b.scope AS target_scope ORDER BY id LIMIT 401''',scope=scope)]
                foreign=tx.run('MATCH (a)-[e]->(b:M10Node {scope:$scope}) WHERE NOT a:M10Node OR a.scope IS NULL OR a.scope <> $scope OR e.scope IS NULL OR e.scope <> $scope RETURN count(e) AS n',scope=scope).single()['n']
                bad=tx.run('MATCH (a:M10Node {scope:$scope})-[e]->(b) WHERE NOT b:M10Node OR b.scope IS NULL OR b.scope <> $scope OR e.scope IS NULL OR e.scope <> $scope RETURN count(e) AS n',scope=scope).single()['n']
                if foreign or bad or len(nodes)>400 or len(edges)>400: raise RuntimeError('Projection limit exceeded or scope mismatch')
                actual={'nodes':nodes,'edges':edges}
                if projection['hash']!=digest(actual) or projection['nodes']!=len(nodes) or projection['edges']!=len(edges): raise RuntimeError('Projection digest mismatch')
                tx.commit()
                return actual

    def query(self, workspace, dataset, snapshot, template, roots, allowed, *, timeout_s=5):
        scope=self._scope(workspace,dataset,snapshot)
        queries={
            'shared_resource': '''MATCH p=(u:M10Node {scope:$scope})-[:FROM_RESOURCE]->(root:M10Node {scope:$scope,id:$root})
                WHERE all(n IN nodes(p) WHERE n.id IN $allowed) RETURN p
                UNION ALL
                MATCH p=(a:M10Node {scope:$scope})-[:USES]->(u:M10Node {scope:$scope})-[:FROM_RESOURCE]->(root:M10Node {scope:$scope,id:$root})
                WHERE all(n IN nodes(p) WHERE n.id IN $allowed) RETURN p LIMIT 201''',
            'overlap': '''MATCH p=(a:M10Node {scope:$scope,id:$root})-[:OVERLAP_ASSERTION*1..2]-(b:M10Node {scope:$scope,id:$second})
                WHERE all(n IN nodes(p) WHERE n.scope=$scope AND n.id IN $allowed) RETURN p LIMIT 201''',
            'meta_membership': '''MATCH p=(a:M10Node {scope:$scope,id:$root})-[:INCLUDES_ANALYSIS*1..2]->(b:M10Node)
                WHERE all(n IN nodes(p) WHERE n.scope=$scope AND n.id IN $allowed) RETURN p LIMIT 201'''
        }
        with self._session() as session:
            with session.begin_transaction(timeout=timeout_s) as tx:
                rows=list(tx.run(queries[template],scope=scope,root=roots[0],second=roots[-1],allowed=allowed))
                ids={relationship['id'] for row in rows for relationship in row['p'].relationships}
                tx.commit()
                return ids, len(rows)>200
