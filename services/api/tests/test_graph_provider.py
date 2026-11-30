import pytest
from app.graph.provider import GraphProvider

class Result(list):
    def single(self): return self[0] if self else None
class Transaction:
    def __init__(self, incoming): self.incoming=incoming
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def commit(self): pass
    def run(self,cypher,**parameters):
        if 'M10Projection' in cypher: return Result([{'revision':1,'version':'m10-v1','hash':'unused','nodes':0,'edges':0}])
        if 'RETURN count(e)' in cypher:
            incoming='MATCH (a)-[e]->(b:M10Node' in cypher
            return Result([{'n':int(incoming==self.incoming)}])
        return Result()
class Session:
    def __init__(self,incoming): self.incoming=incoming
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def begin_transaction(self,**kwargs): return Transaction(self.incoming)
class Driver:
    def __init__(self,incoming): self.incoming=incoming
    def session(self,**kwargs): return Session(self.incoming)

@pytest.mark.parametrize('incoming',[True,False])
def test_reconciliation_rejects_cross_snapshot_relationship_even_with_same_canonical_ids(incoming):
    provider=object.__new__(GraphProvider)
    provider.settings=type('Settings',(),{'neo4j_database':'neo4j'})()
    provider.driver=Driver(incoming)
    with pytest.raises(RuntimeError,match='scope mismatch'):
        provider.read('workspace','dataset','snapshot',1)
