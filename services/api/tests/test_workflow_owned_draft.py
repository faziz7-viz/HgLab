from uuid import uuid4
import pytest

from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid, prepared, ask
from app.workflows.execution import ExecutionService


def test_owned_draft_uses_admission_registry_and_legacy_worker_cannot_claim(evidence, context, hybrid):
    _, _, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    run_id = service.admit({'question':'Illustrative context', 'corpus_snapshot_id':snapshot['id'],
                            'filters':{}, 'include_open_targets':False, 'profile_id':'papers-m11-v1'}, uuid4())['run_id']
    run = service.get(run_id)
    with service.store.connect() as c:
        dataset = service.store.research_dataset(c)
        service.store.append_record(c,dataset['id'],None,None,'study',
            {'label':'Later edit','design':None,'identity_basis':None,'potential_duplicate_ids':[]},[],False)
    search = ask(hybrid,snapshot)
    source = context.create(search['id'],'Illustrative context',uuid4())
    with service.owned(run_id) as lease:
        draft = evidence.create_owned(source['id'], lease)
        assert evidence.create_owned(source['id'], lease)['id'] == draft['id']
        with evidence.store.connect() as c:
            pin = c.execute('SELECT * FROM registry_draft_pins WHERE workspace_id=%s AND draft_id=%s', (hybrid.settings.workspace_id,draft['id'])).fetchone()
        assert pin['snapshot_id'] == run['registry_snapshot_id']
        evidence.store.interrupt_active()
        evidence.process(draft['id'], 'Illustrative context')
        assert evidence.get(draft['id'])['status'] == 'queued'
        assert evidence.generator.calls == []


def test_workflow_can_finish_after_removal_purges_its_active_draft(evidence, context, hybrid):
    from app.ingestion.removal import RemovalService
    from app.ingestion.service import IngestionService

    document, chunk_set, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    run_id = service.admit({'question':'Illustrative context', 'corpus_snapshot_id':snapshot['id'],
                            'filters':{}, 'include_open_targets':False, 'profile_id':'papers-m11-v1'}, uuid4())['run_id']
    source = context.create(ask(hybrid, snapshot)['id'], 'Illustrative context', uuid4())
    index = hybrid.dense.index

    def delete_ids(namespace, identities):
        for identity in identities:
            index.records[namespace].pop(identity, None)

    index.delete_ids = delete_ids
    removal = RemovalService(IngestionService(hybrid.settings), index=index)
    with service.owned(run_id) as lease:
        draft = evidence.create_owned(source['id'], lease)
        handle = removal.remove(document, document, chunk_set['document_version_id'], uuid4())
        for _ in range(20):
            if not removal.process_next(handle['id']):
                break
        with service.store.connect() as c:
            row = c.execute('SELECT result FROM evidence_drafts WHERE id=%s', (draft['id'],)).fetchone()
        assert row['result'] == {}
        service.finish(lease, 'completed')

    run = service.get(run_id)
    assert run['status'] == 'failed' and run['error_code'] == 'SNAPSHOT_REVOKED'
    with service.store.connect() as c:
        row = c.execute('SELECT result,audit,status FROM evidence_drafts WHERE id=%s', (draft['id'],)).fetchone()
        budget = c.execute('SELECT remaining_usd FROM review_budget_envelopes WHERE run_id=%s', (run_id,)).fetchone()
    assert row['status'] == row['audit']['status'] == 'failed'
    assert row['result'] == {} and row['audit']['finished_at'] is not None
    assert budget['remaining_usd'] == 0


def test_owned_drafts_are_distinct_per_run_and_reference_a_real_run(evidence, context, hybrid):
    from psycopg import errors
    _, _, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    body = {'question':'Illustrative context', 'corpus_snapshot_id':snapshot['id'], 'filters':{},
            'include_open_targets':False, 'profile_id':'papers-m11-v1'}
    first, second = service.admit(body,uuid4())['run_id'],service.admit(body,uuid4())['run_id']
    source = context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    with service.owned(first) as lease:
        one = evidence.create_owned(source['id'],lease)
    with service.owned(second) as lease:
        two = evidence.create_owned(source['id'],lease)
    assert one['id'] != two['id']
    with pytest.raises(errors.ForeignKeyViolation):
        with evidence.store.connect() as c:
            c.execute('UPDATE evidence_drafts SET workflow_run_id=%s WHERE id=%s',(uuid4(),one['id']))


