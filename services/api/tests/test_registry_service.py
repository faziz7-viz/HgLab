from uuid import uuid4
import pytest
from test_evidence_service import evidence
from test_context_service import context
from test_hybrid_service import hybrid, prepared, ask
from app.retrieval.providers import RetrievalError
from app.registry.contracts import AssertionInput, RecordInput, ReviewInput


def test_source_backed_record_review_conflict_and_withdrawal(evidence, context, hybrid):
    from app.registry.service import RegistryService
    document, _, _, snapshot = prepared(hybrid, text='Unique illustrative study identity. ' + ' '.join(f'word{i}' for i in range(500)))
    ctx = context.create(ask(hybrid, snapshot)['id'], 'Illustrative context', uuid4())
    draft = evidence.create(ctx['id'], 'Illustrative context', uuid4())
    service = RegistryService(hybrid.settings, evidence=evidence)
    service.store.initialize()
    m = evidence.store.selected_mappings(ctx)[0]
    quote = m['span_text'][m['source_start']:m['source_end']]
    assertion = service.create_assertion(AssertionInput(draft_id=draft['id'], chunk_id=m['chunk_id'], source_span_id=m['source_span_id'], quote=quote, statement='An illustrative study'))
    item = service.save_record(RecordInput(draft_id=draft['id'], record_id=None, expected_revision_id=None, type='study', data={'label':'Example','design':None,'identity_basis':None,'potential_duplicate_ids':[]}, source_assertion_ids=[assertion['id']], identity_ambiguity=False))
    reviewed = service.review(ReviewInput(draft_id=draft['id'],record_id=item['id'],expected_revision_id=item['revision_id'],decision='accept',method='agent_assessment',human_attestation=False,reason='Source inspected'))
    assert reviewed['status'] == 'agent_assessed'
    assert reviewed['latest_review']['reviewer_id'] == 'local-agent'
    with pytest.raises(RetrievalError, match='REGISTRY_CONFLICT'):
        service.review(ReviewInput(draft_id=draft['id'],record_id=item['id'],expected_revision_id=item['revision_id'],decision='accept',method='agent_assessment',human_attestation=False,reason='Source inspected'))
    with hybrid.store.connect() as c: c.execute("UPDATE documents SET state='removed' WHERE id=%s", (document,))
    with pytest.raises(RetrievalError): service.review(ReviewInput(draft_id=draft['id'],record_id=item['id'],expected_revision_id=reviewed['revision_id'],decision='accept',method='agent_assessment',human_attestation=False,reason='Source inspected'))


def test_reassessment_pins_scope_and_idempotency_before_new_head(evidence, context, hybrid):
    from app.registry.service import RegistryService
    _, _, _, snapshot = prepared(hybrid, text='Unique source. ' + ' '.join(f'item{i}' for i in range(500)))
    ctx = context.create(ask(hybrid, snapshot)['id'], 'Illustrative context', uuid4())
    draft = evidence.create(ctx['id'], 'Illustrative context', uuid4())
    service = RegistryService(hybrid.settings,evidence=evidence)
    service.store.initialize()
    key = uuid4()
    first = service.assess(draft['id'], key)
    assert first['basis'] == 'explicit_reassessment'
    assert first['document_ids'] == sorted({m['document_id'] for m in evidence.store.selected_mappings(ctx)})
    assert all(s['value'] is None for s in first['summaries'] if s['unit'] in ('unique_participants','independent_studies'))
    with service.store.connect() as c:
        dataset = service.store.research_dataset(c)
        service.store.append_record(c,dataset['id'],None,None,'study',{'label':'Later','design':None,'identity_basis':None,'potential_duplicate_ids':[]},[],False)
    assert service.assess(draft['id'],key)['id'] == first['id']
    assert service.assess(draft['id'],uuid4())['registry_revision'] > first['registry_revision']
    assert service.get_assessment(first['id']) == first


