from uuid import uuid4
import pytest
from test_context_service import context
from test_hybrid_service import hybrid, prepared, ask
from app.retrieval.providers import RetrievalError

class Generator:
    configured = True
    def __init__(self): self.calls=[]
    def call(self, stage, prompt, schema):
        self.calls.append(stage)
        return {'items':[]}, {'input_tokens':20,'output_tokens':5}

@pytest.fixture
def evidence(context, hybrid):
    from app.evidence.service import EvidenceService
    service = EvidenceService(hybrid.settings,context=context,generator=Generator())
    service.store.initialize()
    return service


def test_empty_extraction_abstains_and_is_cached(evidence, context, hybrid):
    _, _, _, snapshot = prepared(hybrid)
    search = ask(hybrid,snapshot)
    source = context.create(search['id'],'Illustrative context',uuid4())
    queued = evidence.create(source['id'],'Illustrative context',uuid4())
    assert queued['status']=='queued'
    original_save=evidence._save
    def check_inflight(value):
        if value['status'] in ('queued','running'): assert value['answer_status']=='draft'
        original_save(value)
    evidence._save=check_inflight
    evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['status']=='completed' and result['answer_status']=='insufficient' and not result['claims']
    assert evidence.create(source['id'],'Illustrative context',uuid4())['cached']
    assert evidence.generator.calls==['extract']
    assert result['stages'][-1]['stage']=='finalize' and result['stages'][-1]['status']=='succeeded'


def test_wrong_question_is_rejected_before_generation(evidence, context, hybrid):
    _, _, _, snapshot = prepared(hybrid)
    search=ask(hybrid,snapshot)
    source=context.create(search['id'],'Illustrative context',uuid4())
    with pytest.raises(RetrievalError, match='INVALID_REQUEST'):
        evidence.create(source['id'],'wrong question',uuid4())
    assert not evidence.generator.calls


def test_valid_evidence_requires_independent_support_check(evidence, context, hybrid):
    import json
    class Supported:
        configured=True
        def __init__(self): self.calls=[]
        def call(self, stage, prompt, schema):
            self.calls.append(stage)
            data=json.loads(prompt)
            if stage=='extract':
                m=data['mappings'][0]
                return {'items':[{'claim_text':m['text'], 'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'], 'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'], 'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},{'input_tokens':20,'output_tokens':5}
            if stage=='draft':
                e=data['evidence'][0]
                return {'claims':[{'claim_text':e['claim_text'],'evidence_ids':[e['id']],'limitations':[]}], 'limitations':['model limitation']*20,'unanswered_questions':[],'conflicts':[]},{'input_tokens':20,'output_tokens':5}
            if stage=='support':
                return {'verdicts':[{'claim_id':x['claim_id'],'citation_id':x['citation_id'],'support':'supported','rationale':'The exact cited passage supports this claim.'} for x in data['claims']]},{'input_tokens':20,'output_tokens':5}
            raise AssertionError(stage)
    evidence.generator=Supported()
    _, _, _, snapshot=prepared(hybrid)
    search=ask(hybrid,snapshot)
    source=context.create(search['id'],'Illustrative context',uuid4())
    result=evidence.create(source['id'],'Illustrative context',uuid4())
    evidence.process(result['id'],'Illustrative context')
    result=evidence.get(result['id'])
    assert result['status']=='completed' and result['answer_status']=='supported'
    assert len(result['limitations'])==20 and 'Generated answers must be supported' in result['limitations'][-1]
    assert any('omitted' in warning.lower() for warning in result['warnings'])
    assert result['claims'][0]['verification_status']=='supported'
    assert result['citations'][0]['support_check']=='supported'
    assert result['citations'][0]['checker_version']=='m08-v5'
    assert evidence.generator.calls==['extract','draft','support']
    from psycopg.types.json import Jsonb
    result['citations'][0]['quote'] = 'fabricated quote'
    with evidence.store.connect() as c:
        c.execute('UPDATE evidence_drafts SET result=%s WHERE id=%s', (Jsonb(result),result['id']))
    with pytest.raises(RetrievalError, match='FILTER_SCOPE_MISMATCH'):
        evidence.get(result['id'])


def test_concurrent_process_never_replays(evidence,context,hybrid):
    from threading import Barrier
    from concurrent.futures import ThreadPoolExecutor
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4())
    barrier=Barrier(2)
    def run(_):
        barrier.wait(timeout=5)
        evidence.process(queued['id'],'Illustrative context')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run,range(2)))
    assert evidence.generator.calls==['extract']


