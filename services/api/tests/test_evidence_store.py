from uuid import uuid4
import pytest
from test_context_service import context
from test_hybrid_service import hybrid, prepared, ask


def test_draft_store_initialization_and_restart_marks_interrupted(context, hybrid):
    from app.evidence.store import EvidenceStore
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    result = context.create(search['id'], 'Illustrative context', uuid4())
    store = EvidenceStore(hybrid.settings)
    store.initialize()
    identity = uuid4()
    with store.connect() as c:
        c.execute("INSERT INTO evidence_drafts(id,workspace_id,context_id,request_hash,status,result) VALUES(%s,%s,%s,%s,'running',%s)", (identity,hybrid.settings.workspace_id,result['id'],'a'*64,'{}'))
    store.interrupt_active()
    with store.connect() as c:
        row = c.execute('SELECT status FROM evidence_drafts WHERE id=%s', (identity,)).fetchone()
    assert row['status'] == 'failed'


def test_generation_reservation_is_in_shared_budget(context, hybrid, monkeypatch):
    from app.evidence.store import EvidenceStore
    from app.context import budget
    store = EvidenceStore(hybrid.settings)
    store.initialize()
    monkeypatch.setattr(budget, 'm00_cost', lambda _: 0.0)
    with store.connect() as c:
        c.execute("INSERT INTO evidence_reservations(id,workspace_id,draft_id,reserved_usd,state) VALUES(%s,%s,%s,0.19,'uncertain')", (uuid4(),hybrid.settings.workspace_id,uuid4()))
        assert budget.total(c,hybrid.settings.workspace_id) >= .19


def test_selected_mappings_resolve_only_context_chunks(context, hybrid):
    from app.evidence.store import EvidenceStore
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid, snapshot)
    result = context.create(search['id'], 'Illustrative context', uuid4())
    store = EvidenceStore(hybrid.settings)
    store.initialize()
    mappings = store.selected_mappings(result)
    assert mappings
    assert {m['chunk_id'] for m in mappings} <= set(result['context_chunk_ids'])
    assert all(m['span_text'][m['source_start']:m['source_end']] == m['chunk_text'][m['chunk_start']:m['chunk_end']] for m in mappings)