def test_new_draft_pins_snapshot_in_cache_and_missing_pin_fails_closed(evidence, context, hybrid):
    from app.registry.store import RegistryStore
    _, _, _, snapshot = prepared(hybrid, text='Unique source. ' + ' '.join(f'token{i}' for i in range(500)))
    ctx = context.create(ask(hybrid, snapshot)['id'], 'Illustrative context', uuid4())
    key = uuid4()
    first = evidence.create(ctx['id'], 'Illustrative context', key)
    store = RegistryStore(hybrid.settings)
    with store.connect() as c:
        pin = c.execute('SELECT * FROM registry_draft_pins WHERE draft_id=%s',(first['id'],)).fetchone()
        assert pin
        dataset = store.research_dataset(c)
        store.append_record(c,dataset['id'],None,None,'study',{'label':'Later','design':None,'identity_basis':None,'potential_duplicate_ids':[]},[],False)
    assert evidence.create(ctx['id'],'Illustrative context',key)['id'] == first['id']
    second = evidence.create(ctx['id'],'Illustrative context',uuid4())
    assert second['id'] != first['id']
    with store.connect() as c:
        c.execute('ALTER TABLE registry_draft_pins DISABLE TRIGGER immutable_registry_draft_pins_delete')
        c.execute('DELETE FROM registry_draft_pins WHERE draft_id=%s',(first['id'],))
        c.execute('ALTER TABLE registry_draft_pins ENABLE TRIGGER immutable_registry_draft_pins_delete')
    with pytest.raises(RetrievalError): evidence.get(first['id'])


@pytest.mark.parametrize('slug,expected', [
    ('duplicate-reports',[2,1,1,1]), ('multiple-analyses',[1,1,3,1]),
    ('meta-analysis',[3,3,3,1]), ('unknown-overlap',[2,2,2,2]),
    ('historical-revision',[2,2,2,1]),
])
def test_fixed_illustrative_scenarios_are_scoped_and_not_research(evidence, hybrid, slug, expected):
    from app.registry.service import RegistryService
    service = RegistryService(hybrid.settings,evidence=evidence)
    service.store.initialize()
    view = service.seed_fixture(slug)
    import os, json
    from pathlib import Path
    if os.getenv('M09_EXPORT_DIR') and slug in ('duplicate-reports','historical-revision'):
        output={'view':view,'snapshot_detail':service.snapshot_detail(view['selected_assessment']['evidence_registry_snapshot_id'])}
        if slug=='historical-revision':
            old=service.get_assessment(view['assessments'][0]['id'])
            output['historical_assessment']=old
            output['historical_snapshot_detail']=service.snapshot_detail(old['evidence_registry_snapshot_id'])
        Path(os.environ['M09_EXPORT_DIR'],f'm09-wire-{slug}.json').write_text(json.dumps(output,indent=2))
    assert view['dataset']['kind'] == 'illustrative'
    assert view['draft_id'] is None
    assert [s['value'] for s in view['selected_assessment']['summaries'][:4]] == expected
    assert [s['value'] for s in view['selected_assessment']['summaries'][4:]] == [None,None]
    assert service.fixture_view(slug)['selected_assessment']['id'] == view['selected_assessment']['id']
    if slug == 'historical-revision':
        old = service.get_assessment(view['assessments'][0]['id'])
        assert [s['value'] for s in old['summaries'][:4]] == [2,1,2,1]


def test_draft_view_distinguishes_original_and_reassessment(evidence, context, hybrid):
    from app.registry.service import RegistryService
    _, _, _, snapshot = prepared(hybrid, text='Unique source. ' + ' '.join(f'unit{i}' for i in range(500)))
    ctx = context.create(ask(hybrid, snapshot)['id'], 'Illustrative context', uuid4())
    draft = evidence.create(ctx['id'], 'Illustrative context', uuid4())
    service = RegistryService(hybrid.settings,evidence=evidence)
    view = service.draft_view(draft['id'])
    assert not view['legacy_unassessed']
    assert view['original_assessment']['basis'] == 'original_draft'
    new = service.assess(draft['id'],uuid4())
    selected = service.draft_view(draft['id'],new['id'])
    assert selected['selected_assessment']['id'] == new['id']
    assert selected['original_assessment']['id'] == view['original_assessment']['id']
    with pytest.raises(RetrievalError): service.draft_view(draft['id'],uuid4())