@pytest.mark.parametrize('already_revoked', [False, True])
def test_source_removed_before_processing_marks_failed_and_releases_unused_budget(evidence,context,hybrid,already_revoked):
    document, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4())
    with evidence.store.connect() as c:
        c.execute("UPDATE documents SET state='removed' WHERE id=%s",(document,))
    if already_revoked:
        assert hybrid.get_snapshot(snapshot['id'])['status']=='revoked'
    evidence.process(queued['id'],'Illustrative context')
    with evidence.store.connect() as c:
        row=c.execute('SELECT status,result,audit FROM evidence_drafts WHERE id=%s',(queued['id'],)).fetchone()
        reservation=c.execute('SELECT state,actual_usd FROM evidence_reservations WHERE draft_id=%s',(queued['id'],)).fetchone()
    assert row['status']=='failed'
    assert row['result']=={}
    assert row['audit']['status']=='failed' and row['audit']['finished_at'] is not None
    assert reservation['state']=='settled' and reservation['actual_usd']==0
    assert not evidence.generator.calls


def test_trace_outage_keeps_sanitized_durable_audit(evidence,context,hybrid):
    class Outage:
        def record_evidence(self,*args): raise RuntimeError('secret question')
    evidence.tracer=Outage()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4())
    evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['trace_delivery_status']=='failed' and result['status']=='completed'
    with evidence.store.connect() as c:
        audit=c.execute('SELECT audit FROM evidence_drafts WHERE id=%s',(queued['id'],)).fetchone()['audit']
    assert audit['status']=='completed' and audit['trace_delivery_status']=='failed'
    assert 'Illustrative context' not in str(audit) and 'secret question' not in str(audit)


def test_restart_interrupts_queued_draft_and_releases_known_unused_reservation(evidence,context,hybrid):
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4())
    evidence.store.interrupt_active()
    result=evidence.get(queued['id'])
    assert result['status']=='failed' and result['finished_at'] is not None
    assert 'interrupted' in result['warnings'][0].lower()
    with evidence.store.connect() as c:
        reservation=c.execute('SELECT state,actual_usd FROM evidence_reservations WHERE draft_id=%s',(queued['id'],)).fetchone()
    assert reservation['state']=='settled' and reservation['actual_usd']==0


