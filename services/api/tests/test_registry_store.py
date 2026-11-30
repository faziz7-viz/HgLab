from uuid import uuid4
import pytest
from psycopg import Error
from test_hybrid_service import hybrid


def test_snapshot_reuses_head_and_keeps_old_revisions_immutable(hybrid):
    from app.registry.store import RegistryStore
    store = RegistryStore(hybrid.settings)
    store.initialize()
    with store.connect() as c:
        dataset = store.research_dataset(c)
        store.lock(c, dataset['id'])
        first = store.snapshot(c, dataset['id'])
        assert store.snapshot(c, dataset['id'])['id'] == first['id']
        rec = store.append_record(c, dataset['id'], None, None, 'study',
            {'label': 'One', 'design': None, 'identity_basis': None, 'potential_duplicate_ids': []}, [], False)
        second = store.snapshot(c, dataset['id'])
        assert second['revision'] == first['revision'] + 1
        assert second['record_revision_ids'] == [rec['revision_id']]
        assert first['record_revision_ids'] == []
    with pytest.raises(Error):
        with store.connect() as c:
            c.execute("UPDATE registry_record_revisions SET payload='{}' WHERE id=%s", (rec['revision_id'],))


def test_revision_and_snapshot_cannot_be_deleted_directly(hybrid):
    from app.registry.store import RegistryStore
    store=RegistryStore(hybrid.settings)
    store.initialize()
    with store.connect() as c:
        dataset=store.research_dataset(c)
        rec=store.append_record(c,dataset['id'],None,None,'study',{'label':'One','design':None,'identity_basis':None,'potential_duplicate_ids':[]},[],False)
        snap=store.snapshot(c,dataset['id'])
    for table,identity in [('registry_record_revisions',rec['revision_id']),('registry_snapshots',snap['id'])]:
        with pytest.raises(Error):
            with store.connect() as c: c.execute(f'DELETE FROM {table} WHERE id=%s',(identity,))


def test_snapshot_and_edit_race_captures_a_complete_head(hybrid):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.registry.store import RegistryStore
    store=RegistryStore(hybrid.settings); store.initialize()
    with store.connect() as c: dataset=store.research_dataset(c)
    gate=Barrier(2)
    def snap():
        gate.wait()
        with store.connect() as c: return store.snapshot(c,dataset['id'])
    def edit():
        gate.wait()
        with store.connect() as c:
            return store.append_record(c,dataset['id'],None,None,'study',{'label':'Race','design':None,'identity_basis':None,'potential_duplicate_ids':[]},[],False)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(snap); second=pool.submit(edit)
        snapshot=first.result(); record=second.result()
    assert (snapshot['revision'],snapshot['record_revision_ids']) in [(0,[]),(1,[record['revision_id']])]