def test_extraction_reuses_saved_completion_without_repeat_provider(evidence, context, hybrid):
    import json
    from app.workflows.evidence_stages import EvidenceStages
    _, _, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    run_id = service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'], 'filters':{},
                            'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source = context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class GeneratorDouble:
        def __init__(self): self.calls=0
        def prepare_request(self,stage,prompt,schema): return json.dumps({'stage':stage,'prompt':prompt},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            self.calls += 1
            return b'{"items":[]}'
        def parse_response(self,raw): return json.loads(raw), {'input_tokens':10,'output_tokens':2}
    generator=GeneratorDouble()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease)
        stages=EvidenceStages(evidence,generator=generator)
        first=stages.extract(lease,draft['id'])
        second=stages.extract(lease,draft['id'])
        assert first == second and first['output']['records'] == []
        assert generator.calls == 1


def test_extraction_preserves_canonical_id_and_exact_source_checks(evidence, context, hybrid):
    import json
    from app.workflows.evidence_stages import EvidenceStages
    _, _, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid); service.initialize()
    run_id = service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'], 'filters':{},
                            'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source = context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class GeneratorDouble:
        def __init__(self): self.calls=0
        def prepare_request(self,stage,prompt,schema): return prompt.encode()
        def submit(self,request,*,timeout_s):
            self.calls+=1
            mapping=json.loads(request)['mappings'][0]
            text=mapping['text']
            item={'claim_text':text,'chunk_id':mapping['chunk_id'],'source_span_id':mapping['source_span_id'],
                  'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,
                  'population':None,'measures':[],'limitations':[]}
            return json.dumps({'items':[item]}).encode()
        def parse_response(self,raw): return json.loads(raw), {'input_tokens':10,'output_tokens':2}
    generator=GeneratorDouble()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease)
        stage=EvidenceStages(evidence,generator=generator)
        first=stage.extract(lease,draft['id']); second=stage.extract(lease,draft['id'])
        assert len(first['output']['records']) == 1
        assert first == second and generator.calls == 1
        assert first['output']['outcomes'] == [{'index':0,'code':'accepted'}]