def test_unsupported_claim_repairs_once_and_rechecks_changed_citations(evidence,context,hybrid):
    import json
    class Repair:
        configured=True
        def __init__(self): self.calls=[]
        def call(self,stage,prompt,schema):
            self.calls.append(stage);data=json.loads(prompt)
            usage={'input_tokens':20,'output_tokens':5}
            if stage=='extract':
                m=data['mappings'][0]
                return {'items':[{'claim_text':m['text'],'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'],'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},usage
            if stage in ('draft','repair'):
                e=data['evidence'][0]
                return {'claims':[{'claim_text':e['claim_text'],'evidence_ids':[e['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]},usage
            return {'verdicts':[{'claim_id':x['claim_id'],'citation_id':x['citation_id'],'support':'unsupported' if stage=='support' else 'unknown','rationale':'Not sufficiently supported.'} for x in data['claims']]},usage
    evidence.generator=Repair()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4())
    evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['status']=='completed' and result['revision']==2 and result['answer_status']=='insufficient'
    assert result['claims'][0]['verification_status']=='unresolved' and result['citations'][0]['support_check']=='unknown'
    assert evidence.generator.calls==['extract','draft','support','repair','recheck']
    with evidence.store.connect() as c:
        revisions=c.execute('SELECT revision FROM evidence_draft_revisions WHERE draft_id=%s ORDER BY revision',(queued['id'],)).fetchall()
    assert [r['revision'] for r in revisions]==[1,2]


def test_completed_revision_cannot_be_overwritten(evidence,context,hybrid):
    import psycopg
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4())
    evidence.process(queued['id'],'Illustrative context')
    with pytest.raises(psycopg.Error):
        with evidence.store.connect() as c:
            c.execute("UPDATE evidence_draft_revisions SET payload='{}' WHERE draft_id=%s",(queued['id'],))


def test_concurrent_daily_budget_admission_reserves_only_one(evidence,context,hybrid,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.context import budget
    _, _, _, snapshot=prepared(hybrid)
    first=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    second=context.create(ask(hybrid,snapshot,parameters={'rrf_k':20})['id'],'Illustrative context',uuid4())
    monkeypatch.setattr(budget,'m00_cost',lambda _:4.7)
    def admit(source):
        try: return evidence.create(source['id'],'Illustrative context',uuid4())['status']
        except RetrievalError as err: return err.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=list(pool.map(admit,[first,second]))
    assert sorted(outcomes)==['DRAFT_BUDGET_EXCEEDED','queued']


def test_uncertain_provider_failure_is_saved_and_never_replayed(evidence,context,hybrid):
    class Failure:
        configured=True
        def __init__(self): self.calls=0
        def call(self,*args): self.calls+=1; raise TimeoutError('private provider details')
    evidence.generator=Failure()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    key=uuid4(); queued=evidence.create(source['id'],'Illustrative context',key)
    evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['status']=='failed' and result['usage']['uncertain']
    assert 'private provider details' not in str(result)
    assert evidence.create(source['id'],'Illustrative context',key)['cached']
    evidence.process(queued['id'],'Illustrative context')
    assert evidence.generator.calls==1
    with evidence.store.connect() as c:
        reservation=c.execute('SELECT state,actual_usd,reserved_usd FROM evidence_reservations WHERE draft_id=%s',(queued['id'],)).fetchone()
    assert reservation['state']=='uncertain' and reservation['actual_usd'] is None and reservation['reserved_usd']>0


def test_idempotency_conflict_and_two_active_limit(evidence,context,hybrid):
    _, _, _, snapshot=prepared(hybrid)
    sources=[context.create(ask(hybrid,snapshot,parameters={'rrf_k':k})['id'],'Illustrative context',uuid4()) for k in (20,30,40)]
    key=uuid4(); first=evidence.create(sources[0]['id'],'Illustrative context',key)
    with pytest.raises(RetrievalError,match='IDEMPOTENCY_CONFLICT'):
        evidence.create(sources[1]['id'],'Illustrative context',key)
    evidence.create(sources[1]['id'],'Illustrative context',uuid4())
    with pytest.raises(RetrievalError,match='DRAFT_LIMIT_REACHED'):
        evidence.create(sources[2]['id'],'Illustrative context',uuid4())
    assert first['status']=='queued' and not evidence.generator.calls


@pytest.mark.parametrize('failure_stage,expected_history',[('support','draft_proposal'),('recheck','repair_proposal')])
def test_support_timeout_preserves_private_proposal_history(evidence,context,hybrid,failure_stage,expected_history):
    import json
    class Failure:
        configured=True
        def call(self,stage,prompt,schema):
            data=json.loads(prompt);usage={'input_tokens':10,'output_tokens':5}
            if stage=='extract':
                m=data['mappings'][0]
                return {'items':[{'claim_text':m['text'],'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'],'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},usage
            if stage in ('draft','repair'):
                return {'claims':[{'claim_text':data['evidence'][0]['claim_text'],'evidence_ids':[data['evidence'][0]['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]},usage
            if stage==failure_stage: raise TimeoutError('private')
            return {'verdicts':[{'claim_id':x['claim_id'],'citation_id':x['citation_id'],'support':'unsupported','rationale':'Unsupported.'} for x in data['claims']]},usage
    evidence.generator=Failure()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4())
    evidence.process(queued['id'],'Illustrative context')
    assert evidence.get(queued['id'])['status']=='failed'
    with evidence.store.connect() as c:
        history=c.execute('SELECT stage,payload FROM evidence_stage_history WHERE draft_id=%s',(queued['id'],)).fetchall()
    assert any(r['stage']==expected_history and r['payload']['claims'] and r['payload']['evidence'] for r in history)


def test_conflict_indices_do_not_shift_after_rejected_claims(evidence,context,hybrid):
    import json
    class Conflict:
        configured=True
        def call(self,stage,prompt,schema):
            data=json.loads(prompt);usage={'input_tokens':20,'output_tokens':5}
            if stage=='extract':
                m=data['mappings'][0]
                return {'items':[{'claim_text':m['text'],'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'],'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},usage
            if stage in ('draft','repair'):
                e=data['evidence'][0];good={'claim_text':e['claim_text'],'evidence_ids':[e['id']],'limitations':[]};bad={'claim_text':'bad','evidence_ids':[str(uuid4())],'limitations':[]}
                return {'claims':[bad,good,good],'limitations':[],'unanswered_questions':[],'conflicts':[{'claim_indexes':[0,1],'summary':'Proposed conflict'}]},usage
            return {'verdicts':[{'claim_id':x['claim_id'],'citation_id':x['citation_id'],'support':'supported','rationale':'Supported.'} for x in data['claims']]},usage
    evidence.generator=Conflict()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4());evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['status']=='completed' and len(result['claims'])==2 and not result['conflicts']
    assert any('conflict' in warning.lower() for warning in result['warnings'])


def test_per_run_budget_includes_existing_context_and_search_cost(evidence,context,hybrid):
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    with evidence.store.connect() as c:
        c.execute("INSERT INTO context_reservations(id,workspace_id,context_id,reserved_usd,state) VALUES(%s,%s,%s,0.06,'uncertain')",(uuid4(),hybrid.settings.workspace_id,source['id']))
    with pytest.raises(RetrievalError,match='DRAFT_BUDGET_EXCEEDED'):
        evidence.create(source['id'],'Illustrative context',uuid4())
    assert not evidence.generator.calls


def test_oversized_provider_conflict_ends_in_safe_failed_result(evidence,context,hybrid):
    import json
    class BadConflict:
        configured=True
        def call(self,stage,prompt,schema):
            data=json.loads(prompt);usage={'input_tokens':10,'output_tokens':5}
            if stage=='extract':
                m=data['mappings'][0]
                return {'items':[{'claim_text':m['text'],'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'],'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},usage
            return {'claims':[],'limitations':[],'unanswered_questions':[],'conflicts':[{'claim_indexes':[0]*9,'summary':'conflict'}]},usage
    evidence.generator=BadConflict()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4());evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['status']=='failed' and result['answer_status']=='insufficient'


def test_extraction_proposal_and_fixed_rejection_diagnostics_are_private_and_immutable(evidence,context,hybrid):
    import json
    import psycopg
    class Rejected:
        configured=True
        def call(self,stage,prompt,schema):
            assert stage=='extract'
            m=json.loads(prompt)['mappings'][0]
            return {'items':[{'claim_text':'PRIVATE_INVENTED_CLAIM','chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'],'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},{'input_tokens':10,'output_tokens':5}
    evidence.generator=Rejected()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4());evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['status']=='completed' and result['answer_status']=='insufficient'
    with evidence.store.connect() as c:
        history=c.execute('SELECT stage,payload FROM evidence_stage_history WHERE draft_id=%s ORDER BY created_at',(queued['id'],)).fetchall()
        audit=c.execute('SELECT audit FROM evidence_drafts WHERE id=%s',(queued['id'],)).fetchone()['audit']
    proposal=next(r['payload'] for r in history if r['stage']=='extraction_proposal')
    checks=next(r['payload'] for r in history if r['stage']=='extraction_checked')
    assert proposal['proposal']['items'][0]['claim_text']=='PRIVATE_INVENTED_CLAIM'
    assert proposal['context_id']==source['id'] and proposal['configuration_hash']==result['configuration_hash']
    assert checks['outcomes']==[{'index':0,'code':'claim_text_not_in_quote'}]
    assert 'PRIVATE_INVENTED_CLAIM' not in str(audit) and 'PRIVATE_INVENTED_CLAIM' not in str(result)
    with pytest.raises(psycopg.Error):
        with evidence.store.connect() as c:
            c.execute("UPDATE evidence_stage_history SET payload='{}' WHERE draft_id=%s",(queued['id'],))


def test_historical_draft_remains_readable_after_configuration_changes(evidence,context,hybrid):
    from psycopg.types.json import Jsonb
    from app.retrieval.service import digest
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4());evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id']);result['configuration_hash']='f'*64
    with evidence.store.connect() as c:
        pin=c.execute('SELECT snapshot_id FROM registry_draft_pins WHERE draft_id=%s',(queued['id'],)).fetchone()
        request_hash=digest({'context_id':source['id'],'query_hash':source['query_hash'],'configuration_hash':result['configuration_hash'],'registry_snapshot_id':str(pin['snapshot_id'])})
        c.execute('UPDATE evidence_drafts SET result=%s,request_hash=%s WHERE id=%s',(Jsonb(result),request_hash,queued['id']))
    assert evidence.get(queued['id'])['configuration_hash']=='f'*64


@pytest.mark.parametrize('claim_text',[
    'Another study reported that HSD17B13 did not significantly improve the respective AUCs.',
    'HSD17B13 rs72613567 did not show significant improvement of the respective AUCs.',
    'FROM_EVIDENCE',
])
def test_historical_supported_study_identity_claim_fails_closed_without_mutating_revision(evidence,context,hybrid,claim_text):
    import json
    class OldDraft:
        configured=True
        def call(self,stage,prompt,schema):
            data=json.loads(prompt);usage={'input_tokens':20,'output_tokens':5}
            if stage=='extract':
                m=data['mappings'][0]
                return {'items':[{'claim_text':m['text'],'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'],'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},usage
            if stage=='draft':
                return {'claims':[{'claim_text':data['evidence'][0]['claim_text'] if claim_text=='FROM_EVIDENCE' else claim_text,'evidence_ids':[data['evidence'][0]['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]},usage
            raise AssertionError(stage)
    evidence.generator=OldDraft()
    def historical_verdict(result,baseline,mappings,claims,citations,records,stage,deadline):
        for claim in claims:
            claim['verification_status']='supported';claim['checks']=['identity_passed','location_passed','numeric_not_applicable','support_supported']
        for citation in citations:
            citation['support_check']='supported';citation['rationale']='Historical supported verdict.'
    evidence._verify=historical_verdict
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4());evidence.process(queued['id'],'Illustrative context')
    with evidence.store.connect() as c:
        before=c.execute('SELECT result FROM evidence_drafts WHERE id=%s',(queued['id'],)).fetchone()['result']
        revision_before=c.execute('SELECT payload FROM evidence_draft_revisions WHERE draft_id=%s',(queued['id'],)).fetchone()['payload']
    with pytest.raises(RetrievalError,match='FILTER_SCOPE_MISMATCH'):
        evidence.get(queued['id'])
    with evidence.store.connect() as c:
        after=c.execute('SELECT result FROM evidence_drafts WHERE id=%s',(queued['id'],)).fetchone()['result']
        revision_after=c.execute('SELECT payload FROM evidence_draft_revisions WHERE draft_id=%s',(queued['id'],)).fetchone()['payload']
    assert before==after and revision_before==revision_after


@pytest.mark.parametrize('unanswered,conflicts,expected',[
    (['Does this apply to the requested variant?'],[],'partial'),
    ([],[{'claim_indexes':[0],'summary':'Proposed conflict.'}],'partial'),
    ([],[],'supported'),
])
def test_answer_status_discloses_unanswered_questions_and_conflicts(evidence,context,hybrid,unanswered,conflicts,expected):
    import json
    class Supported:
        configured=True
        def call(self,stage,prompt,schema):
            data=json.loads(prompt);usage={'input_tokens':20,'output_tokens':5}
            if stage=='extract':
                m=data['mappings'][0]
                return {'items':[{'claim_text':m['text'],'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'quote':m['text'],'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]},usage
            if stage=='draft':
                item=data['evidence'][0]
                return {'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}],'limitations':['General caveat.'],'unanswered_questions':unanswered,'conflicts':conflicts},usage
            if stage=='support':
                return {'verdicts':[{'claim_id':x['claim_id'],'citation_id':x['citation_id'],'support':'supported','rationale':'Supported.'} for x in data['claims']]},usage
            raise AssertionError(stage)
    evidence.generator=Supported()
    _, _, _, snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    queued=evidence.create(source['id'],'Illustrative context',uuid4());evidence.process(queued['id'],'Illustrative context')
    result=evidence.get(queued['id'])
    assert result['claims'][0]['verification_status']=='supported' and result['answer_status']==expected