def test_assessment_rejects_status_without_corresponding_review_proof(evidence, context, hybrid):
    from app.registry.service import RegistryService
    _, _, _, snapshot = prepared(hybrid, text='Unique source. ' + ' '.join(f'term{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    draft=evidence.create(ctx['id'],'Illustrative context',uuid4())
    service=RegistryService(hybrid.settings,evidence=evidence)
    with service.store.connect() as c:
        ds=service.store.research_dataset(c)
        service.store.append_record(c,ds['id'],None,None,'study',{'label':'Forged','design':None,'identity_basis':None,'potential_duplicate_ids':[]},[],False,status='human_attested')
    with pytest.raises(RetrievalError, match='REGISTRY_SOURCE_UNAVAILABLE'):
        service.assess(draft['id'],uuid4())


def test_snapshot_wire_distinguishes_retrieval_and_registry(evidence, context, hybrid):
    from app.registry.service import RegistryService
    _, _, _, snapshot=prepared(hybrid,text='Unique text. '+' '.join(f'word{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    draft=evidence.create(ctx['id'],'Illustrative context',uuid4())
    service=RegistryService(hybrid.settings,evidence=evidence)
    view=service.draft_view(draft['id'])
    a=view['selected_assessment']
    assert view['snapshot_id']==ctx['snapshot_id']==a['snapshot_id']
    assert a['evidence_registry_snapshot_id'] != a['snapshot_id']
    assert all(s['snapshot_id']==ctx['snapshot_id'] and s['evidence_registry_snapshot_id']==a['evidence_registry_snapshot_id'] for s in a['summaries'])
    assert service.snapshot_detail(a['evidence_registry_snapshot_id'])['snapshot']['id']==a['evidence_registry_snapshot_id']
    fixture=service.seed_fixture('duplicate-reports')
    assert fixture['snapshot_id'] is None and fixture['original_assessment'] is None
    assert fixture['selected_assessment']['snapshot_id'] is None
    assert fixture['selected_assessment']['evidence_registry_snapshot_id']


def test_legacy_draft_is_unassessed_until_explicit_reassessment(evidence, context, hybrid):
    from psycopg.types.json import Jsonb
    from app.registry.service import RegistryService
    from app.retrieval.service import digest
    _, _, _, snapshot=prepared(hybrid,text='Legacy source. '+' '.join(f'legacy{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    identity=uuid4()
    result={'id':str(identity),'context_id':ctx['id'],'search_id':ctx['search_id'],'snapshot_id':ctx['snapshot_id'], 'query_hash':ctx['query_hash'], 'configuration_hash':'a'*64,'created_at':'2026-11-01T00:00:00Z','finished_at':None,'status':'queued','answer_status':'draft','model':'gpt-5.4-mini-2026-03-17','revision':1,'cached':False,'warnings':[],'limitations':[],'unanswered_questions':[],'conflicts':[],'evidence':[],'claims':[],'citations':[], 'usage':{'generation_calls':0,'input_tokens':0,'output_tokens':0,'estimated_generation_usd':0.,'reserved_generation_usd':0.,'uncertain':False,'cost_status':'partial'},'stages':[],'trace_id':str(uuid4()),'trace_delivery_status':'disabled'}
    with evidence.store.connect() as c:
        c.execute("INSERT INTO evidence_drafts(id,workspace_id,context_id,request_hash,status,result) VALUES(%s,%s,%s,%s,'queued',%s)",(identity,hybrid.settings.workspace_id,ctx['id'],digest({'context_id':ctx['id'],'query_hash':ctx['query_hash'],'configuration_hash':result['configuration_hash']}),Jsonb(result)))
    service=RegistryService(hybrid.settings,evidence=evidence)
    view=service.draft_view(identity)
    import os, json
    from pathlib import Path
    if os.getenv('M09_EXPORT_DIR'):
        Path(os.environ['M09_EXPORT_DIR'],'m09-wire-legacy.json').write_text(json.dumps({'view':view},indent=2))
    assert view['legacy_unassessed'] and view['original_assessment'] is None and view['snapshot_id']==ctx['snapshot_id']
    assessment=service.assess(identity,uuid4())
    assert assessment['basis']=='explicit_reassessment' and assessment['snapshot_id']==ctx['snapshot_id'] and assessment['evidence_registry_snapshot_id']


def test_concurrent_assessment_key_returns_one_pinned_result(evidence, context, hybrid):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid,text='Race source. '+' '.join(f'race{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    draft=evidence.create(ctx['id'],'Illustrative context',uuid4())
    service=RegistryService(hybrid.settings,evidence=evidence); key=uuid4(); gate=Barrier(2)
    def assess():
        gate.wait()
        return service.assess(draft['id'],key)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(assess) for _ in range(2)]
        values=[f.result() for f in futures]
    assert values[0] == values[1]


def test_draft_and_pin_roll_back_when_original_assessment_fails(evidence, context, hybrid, monkeypatch):
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid,text='Rollback source. '+' '.join(f'rollback{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    def fail(*args,**kwargs): raise RuntimeError('synthetic failure')
    monkeypatch.setattr(RegistryService,'_build_assessment',fail)
    with pytest.raises(RuntimeError): evidence.create(ctx['id'],'Illustrative context',uuid4())
    with evidence.store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM evidence_drafts WHERE workspace_id=%s',(hybrid.settings.workspace_id,)).fetchone()['n']==0
        assert c.execute('SELECT count(*) AS n FROM registry_draft_pins WHERE workspace_id=%s',(hybrid.settings.workspace_id,)).fetchone()['n']==0


def test_assertion_and_review_capacity_refuses_writes_without_breaking_view(evidence, context, hybrid):
    from psycopg.types.json import Jsonb
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid,text='Capacity source. '+' '.join(f'cap{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    draft=evidence.create(ctx['id'],'Illustrative context',uuid4())
    service=RegistryService(hybrid.settings,evidence=evidence)
    m=evidence.store.selected_mappings(ctx)[0]
    input=AssertionInput(draft_id=draft['id'],chunk_id=m['chunk_id'],source_span_id=m['source_span_id'],quote=m['span_text'][m['source_start']:m['source_end']],statement='Synthetic identity')
    assertion=service.create_assertion(input)
    record=service.save_record(RecordInput(draft_id=draft['id'],record_id=None,expected_revision_id=None,type='study',data={'label':'Capacity','design':None,'identity_basis':None,'potential_duplicate_ids':[]},source_assertion_ids=[assertion['id']],identity_ambiguity=False))
    reviewed=service.review(ReviewInput(draft_id=draft['id'],record_id=record['id'],expected_revision_id=record['revision_id'],decision='accept',method='agent_assessment',human_attestation=False,reason='Checked'))
    with service.store.connect() as c:
        ds=service.store.research_dataset(c)
        original=c.execute('SELECT payload FROM registry_assertions WHERE id=%s',(assertion['id'],)).fetchone()['payload']
        for _ in range(199):
            identity=str(uuid4()); clone={**original,'id':identity}
            c.execute('INSERT INTO registry_assertions(id,workspace_id,dataset_id,payload) VALUES(%s,%s,%s,%s)',(identity,hybrid.settings.workspace_id,ds['id'],Jsonb(clone)))
        for _ in range(199):
            identity=str(uuid4()); clone={**reviewed['latest_review'],'id':identity}
            c.execute('INSERT INTO registry_reviews(id,workspace_id,dataset_id,payload) VALUES(%s,%s,%s,%s)',(identity,hybrid.settings.workspace_id,ds['id'],Jsonb(clone)))
    with pytest.raises(RetrievalError,match='REGISTRY_LIMIT_REACHED'): service.create_assertion(input)
    with pytest.raises(RetrievalError,match='REGISTRY_LIMIT_REACHED'):
        service.review(ReviewInput(draft_id=draft['id'],record_id=record['id'],expected_revision_id=reviewed['revision_id'],decision='accept',method='agent_assessment',human_attestation=False,reason='Checked'))
    assert len(service.draft_view(draft['id'])['assertions'])==200
    assert len(service.draft_view(draft['id'])['reviews'])==200


def test_every_fixture_revision_has_complete_honest_review(evidence, hybrid):
    from app.registry.service import RegistryService
    service=RegistryService(hybrid.settings,evidence=evidence)
    view=service.seed_fixture('duplicate-reports')
    with service.store.connect() as c:
        rows=c.execute('SELECT payload FROM registry_record_revisions WHERE dataset_id=%s',(view['dataset']['id'],)).fetchall()
    for row in rows:
        record=row['payload']; review=record['latest_review']
        if record['status']=='proposed':
            assert review is None
            continue
        assert review['from_revision_id'] is not None
        assert review['record_id']==record['id']
        assert review['result_revision_id']==record['revision_id']
        assert review['reviewer_id']=='illustrative-fixture'


def test_foreign_dataset_and_workspace_assertions_cannot_be_reused(evidence, context, hybrid, tmp_path):
    from app.config import Settings
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid,text='Scoped source. '+' '.join(f'scope{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    draft=evidence.create(ctx['id'],'Illustrative context',uuid4())
    service=RegistryService(hybrid.settings,evidence=evidence)
    fixture=service.seed_fixture('duplicate-reports')
    foreign=fixture['assertions'][0]['id']
    payload=RecordInput(draft_id=draft['id'],record_id=None,expected_revision_id=None,type='study',data={'label':'Research','design':None,'identity_basis':None,'potential_duplicate_ids':[]},source_assertion_ids=[foreign],identity_ambiguity=False)
    with pytest.raises(RetrievalError,match='REGISTRY_SOURCE_UNAVAILABLE'): service.save_record(payload)
    other=RegistryService(Settings(workspace_id=uuid4(),artifact_dir=tmp_path,langsmith_enabled=False))
    other.store.initialize()
    try:
        with other.store.connect() as c:
            dataset=other.store.research_dataset(c)
            with pytest.raises(RetrievalError,match='REGISTRY_SOURCE_UNAVAILABLE'): other._assertions(c,dataset['id'],[foreign])
    finally:
        with other.store.connect() as c: c.execute('DELETE FROM ingestion_workspaces WHERE id=%s',(other.settings.workspace_id,))


def test_withdrawal_blocks_assessment_and_count_validation(evidence,context,hybrid):
    from app.registry.service import RegistryService
    from app.registry.contracts import ValidateCountInput
    document,_,_,snapshot=prepared(hybrid,text='Withdrawal source. '+' '.join(f'withdraw{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    draft=evidence.create(ctx['id'],'Illustrative context',uuid4())
    service=RegistryService(hybrid.settings,evidence=evidence)
    assessment=service.assess(draft['id'],uuid4())
    summary=assessment['summaries'][0]
    payload=ValidateCountInput(assessment_id=assessment['id'],text=summary['statement'],count_summary_ids=[summary['id']])
    assert service.validate_count(payload)['valid']
    with hybrid.store.connect() as c: c.execute("UPDATE documents SET state='removed' WHERE id=%s",(document,))
    with pytest.raises(RetrievalError,match='REGISTRY_SOURCE_UNAVAILABLE'): service.get_assessment(assessment['id'])
    with pytest.raises(RetrievalError,match='REGISTRY_SOURCE_UNAVAILABLE'): service.validate_count(payload)


def test_new_draft_rejects_corrupted_original_assessment(evidence,context,hybrid):
    _,_,_,snapshot=prepared(hybrid,text='Corrupt test source. '+' '.join(f'corrupt{i}' for i in range(500)))
    ctx=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    draft=evidence.create(ctx['id'],'Illustrative context',uuid4())
    with evidence.store.connect() as c:
        pin=c.execute('SELECT * FROM registry_draft_pins WHERE draft_id=%s',(draft['id'],)).fetchone()
        c.execute('ALTER TABLE registry_assessments DISABLE TRIGGER immutable_registry_assessments')
        c.execute("UPDATE registry_assessments SET payload=jsonb_set(payload,'{summaries}','[]'::jsonb) WHERE id=%s",(pin['assessment_id'],))
        c.execute('ALTER TABLE registry_assessments ENABLE TRIGGER immutable_registry_assessments')
    with pytest.raises(RetrievalError,match='FILTER_SCOPE_MISMATCH'): evidence.get(draft['id'])