def test_draft_stage_replays_ids_and_cancellation_blocks_support(evidence, context, hybrid):
    import json
    from app.workflows.evidence_stages import EvidenceStages
    _, _, _, snapshot = prepared(hybrid)
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class GeneratorDouble:
        def __init__(self): self.calls=[]
        def prepare_request(self,stage,prompt,schema): return json.dumps({'stage':stage,'payload':json.loads(prompt)},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            request=json.loads(request); stage=request['stage']; self.calls.append(stage); data=request['payload']
            if stage=='extract':
                m=data['mappings'][0]; text=m['text']
                return json.dumps({'items':[{'claim_text':text,'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'], 'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]}).encode()
            item=data['evidence'][0]
            return json.dumps({'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}], 'limitations':[],'unanswered_questions':[],'conflicts':[]}).encode()
        def parse_response(self,raw): return json.loads(raw), {'input_tokens':10,'output_tokens':2}
    generator=GeneratorDouble()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease); stages=EvidenceStages(evidence,generator=generator)
        extracted=stages.extract(lease,draft['id'])
        first=stages.draft(lease,draft['id'],extracted['output_ref']);second=stages.draft(lease,draft['id'],extracted['output_ref'])
        assert first==second and len(first['output']['claims'])==len(first['output']['citations'])==1
        assert generator.calls==['extract','draft']
        service.cancel(run_id)
        from app.workflows.service import ReviewError
        with pytest.raises(ReviewError,match='CANCEL_REQUESTED'):
            stages.support(lease,draft['id'],first['output_ref'])
        assert generator.calls==['extract','draft']


def test_support_stage_checks_original_context_and_replays_verdicts(evidence, context, hybrid):
    import json
    from app.workflows.evidence_stages import EvidenceStages
    _, _, _, snapshot = prepared(hybrid)
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class GeneratorDouble:
        def __init__(self): self.calls=[]
        def prepare_request(self,stage,prompt,schema): return json.dumps({'stage':stage,'payload':json.loads(prompt)},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            request=json.loads(request); stage=request['stage']; self.calls.append(stage); data=request['payload']
            if stage=='extract':
                m=data['mappings'][0]; text=m['text']
                result={'items':[{'claim_text':text,'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]}
            elif stage=='draft':
                item=data['evidence'][0]
                result={'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]}
            else:
                assert data['sources'][0]['source_excerpt']
                result={'verdicts':[{'claim_id':c['claim_id'],'citation_id':c['citation_id'],'support':'supported','rationale':'Supported.'} for c in data['claims']]}
            return json.dumps(result).encode()
        def parse_response(self,raw): return json.loads(raw), {'input_tokens':10,'output_tokens':2}
    generator=GeneratorDouble()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease); stages=EvidenceStages(evidence,generator=generator)
        extracted=stages.extract(lease,draft['id']); proposal=stages.draft(lease,draft['id'],extracted['output_ref'])
        first=stages.support(lease,draft['id'],proposal['output_ref']);second=stages.support(lease,draft['id'],proposal['output_ref'])
        assert first==second and first['output']['claims'][0]['verification_status']=='supported'
        assert generator.calls==['extract','draft','support']


def test_extraction_invalid_saved_response_is_not_reissued(evidence, context, hybrid):
    from app.workflows.evidence_stages import EvidenceStages
    from app.workflows.service import ReviewError
    _, _, _, snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class InvalidDouble:
        def __init__(self): self.calls=0
        def prepare_request(self,*args): return b'fixed request'
        def submit(self,request,*,timeout_s): self.calls+=1; return b'bad response'
        def parse_response(self,raw): raise ValueError('secret response text')
    generator=InvalidDouble()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease);stages=EvidenceStages(evidence,generator=generator)
        for _ in range(2):
            with pytest.raises(ReviewError,match='PROVIDER_RESPONSE_INVALID'):
                stages.extract(lease,draft['id'])
        assert generator.calls==1


def test_repair_and_recheck_run_once_with_same_evidence(evidence, context, hybrid):
    import json
    from app.workflows.evidence_stages import EvidenceStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class Double:
        def __init__(self): self.calls=[]
        def prepare_request(self,stage,prompt,schema): return json.dumps({'stage':stage,'payload':json.loads(prompt)},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            req=json.loads(request);stage=req['stage'];data=req['payload'];self.calls.append(stage)
            if stage=='extract':
                m=data['mappings'][0];text=m['text'];result={'items':[{'claim_text':text,'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]}
            elif stage in ('draft','repair'):
                item=data['evidence'][0];result={'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]}
            else:
                result={'verdicts':[{'claim_id':c['claim_id'],'citation_id':c['citation_id'],'support':'unsupported' if stage=='support' else 'supported','rationale':'Checked.'} for c in data['claims']]}
            return json.dumps(result).encode()
        def parse_response(self,raw): return json.loads(raw),{'input_tokens':10,'output_tokens':2}
    generator=Double()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease);stages=EvidenceStages(evidence,generator=generator)
        extraction=stages.extract(lease,draft['id']);proposal=stages.draft(lease,draft['id'],extraction['output_ref'])
        verification=stages.support(lease,draft['id'],proposal['output_ref'])
        repair=stages.repair(lease,draft['id'],verification['output_ref'])
        assert stages.repair(lease,draft['id'],verification['output_ref']) == repair
        checked=stages.recheck(lease,draft['id'],repair['output_ref'])
        assert stages.recheck(lease,draft['id'],repair['output_ref']) == checked
        assert checked['output']['claims'][0]['verification_status']=='supported'
        assert generator.calls==['extract','draft','support','repair','recheck']


def test_shared_slots_block_workflow_after_legacy_draft(evidence, context, hybrid):
    from app.workflows.service import ReviewError
    _,_,_,snapshot=prepared(hybrid); source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    evidence.create(source['id'],'Illustrative context',uuid4())
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    service.admit(body,uuid4())
    with pytest.raises(ReviewError,match='RUN_CONCURRENCY_LIMIT'):service.admit(body,uuid4())


def test_shared_slots_block_legacy_after_two_workflows(evidence, context, hybrid):
    from app.retrieval.providers import RetrievalError
    _,_,_,snapshot=prepared(hybrid);source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    service.admit(body,uuid4());service.admit(body,uuid4())
    with pytest.raises(RetrievalError,match='DRAFT_LIMIT_REACHED'):evidence.create(source['id'],'Illustrative context',uuid4())


def test_owned_draft_does_not_double_count_workflow_slot(evidence, context, hybrid):
    _,_,_,snapshot=prepared(hybrid);source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    run_id=service.admit(body,uuid4())['run_id']
    with service.owned(run_id) as lease:
        evidence.create_owned(source['id'],lease)
        legacy=evidence.create(source['id'],'Illustrative context',uuid4())
        assert legacy['status']=='queued'


def test_verified_publication_commits_draft_and_run_together(evidence, context, hybrid,monkeypatch):
    import json
    from app.workflows.evidence_stages import EvidenceStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class Double:
        def prepare_request(self,stage,prompt,schema):return json.dumps({'stage':stage,'payload':json.loads(prompt)},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            req=json.loads(request);stage=req['stage'];data=req['payload']
            if stage=='extract':
                m=data['mappings'][0];text=m['text'];result={'items':[{'claim_text':text,'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]}
            elif stage=='draft':
                item=data['evidence'][0];result={'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]}
            else:
                result={'verdicts':[{'claim_id':c['claim_id'],'citation_id':c['citation_id'],'support':'supported','rationale':'Checked.'} for c in data['claims']]}
            return json.dumps(result).encode()
        def parse_response(self,raw):return json.loads(raw),{'input_tokens':10,'output_tokens':2}
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease);stages=EvidenceStages(evidence,generator=Double())
        extraction=stages.extract(lease,draft['id']);proposal=stages.draft(lease,draft['id'],extraction['output_ref'])
        verified=stages.support(lease,draft['id'],proposal['output_ref'])
        assert evidence.get(draft['id'])['status']=='queued'
        overlap=service.complete_stage(lease,'check_overlap',1,'c'*64,{'coverage':'not_assessable','status':'not_assessed','results':[]})
        from app.registry.service import RegistryService
        from app.retrieval.providers import RetrievalError
        original=RegistryService.snapshot_detail
        monkeypatch.setattr(RegistryService,'snapshot_detail',lambda *args:(_ for _ in ()).throw(RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')))
        with pytest.raises(RetrievalError,match='REGISTRY_SOURCE_UNAVAILABLE'):
            stages.finalize(lease,draft['id'],verified['output_ref'],overlap['output_ref'],revision=1)
        assert evidence.get(draft['id'])['status']=='queued'
        monkeypatch.setattr(RegistryService,'snapshot_detail',original)
        validate=evidence._validate_completed
        monkeypatch.setattr(evidence,'_validate_completed',lambda *args,**kwargs:(_ for _ in ()).throw(RuntimeError('injected after revision write')))
        with pytest.raises(RuntimeError,match='injected after revision write'):
            stages.finalize(lease,draft['id'],verified['output_ref'],overlap['output_ref'],revision=1)
        with evidence.store.connect() as c:
            assert c.execute('SELECT count(*) AS n FROM evidence_draft_revisions WHERE workspace_id=%s AND draft_id=%s',(evidence.settings.workspace_id,draft['id'])).fetchone()['n']==0
        assert evidence.get(draft['id'])['status']=='queued' and service.get(run_id)['status']=='running'
        monkeypatch.setattr(evidence,'_validate_completed',validate)
        assessment=RegistryService._get_assessment
        monkeypatch.setattr(RegistryService,'_get_assessment',lambda *args,**kwargs:(_ for _ in ()).throw(RuntimeError('injected after draft write')))
        with pytest.raises(RuntimeError,match='injected after draft write'):
            stages.finalize(lease,draft['id'],verified['output_ref'],overlap['output_ref'],revision=1)
        with evidence.store.connect() as c:
            assert c.execute('SELECT count(*) AS n FROM evidence_draft_revisions WHERE workspace_id=%s AND draft_id=%s',(evidence.settings.workspace_id,draft['id'])).fetchone()['n']==0
        assert evidence.get(draft['id'])['status']=='queued' and service.get(run_id)['status']=='running'
        monkeypatch.setattr(RegistryService,'_get_assessment',assessment)
        stages.finalize(lease,draft['id'],verified['output_ref'],overlap['output_ref'],revision=1)
        result=evidence.get(draft['id']);run=service.get(run_id)
        assert result['status']=='completed' and result['answer_status']=='supported'
        assert run['status']=='completed' and result['citations'][0]['support_check']=='supported'


def test_zero_extraction_publishes_insufficient_without_followup_calls(evidence,context,hybrid):
    from app.workflows.evidence_stages import EvidenceStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class Double:
        def __init__(self):self.calls=0
        def prepare_request(self,*args):return b'extract'
        def submit(self,*args,**kwargs):self.calls+=1;return b'empty'
        def parse_response(self,raw):return {'items':[]},{'input_tokens':1,'output_tokens':1}
    generator=Double()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease);stages=EvidenceStages(evidence,generator=generator)
        extraction=stages.extract(lease,draft['id']);stages.finalize_empty(lease,draft['id'],extraction['output_ref'])
        result=evidence.get(draft['id']);run=service.get(run_id)
        assert result['status']=='completed' and result['answer_status']=='insufficient'
        assert run['status']=='insufficient' and generator.calls==1


def test_recovery_failure_marks_owned_draft_failed(evidence,context,hybrid):
    _,_,_,snapshot=prepared(hybrid);source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease)
        with pytest.raises(RuntimeError):service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _:(_ for _ in ()).throw(RuntimeError()))
    assert service.recover(run_id)
    assert service.get(run_id)['error_code']=='PROVIDER_OUTCOME_UNKNOWN'
    assert evidence.get(draft['id'])['status']=='failed'


def test_evidence_view_hides_unverified_draft(evidence,context,hybrid):
    from app.registry.service import RegistryService
    _,_,_,snapshot=prepared(hybrid);source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease)
        pending=service.evidence_view(run_id,evidence,RegistryService(hybrid.settings,evidence=evidence))
        assert pending['availability']=='pending' and pending['draft'] is None and pending['assessment'] is None


def test_received_extraction_replays_after_stage_database_failure(evidence,context,hybrid,monkeypatch):
    from app.workflows.evidence_stages import EvidenceStages
    _,_,_,snapshot=prepared(hybrid);source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    class Double:
        def __init__(self):self.calls=0
        def prepare_request(self,*args):return b'fixed'
        def submit(self,*args,**kwargs):self.calls+=1;return b'{}'
        def parse_response(self,raw):return {'items':[]},{'input_tokens':1,'output_tokens':1}
    double=Double()
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease);stages=EvidenceStages(evidence,generator=double)
        original=service.complete_stage
        def fail(*args,**kwargs):raise RuntimeError('fixture database failure')
        monkeypatch.setattr(service,'complete_stage',fail)
        with pytest.raises(RuntimeError):stages.extract(lease,draft['id'])
        monkeypatch.setattr(service,'complete_stage',original)
        result=stages.extract(lease,draft['id'])
        assert result['output']['records']==[] and double.calls==1


def test_repair_budget_limitation_is_in_published_draft(evidence,context,hybrid):
    import json
    from app.workflows.evidence_stages import EvidenceStages
    _,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    class Double:
        def prepare_request(self,stage,prompt,schema):return json.dumps({'stage':stage,'payload':json.loads(prompt)},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            req=json.loads(request);stage=req['stage'];data=req['payload']
            if stage=='extract':
                m=data['mappings'][0];text=m['text'];result={'items':[{'claim_text':text,'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]}
            elif stage=='draft':
                item=data['evidence'][0];result={'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]}
            else:result={'verdicts':[{'claim_id':c['claim_id'],'citation_id':c['citation_id'],'support':'unsupported','rationale':'Checked.'} for c in data['claims']]}
            return json.dumps(result).encode()
        def parse_response(self,raw):return json.loads(raw),{'input_tokens':10,'output_tokens':2}
    with service.owned(run_id) as lease:
        draft=evidence.create_owned(source['id'],lease);stages=EvidenceStages(evidence,generator=Double())
        extraction=stages.extract(lease,draft['id']);proposal=stages.draft(lease,draft['id'],extraction['output_ref']);verified=stages.support(lease,draft['id'],proposal['output_ref'])
        overlap=service.complete_stage(lease,'check_overlap',1,'c'*64,{'coverage':'not_assessable','status':'not_assessed','results':[]})
        result=stages.finalize(lease,draft['id'],verified['output_ref'],overlap['output_ref'],revision=1,repair_limited=True)
        assert any('repair' in item.lower() for item in result['limitations'])
