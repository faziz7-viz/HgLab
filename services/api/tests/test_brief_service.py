"""Real local PostgreSQL/canonical paper fixtures; provider doubles never call the network."""
from copy import deepcopy
import importlib
import json
from uuid import UUID,uuid4

import pytest
from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid,prepared,ask


def test_brief_service_exists_for_versioned_publication():
    assert importlib.util.find_spec('app.briefs.service') is not None


@pytest.fixture
def paper(evidence,context,hybrid,request):
    from langgraph.checkpoint.memory import InMemorySaver
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.workflows.execution import ExecutionService
    from app.workflows.nodes import WorkflowNodes
    from app.workflows.graph import build_graph
    from app.briefs.service import BriefService
    scenario=getattr(request,'param',None)
    m15_origin=scenario=='m15_origin'
    if m15_origin:scenario='origin_corpus'
    source_options = {'text':'Illustrative context. PNPLA3 variants were associated with increased hepatic fat accumulation in adults.'} if scenario == 'generated_answer' else {}
    primary_document,saved,_,snapshot=prepared(hybrid,**({'metadata_changes':{'pmid':'17'}} if m15_origin else {}),**({'text':'Illustrative context primary source. '+ ' '.join('primaryword'+chr(97+i) for i in range(20))} if scenario in ('extra_corpus','outside_registry','origin_corpus') else source_options))
    outside_document=None;aux_snapshot=None
    if scenario in ('extra_corpus','outside_registry','origin_corpus'):
        from test_retrieval_service import selected
        outside_document,extra=selected(hybrid.dense,text='Separate illustrative source for dependency closure. '+ ' '.join('secondaryword'+chr(97+i) for i in range(20)))
        parent=hybrid.dense.submit(([saved['id']] if scenario in ('extra_corpus','origin_corpus') else [])+[extra['id']],uuid4())['snapshot']
        hybrid.dense.process_next();child=hybrid.submit(parent['id'],uuid4())['snapshot'];hybrid.process_next()
        if scenario=='extra_corpus':snapshot=hybrid.get_snapshot(child['id'])
        else:aux_snapshot=hybrid.get_snapshot(child['id'])
        if scenario=='origin_corpus':
            _,third=selected(hybrid.dense,text='Illustrative current corpus companion source. Distinct synthetic third document.')
            parent=hybrid.dense.submit([saved['id'],third['id']],uuid4())['snapshot'];hybrid.dense.process_next()
            child=hybrid.submit(parent['id'],uuid4())['snapshot'];hybrid.process_next();snapshot=hybrid.get_snapshot(child['id'])
    search=ask(hybrid,snapshot);context.create(search['id'],'Illustrative context',uuid4())
    reviews=ExecutionService(hybrid.settings,hybrid=hybrid);reviews.initialize()
    class ProviderDouble:
        def __init__(self):self.calls=[]
        def prepare_request(self,stage,prompt,schema):return json.dumps({'stage':stage,'payload':json.loads(prompt)},sort_keys=True).encode()
        def submit(self,request,*,timeout_s):
            req=json.loads(request);stage=req['stage'];data=req['payload'];self.calls.append(stage)
            if stage=='extract':
                m=data['mappings'][0];text=m['text'];result={'items':[{'claim_text':text,'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':None,'source_end':None,'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}]}
                if scenario=='evidence_limit_unselected':result['items'].append({**result['items'][0],'limitations':['UNCHECKED_MODEL_CONTEXT: three independent studies.']})
            elif stage in ('draft','repair'):
                item=data['evidence'][0];result={'claims':[{'claim_text':item['claim_text'],'evidence_ids':[item['id']],'limitations':[]}],'limitations':[],'unanswered_questions':[],'conflicts':[]}
                if scenario=='generated_answer':result['claims'][0]['claim_text']='PNPLA3 variants were linked to more fat in the liver in adults.'
                if scenario=='claim_limit_unselected':result['claims'].append({**result['claims'][0],'limitations':['UNCHECKED_MODEL_CONTEXT: three independent studies.']})
                if scenario=='many_context':
                    result['limitations']=['Original limit '+str(i) for i in range(19)]
                    result['unanswered_questions']=['Original question '+str(i) for i in range(20)]
                if scenario=='draft_limit':result['limitations']=['UNCHECKED_MODEL_CONTEXT: three independent studies.']
                if scenario=='question_context':result['unanswered_questions']=['UNCHECKED_MODEL_CONTEXT: is treatment proven?']
                if scenario=='conflict_context':result['conflicts']=[{'claim_indexes':[0],'summary':'UNCHECKED_MODEL_CONTEXT: therapeutic evidence conflicts.'}]
            else:result={'verdicts':[{'claim_id':c['claim_id'],'citation_id':c['citation_id'],'support':'unknown' if scenario=='unknown_support' else 'supported','rationale':'UNVERIFIED_RATIONALE_MUST_NOT_ENTER_EXPORT'} for c in data['claims']]}
            return json.dumps(result).encode()
        def parse_response(self,raw):return json.loads(raw),{'input_tokens':10,'output_tokens':2}
    evidence.generator=ProviderDouble()
    registry=RegistryService(hybrid.settings,evidence=evidence)
    graph_service=GraphService(hybrid.settings,registry=registry)
    def run(filters=None,snapshot_override=None):
        rid=reviews.admit({'question':'Illustrative context','corpus_snapshot_id':(snapshot_override or snapshot)['id'],'filters':filters or {},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
        with reviews.owned(rid) as lease:
            nodes=WorkflowNodes(lease,hybrid=hybrid,context=context,evidence=evidence,graph_service=graph_service)
            graph=build_graph(nodes.node,InMemorySaver(),route=nodes.route)
            graph.invoke({'schema_version':'m11-state-v1','run_id':rid,'workspace_id':str(hybrid.settings.workspace_id),'profile_id':'papers-m11-v1','configuration_hash':reviews.get(rid)['configuration_hash']},{'configurable':{'thread_id':rid}},durability='sync')
        return rid
    if aux_snapshot:
        from app.registry.contracts import AssertionInput,RecordInput
        aux_search=ask(hybrid,aux_snapshot);context.create(aux_search['id'],'Illustrative context',uuid4())
        aux_id=run(snapshot_override=aux_snapshot);aux=reviews.evidence_view(aux_id,evidence,registry)['draft'];cite=aux['citations'][0]
        if scenario=='origin_corpus':
            mappings=evidence.store.selected_mappings(context.get(aux['context_id']))
            m=next(m for m in mappings if m['document_id']==str(primary_document))
            cite={**m,'quote':m['span_text'][m['source_start']:m['source_end']]}
        assertion=registry.create_assertion(AssertionInput(draft_id=aux['id'],chunk_id=cite['chunk_id'],source_span_id=cite['source_span_id'],quote=cite['quote'],statement=cite['quote']))
        registry.save_record(RecordInput(draft_id=aux['id'],record_id=None,expected_revision_id=None,type='study',data={'label':'Synthetic outside-corpus registry source','design':None,'identity_basis':None,'potential_duplicate_ids':[]},source_assertion_ids=[assertion['id']],identity_ambiguity=False))
    run_id=run()
    briefs=BriefService(hybrid.settings,reviews=reviews,evidence=evidence,registry=registry,graph=graph_service)
    briefs.initialize()
    draft=reviews.evidence_view(run_id,evidence,registry)['draft']
    value={'run_id':run_id,'claims':[{'claim_id':c['id'],'text':c['claim_text']} for c in draft['claims']],'notes':'','acknowledge_partial':False}
    yield {'service':briefs,'run_id':run_id,'body':value,'draft':draft,'evidence':evidence,'reviews':reviews,'registry':registry,'graph':graph_service,'run':run,'settings':hybrid.settings,'outside_document':outside_document}
    graph_service.provider.close()


def create(paper):return paper['service'].create(paper['body'],uuid4())['brief']
def verify(paper,brief):return paper['service'].verify(brief['id'],{'expected_revision_id':brief['revision_id']},uuid4())['brief']
def export(paper,brief,format='markdown',mode='verified'):
    return paper['service'].export(brief['id'],{'expected_revision_id':brief['revision_id'],'format':format,'mode':mode},uuid4())['export']


@pytest.mark.parametrize('paper',['generated_answer'],indirect=True)
def test_generated_answer_survives_saved_readback_brief_verification_and_export(paper):
    answer='PNPLA3 variants were linked to more fat in the liver in adults.'
    draft=paper['evidence'].get(paper['draft']['id'])
    assert draft['answer_status']=='supported' and draft['claims'][0]['claim_text']==answer
    assert answer not in draft['citations'][0]['quote']
    brief=verify(paper,create(paper))
    assert brief['status']=='verified'
    manifest=json.loads(export(paper,brief,'json')['content'])
    assert any(answer in p for section in manifest['presentation']['sections'] if section['id']=='concise_answer' for p in section['paragraphs'])
    assert manifest['presentation']['citations'][0]['quote']==draft['citations'][0]['quote']
    assert manifest['provenance']['configuration']['evidence_checker_version']=='m08-v5'


def test_new_brief_is_draft_then_exact_verified_export_preserves_sources_and_hashes(paper):
    from hashlib import sha256
    b=create(paper);assert b['status']=='draft' and b['verification'] is None
    assert len(b['presentation']['sections'])==8
    assert b['presentation']['cited_document_count']==1 and b['presentation']['selected_evidence_count']==1
    b=verify(paper,b);assert b['status']=='verified' and b['verification']['status']=='passed'
    md=export(paper,b);js=export(paper,b,'json');manifest=json.loads(js['content'])
    assert sha256(md['content'].encode()).hexdigest()==md['content_sha256']==js['markdown_sha256']==manifest['markdown_sha256']
    assert sha256(js['content'].encode()).hexdigest()==js['content_sha256']==js['manifest_sha256']
    citation=manifest['presentation']['citations'][0];original=paper['draft']['citations'][0]
    assert all(citation[k]==original[k] for k in ('id','document_id','version_id','metadata_revision_id','source_span_id','source_start','source_end','quote'))
    assert 'UNVERIFIED_RATIONALE_MUST_NOT_ENTER_EXPORT' not in md['content']+js['content']
    assert manifest['presentation']['graph']['unique_participants'] is None
    assert all(x['scope']=='included_context_documents' for x in manifest['presentation']['count_summaries'])
    assert paper['evidence'].generator.calls==['extract','draft','support']


def test_edit_resets_status_keeps_history_and_rejects_changed_claim_verified_export(paper):
    from app.briefs.service import BriefError
    b=verify(paper,create(paper));old=deepcopy(b)
    content={'expected_revision_id':b['revision_id'],'claims':[{'claim_id':b['content']['claims'][0]['claim_id'],'text':'Three independent studies establish a therapeutic benefit.'}],'notes':''}
    edited=paper['service'].edit(b['id'],content,uuid4())['brief']
    assert edited['status']=='draft' and edited['revision']==2 and edited['verification'] is None
    assert paper['service'].get(b['id'],b['revision_id'])['content']==old['content']
    checked=verify(paper,edited);assert checked['status']=='draft' and any(x['code']=='CLAIM_TEXT_CHANGED' for x in checked['issues'])
    with pytest.raises(BriefError,match='VERIFICATION_REQUIRED'):export(paper,checked)
    draft=export(paper,checked,mode='draft');assert 'DRAFT — NOT VERIFIED' in draft['content'] and 'unresolved' in draft['content'].lower()
    reverted=paper['service'].edit(b['id'],{'expected_revision_id':edited['revision_id'],**old['content']},uuid4())['brief']
    assert verify(paper,reverted)['status']=='verified'


def test_notes_and_unselected_free_model_context_block_verification(paper):
    from app.briefs.service import BriefError
    paper['body']['notes']='This proves three independent replications.'
    b=verify(paper,create(paper));assert any(x['code']=='UNVERIFIED_NOTES' for x in b['issues'])
    with pytest.raises(BriefError,match='VERIFICATION_REQUIRED'):export(paper,b)


def test_idempotency_replays_identity_and_stale_edits_do_not_duplicate_revisions(paper):
    from app.briefs.service import BriefError
    s=paper['service'];key=uuid4();first=s.create(paper['body'],key);again=s.create(paper['body'],key)
    assert first['brief']['revision_id']==again['brief']['revision_id'] and again['reused']
    changed={**paper['body'],'notes':'changed'}
    with pytest.raises(BriefError,match='IDEMPOTENCY_CONFLICT'):s.create(changed,key)
    b=first['brief'];edit={'expected_revision_id':b['revision_id'],**b['content']};k=uuid4()
    new=s.edit(b['id'],edit,k);assert s.edit(b['id'],edit,k)['brief']['revision_id']==new['brief']['revision_id']
    with pytest.raises(BriefError,match='REVISION_CONFLICT'):s.edit(b['id'],edit,uuid4())
    assert len(s.get(b['id'])['history'])==2


def test_review_requires_current_successful_check_and_does_not_transfer_to_edit(paper):
    from app.briefs.service import BriefError
    b=create(paper)
    with pytest.raises(BriefError,match='REVIEW_NOT_ALLOWED'):
        paper['service'].review(b['id'],{'expected_revision_id':b['revision_id'],'verification_id':str(uuid4()),'attest_human':True,'reason':'Isolated fixture human-attestation test.'},uuid4())
    b=verify(paper,b)
    reviewed=paper['service'].review(b['id'],{'expected_revision_id':b['revision_id'],'verification_id':b['verification']['id'],'attest_human':True,'reason':'UNCHECKED_REVIEW_REASON'},uuid4())['brief']
    assert reviewed['status']=='reviewed'
    assert 'UNCHECKED_REVIEW_REASON' not in export(paper,reviewed,'json')['content']
    edited=paper['service'].edit(b['id'],{'expected_revision_id':b['revision_id'],**b['content']},uuid4())['brief']
    assert edited['status']=='draft' and edited['review'] is None


def test_source_removal_purges_all_revision_review_and_export_payloads(paper):
    s=paper['service'];b=verify(paper,create(paper));x=export(paper,b);doc=paper['draft']['citations'][0]['document_id']
    with s.store.connect() as c:c.execute("UPDATE documents SET state='removed' WHERE id=%s AND workspace_id=%s",(doc,paper['settings'].workspace_id))
    gone=s.get(b['id']);assert gone['availability']=='source_unavailable' and gone['content'] is None and gone['presentation'] is None and gone['status']=='draft'
    old=s.get_export(x['id']);assert old['availability']=='source_unavailable' and old['content'] is None
    with s.store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM brief_revision_content WHERE brief_id=%s',(b['id'],)).fetchone()['n']==0
        assert c.execute('SELECT count(*) AS n FROM brief_export_content WHERE brief_id=%s',(b['id'],)).fetchone()['n']==0


def test_empty_scope_can_only_create_acknowledged_no_answer_draft(paper):
    from app.briefs.service import BriefError
    rid=paper['run']({'year_min':2200});body={'run_id':rid,'claims':[],'notes':'','acknowledge_partial':False}
    with pytest.raises(BriefError,match='PARTIAL_ACK_REQUIRED'):paper['service'].create(body,uuid4())
    body['acknowledge_partial']=True;b=paper['service'].create(body,uuid4())['brief']
    assert b['content']['claims']==[] and b['status']=='draft' and b['presentation']['citations']==[]
    checked=verify(paper,b);assert any(x['code']=='NO_SUPPORTED_CLAIMS' for x in checked['issues'])
    with pytest.raises(BriefError,match='VERIFICATION_REQUIRED'):export(paper,checked)
    assert export(paper,checked,mode='draft')['availability']=='available'


def test_service_produced_wire_fixture_has_pinned_export_and_unavailable_shapes(paper):
    """Shared fixture is generated by canonical services; opt-in file output only."""
    import os
    from pathlib import Path
    from app.chunking.service import ChunkingService
    from app.briefs.service import BriefError
    s=paper['service'];create_key=uuid4();edit_key=uuid4();created=s.create(paper['body'],create_key);b=created['brief'];verified=s.verify(b['id'],{'expected_revision_id':b['revision_id']},uuid4());v=verified['brief']
    md=s.export(b['id'],{'expected_revision_id':b['revision_id'],'format':'markdown','mode':'verified'},uuid4())
    js=s.export(b['id'],{'expected_revision_id':b['revision_id'],'format':'json','mode':'verified'},uuid4())
    run=paper['reviews'].get(paper['run_id']);ev=paper['reviews'].evidence_view(paper['run_id'],paper['evidence'],paper['registry'])
    ctx=paper['evidence'].context.get(ev['draft']['context_id']);chunks=ChunkingService(paper['settings'])
    details={cid:chunks.detail(cid) for cid in ctx['context_chunk_ids']}
    with s.store.connect() as c:
        spans={str(row['id']):row['payload']['raw_text'] for row in c.execute('SELECT id,payload FROM source_spans WHERE workspace_id=%s',(paper['settings'].workspace_id,)).fetchall()}
        versions={str(row['id']):row['content_hash'] for row in c.execute('SELECT id,content_hash FROM document_versions WHERE workspace_id=%s',(paper['settings'].workspace_id,)).fetchall()}
        configs=sorted({row['payload']['config_hash'] for row in c.execute('SELECT payload FROM chunk_sets WHERE workspace_id=%s AND id=ANY(%s)',(paper['settings'].workspace_id,[UUID(m['chunk_set_id']) for m in run['scope']['parent']['members']])).fetchall()})
        registry_snapshot=c.execute('SELECT payload FROM registry_snapshots WHERE workspace_id=%s AND id=%s',(paper['settings'].workspace_id,run['registry_snapshot_id'])).fetchone()['payload']
        registry_records=[row['payload'] for row in c.execute('SELECT payload FROM registry_record_revisions WHERE workspace_id=%s AND id=ANY(%s)',(paper['settings'].workspace_id,[UUID(x) for x in registry_snapshot['record_revision_ids']])).fetchall()]
        assertion_ids=sorted({UUID(x) for record in registry_records for x in record['source_assertion_ids']})
        registry_assertions=[row['payload'] for row in c.execute('SELECT payload FROM registry_assertions WHERE workspace_id=%s AND id=ANY(%s)',(paper['settings'].workspace_id,assertion_ids)).fetchall()]
        origin_ids=sorted({UUID(assertion['_draft_id']) for assertion in registry_assertions})
        origin_rows=c.execute('SELECT ed.id AS draft_id,ed.context_id,cx.search_id,sr.snapshot_id AS hybrid_snapshot_id,hs.dense_snapshot_id,hs.frozen AS hybrid_frozen,ds.frozen AS dense_frozen FROM evidence_drafts ed JOIN contexts cx ON cx.id=ed.context_id AND cx.workspace_id=ed.workspace_id JOIN hybrid_searches sr ON sr.id=cx.search_id AND sr.workspace_id=cx.workspace_id JOIN hybrid_snapshots hs ON hs.id=sr.snapshot_id AND hs.workspace_id=sr.workspace_id JOIN dense_snapshots ds ON ds.id=hs.dense_snapshot_id AND ds.workspace_id=hs.workspace_id WHERE ed.workspace_id=%s AND ed.id=ANY(%s)',(paper['settings'].workspace_id,origin_ids)).fetchall()
        registry_origin_corpora={str(row['draft_id']):{key:(str(value) if isinstance(value,UUID) else value) for key,value in row.items()} for row in origin_rows}
        dependencies=sorted({member['document_id'] for member in run['scope']['parent']['members']}|{assertion['document_id'] for assertion in registry_assertions}|{member['document_id'] for origin in registry_origin_corpora.values() for member in origin['dense_frozen']['members']})
    pins={'run_id':paper['run_id'],'corpus_snapshot_id':str(run['corpus_snapshot_id']),'dense_snapshot_id':run['scope']['parent']['id'],
          'members':[{k:member[k] for k in ('document_id','version_id','metadata_revision_id','chunk_set_id')} for member in run['scope']['parent']['members']]}
    edit_body={'expected_revision_id':b['revision_id'],'claims':[{'claim_id':b['content']['claims'][0]['claim_id'],'text':'Three independent studies establish a therapeutic benefit.'}],'notes':'Synthetic acceptance-test edit; not a research conclusion.'}
    edited=s.edit(b['id'],edit_body,edit_key)
    failed=s.verify(b['id'],{'expected_revision_id':edited['brief']['revision_id']},uuid4())
    with pytest.raises(BriefError,match='VERIFICATION_REQUIRED'):
        s.export(b['id'],{'expected_revision_id':edited['brief']['revision_id'],'format':'markdown','mode':'verified'},uuid4())
    draft_md=s.export(b['id'],{'expected_revision_id':edited['brief']['revision_id'],'format':'markdown','mode':'draft'},uuid4())
    draft_json=s.export(b['id'],{'expected_revision_id':edited['brief']['revision_id'],'format':'json','mode':'draft'},uuid4())
    historical=s.get(b['id'],b['revision_id'])
    restored=s.edit(b['id'],{'expected_revision_id':edited['brief']['revision_id'],**b['content']},uuid4())
    restored_verified=s.verify(b['id'],{'expected_revision_id':restored['brief']['revision_id']},uuid4())
    restored_markdown=s.export(b['id'],{'expected_revision_id':restored['brief']['revision_id'],'format':'markdown','mode':'verified'},uuid4())
    restored_json=s.export(b['id'],{'expected_revision_id':restored['brief']['revision_id'],'format':'json','mode':'verified'},uuid4())
    fixture={'fixture_metadata':{'synthetic':True,'provider_double':True,'live_evidence':False,'human_review_performed':False},
             'requests':{'create':paper['body'],'edit':edit_body},'created':created,'verified':verified,'edited':edited,'failed_verification':failed,
             'verified_markdown':md,'verified_json':js,'draft_markdown':draft_md,'draft_json':draft_json,'historical':historical,
             'restored':restored,'restored_verified':restored_verified,'restored_markdown':restored_markdown,'restored_json':restored_json,
             'source_facts':{'run':paper['reviews'].view(paper['run_id']),'evidence':ev,'context':ctx,'details':details,'source_pins':pins,
                             'run_profile':run['profile'],'registry_hash':run['registry_hash'],'corpus_date':paper['reviews'].hybrid.store.snapshot(run['corpus_snapshot_id'])['frozen']['created_at'],
                             'hybrid_configuration_hash':paper['reviews'].hybrid.store.snapshot(run['corpus_snapshot_id'])['configuration_hash'],
                             'chunk_configuration_hashes':configs,'source_spans':spans,'document_version_hashes':versions,'source_dependencies':dependencies,
                             'registry_snapshot':registry_snapshot,'registry_records':registry_records,'registry_assertions':registry_assertions,'registry_origin_corpora':registry_origin_corpora,
                             'overlap':paper['reviews'].overlap_view(paper['run_id'],paper['evidence'],paper['registry'],paper['graph'])}}
    doc=paper['draft']['citations'][0]['document_id']
    with s.store.connect() as c:c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(paper['settings'].workspace_id,doc))
    fixture['unavailable']=s.get(b['id']);fixture['unavailable_export']=s.get_export(md['export']['id'])
    assert fixture['unavailable']['content'] is None and fixture['unavailable_export']['content'] is None
    fixture['resolution_requests']={
        'committed_create':{'key':str(create_key),'body':resolve_body(paper,'create',paper['body'])},
        'committed_edit':{'key':str(edit_key),'body':resolve_body(paper,'edit',edit_body,b['id'])},
        'retired_create':{'key':str(uuid4()),'body':resolve_body(paper,'create',paper['body'])},
        'retired_edit':{'key':str(uuid4()),'body':resolve_body(paper,'edit',edit_body,b['id'])}}
    fixture['resolutions']={label:s.resolve_operation(request['key'],request['body']) for label,request in fixture['resolution_requests'].items()}
    if os.getenv('M12_WIRE_EXPORT'):
        path=Path(os.environ['M12_WIRE_EXPORT']);path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(fixture,ensure_ascii=False,indent=2)+'\n')


def test_verify_and_review_key_replay_returns_its_own_durable_outcome(paper):
    s=paper['service'];b=create(paper);body={'expected_revision_id':b['revision_id']};one,two=uuid4(),uuid4()
    first=s.verify(b['id'],body,one)['brief'];second=s.verify(b['id'],body,two)['brief']
    assert first['verification']['id']!=second['verification']['id']
    assert s.verify(b['id'],body,one)['brief']['verification']['id']==first['verification']['id']
    reviewbody={**body,'verification_id':second['verification']['id'],'attest_human':True,'reason':'Isolated fixture reason A.'};ka,kb=uuid4(),uuid4()
    a=s.review(b['id'],reviewbody,ka)['brief'];bview=s.review(b['id'],{**reviewbody,'reason':'Isolated fixture reason B.'},kb)['brief']
    assert a['review']['id']!=bview['review']['id']
    replay=s.review(b['id'],reviewbody,ka)['brief']
    assert replay['review']['id']==a['review']['id'] and replay['review']['reason_hash']==a['review']['reason_hash']


def test_default_get_reads_revision_from_locked_current_head(paper,monkeypatch):
    from contextlib import contextmanager
    s=paper['service'];b=create(paper);original=s._protected;advanced=[]
    @contextmanager
    def interleave(c,brief_id,**kwargs):
        if not advanced:
            advanced.append(True)
            s.edit(b['id'],{'expected_revision_id':b['revision_id'],**b['content']},uuid4())
        with original(c,brief_id,**kwargs) as value:yield value
    monkeypatch.setattr(s,'_protected',interleave)
    latest=s.get(b['id'])
    assert latest['revision']==2 and latest['is_current'] and latest['revision_id']==latest['current_revision_id']


def test_corpus_date_names_the_same_hybrid_snapshot_as_scope(paper):
    b=create(paper)
    snapshot=paper['reviews'].hybrid.store.snapshot(b['provenance']['corpus_snapshot_id'])
    from datetime import datetime
    assert datetime.fromisoformat(b['presentation']['corpus_date'])==datetime.fromisoformat(snapshot['frozen']['created_at'])


@pytest.mark.parametrize('paper',['draft_limit','question_context','conflict_context','claim_limit_unselected','evidence_limit_unselected'],indirect=True)
def test_all_original_model_context_stays_unverified_even_when_claim_is_excluded(paper):
    from app.briefs.service import BriefError
    paper['body']['claims']=paper['body']['claims'][:1];paper['body']['acknowledge_partial']=True
    b=verify(paper,create(paper))
    assert any(issue['code']=='UNVERIFIED_RUN_CONTEXT' for issue in b['issues'])
    with pytest.raises(BriefError,match='VERIFICATION_REQUIRED'):export(paper,b)
    draft=export(paper,b,mode='draft')
    assert 'Unverified original run context' in draft['content'] and 'UNCHECKED' in draft['content']


@pytest.mark.parametrize('paper',['extra_corpus','outside_registry'],indirect=True)
def test_removing_non_cited_frozen_or_registry_dependency_purges_brief(paper):
    s=paper['service'];b=verify(paper,create(paper));x=export(paper,b)
    cited={c['document_id'] for c in b['presentation']['citations']}
    with s.store.connect() as c:
        dependencies={str(r['document_id']) for r in c.execute('SELECT document_id FROM brief_source_dependencies WHERE workspace_id=%s AND brief_id=%s',(paper['settings'].workspace_id,b['id'])).fetchall()}
        uncited=dependencies-cited
        assert uncited
        target=str(paper['outside_document']) if str(paper['outside_document']) in uncited else sorted(uncited)[0]
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(paper['settings'].workspace_id,target))
    assert s.get(b['id'])['availability']=='source_unavailable'
    assert s.get_export(x['id'])['content'] is None


def test_removal_purges_every_revision_and_human_reason_without_erasing_audit(paper):
    s=paper['service'];b=verify(paper,create(paper))
    reviewed=s.review(b['id'],{'expected_revision_id':b['revision_id'],'verification_id':b['verification']['id'],'attest_human':True,'reason':'Synthetic removal test reason.'},uuid4())['brief']
    x=export(paper,reviewed)
    newer=s.edit(b['id'],{'expected_revision_id':b['revision_id'],**b['content'],'notes':'Synthetic extra revision note.'},uuid4())['brief']
    y=export(paper,newer,mode='draft')
    doc=paper['draft']['citations'][0]['document_id']
    with s.store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM brief_review_content WHERE brief_id=%s',(b['id'],)).fetchone()['n']==1
        assert c.execute('SELECT count(*) AS n FROM brief_revision_content WHERE brief_id=%s',(b['id'],)).fetchone()['n']==2
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(paper['settings'].workspace_id,doc))
    for rid in (b['revision_id'],newer['revision_id']):
        view=s.get(b['id'],rid);assert view['status']=='draft' and view['content'] is None and view['available_claims'] is None
    for identity in (x['id'],y['id']):assert s.get_export(identity)['content'] is None
    with s.store.connect() as c:
        for table in ('brief_revision_content','brief_review_content','brief_export_content'):
            assert c.execute('SELECT count(*) AS n FROM '+table+' WHERE brief_id=%s',(b['id'],)).fetchone()['n']==0
        assert c.execute('SELECT count(*) AS n FROM brief_revisions WHERE brief_id=%s',(b['id'],)).fetchone()['n']==2
        assert c.execute('SELECT count(*) AS n FROM brief_reviews WHERE brief_id=%s',(b['id'],)).fetchone()['n']==1


@pytest.mark.parametrize('operation',['create','edit','verify','review','export'])
def test_failure_after_operation_writes_rolls_back_head_audit_and_payload(paper,monkeypatch,operation):
    s=paper['service'];b=None
    if operation!='create':b=verify(paper,create(paper))
    tables=('briefs','brief_revisions','brief_revision_content','brief_verifications','brief_reviews','brief_review_content','brief_exports','brief_export_content','brief_operation_keys')
    def counts():
        with s.store.connect() as c:return {table:c.execute('SELECT count(*) AS n FROM '+table+' WHERE workspace_id=%s',(paper['settings'].workspace_id,)).fetchone()['n'] for table in tables}
    before=counts()
    def failed_bind(*args,**kwargs):raise RuntimeError('Controlled post-write failure')
    monkeypatch.setattr(s,'_bind',failed_bind)
    with pytest.raises(RuntimeError,match='Controlled post-write'):
        if operation=='create':create(paper)
        elif operation=='edit':s.edit(b['id'],{'expected_revision_id':b['revision_id'],**b['content']},uuid4())
        elif operation=='verify':verify(paper,b)
        elif operation=='review':s.review(b['id'],{'expected_revision_id':b['revision_id'],'verification_id':b['verification']['id'],'attest_human':True,'reason':'Isolated rollback fixture.'},uuid4())
        else:export(paper,b)
    assert counts()==before
    if b:assert s.get(b['id'])['current_revision_id']==b['revision_id']


def test_document_lock_blocks_withdrawal_until_publication_then_purges(paper,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    s=paper['service'];entered=Event();release=Event();removing=Event();removed=Event();original=s._insert_revision
    def pause(*args,**kwargs):
        entered.set();assert release.wait(5)
        return original(*args,**kwargs)
    monkeypatch.setattr(s,'_insert_revision',pause)
    def remove():
        with s.store.connect() as c:
            removing.set()
            c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(paper['settings'].workspace_id,paper['draft']['citations'][0]['document_id']))
        removed.set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        publish=pool.submit(create,paper);assert entered.wait(5)
        withdrawal=pool.submit(remove);assert removing.wait(2)
        assert not removed.wait(.1)
        release.set();b=publish.result(timeout=15);withdrawal.result(timeout=15)
    assert s.get(b['id'])['content'] is None
    with s.store.connect() as c:assert c.execute('SELECT count(*) AS n FROM brief_revision_content WHERE brief_id=%s',(b['id'],)).fetchone()['n']==0


def test_concurrent_edits_publish_one_successor_only(paper):
    from concurrent.futures import ThreadPoolExecutor
    from app.briefs.service import BriefError
    s=paper['service'];b=create(paper);body={'expected_revision_id':b['revision_id'],**b['content']}
    def attempt():
        try:return s.edit(b['id'],body,uuid4())['brief']['revision']
        except BriefError as error:return str(error)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:attempt(),range(2)))
    assert sorted(results,key=str)==[2,'REVISION_CONFLICT']
    assert len(s.get(b['id'])['history'])==2


@pytest.mark.parametrize('paper',['many_context'],indirect=True)
def test_all_valid_original_context_is_preserved_in_bounded_draft_sections(paper):
    paper['body']['acknowledge_partial']=True
    b=verify(paper,create(paper))
    section=b['presentation']['sections'][3]
    assert len(section['paragraphs'])<=40 and all(len(p)<=12000 for p in section['paragraphs'])
    text='\n'.join(section['paragraphs'])
    for value in paper['draft']['limitations']+paper['draft']['unanswered_questions']:assert value in text
    assert any(i['code']=='UNVERIFIED_RUN_CONTEXT' for i in b['issues'])
    assert export(paper,b,mode='draft')['availability']=='available'


@pytest.mark.parametrize('paper',['origin_corpus'],indirect=True)
def test_assertion_origin_entire_corpus_is_locked_and_purged(paper):
    s=paper['service'];b=verify(paper,create(paper))
    reviewed=s.review(b['id'],{'expected_revision_id':b['revision_id'],'verification_id':b['verification']['id'],'attest_human':True,'reason':'Synthetic origin closure test.'},uuid4())['brief']
    x=export(paper,reviewed)
    target=paper['outside_document']
    with s.store.connect() as c:
        assertions=[r['payload'] for r in c.execute('SELECT payload FROM registry_assertions WHERE workspace_id=%s',(paper['settings'].workspace_id,)).fetchall()]
        assert str(target) not in {a['document_id'] for a in assertions}
        assert str(target) not in {m['document_id'] for m in paper['reviews'].get(paper['run_id'])['scope']['parent']['members']}
        dependencies={str(r['document_id']) for r in c.execute('SELECT document_id FROM brief_source_dependencies WHERE brief_id=%s',(b['id'],)).fetchall()}
        assert str(target) in dependencies
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(paper['settings'].workspace_id,target))
    with s.store.connect() as c:
        for table in ('brief_revision_content','brief_review_content','brief_export_content'):
            assert c.execute('SELECT count(*) AS n FROM '+table+' WHERE brief_id=%s',(b['id'],)).fetchone()['n']==0
    assert s.get(b['id'])['content'] is None and s.get_export(x['id'])['content'] is None


def test_foreign_workspace_cannot_read_or_mutate_brief_or_download(paper):
    from app.briefs.service import BriefService,BriefError
    s=paper['service'];b=verify(paper,create(paper));x=export(paper,b)
    foreign=BriefService(paper['settings'].model_copy(update={'workspace_id':uuid4()}),reviews=s.reviews,evidence=s.evidence,registry=s.registry,graph=s.graph)
    attempts=[lambda:foreign.get(b['id']),lambda:foreign.get_export(x['id']),lambda:foreign.create(paper['body'],uuid4()),
              lambda:foreign.edit(b['id'],{'expected_revision_id':b['revision_id'],**b['content']},uuid4()),
              lambda:foreign.verify(b['id'],{'expected_revision_id':b['revision_id']},uuid4()),
              lambda:foreign.export(b['id'],{'expected_revision_id':b['revision_id'],'format':'markdown','mode':'draft'},uuid4())]
    for attempt in attempts:
        with pytest.raises(BriefError,match='NOT_FOUND'):attempt()
    assert s.get(b['id'])['status']=='verified'


def test_unknown_claim_is_rejected_and_corrupted_source_draft_cannot_publish(paper):
    from app.briefs.service import BriefError
    from psycopg.types.json import Jsonb
    s=paper['service'];body={**paper['body'],'claims':[{'claim_id':str(uuid4()),'text':'Forged scientific claim.'}]}
    with pytest.raises(BriefError,match='INVALID_REQUEST'):s.create(body,uuid4())
    b=verify(paper,create(paper));x=export(paper,b)
    corrupted=deepcopy(paper['draft']);corrupted['claims'][0]['claim_text']='Corrupted three independent studies.'
    with s.store.connect() as c:c.execute('UPDATE evidence_drafts SET result=%s WHERE workspace_id=%s AND id=%s',(Jsonb(corrupted),paper['settings'].workspace_id,corrupted['id']))
    assert s.get(b['id'])['content'] is None and s.get_export(x['id'])['content'] is None
    with pytest.raises(BriefError,match='SOURCE_UNAVAILABLE'):verify(paper,b)


def test_corrupted_stored_export_is_never_returned_as_download(paper):
    from app.briefs.service import BriefError
    s=paper['service'];b=verify(paper,create(paper));x=export(paper,b)
    with s.store.connect() as c:c.execute('UPDATE brief_export_content SET content=%s WHERE workspace_id=%s AND export_id=%s',('Tampered prose.',paper['settings'].workspace_id,x['id']))
    with pytest.raises(BriefError,match='INTEGRITY_FAILED'):s.get_export(x['id'])


@pytest.mark.parametrize('paper',['unknown_support'],indirect=True)
def test_original_unknown_support_cannot_be_promoted_by_unchanged_wording(paper):
    from app.briefs.service import BriefError
    paper['body']['acknowledge_partial']=True
    b=verify(paper,create(paper))
    assert b['status']=='draft' and any(i['code']=='CLAIM_NOT_SUPPORTED' for i in b['issues'])
    with pytest.raises(BriefError,match='VERIFICATION_REQUIRED'):export(paper,b)
    assert 'DRAFT — NOT VERIFIED' in export(paper,b,mode='draft')['content']


def test_illustrative_registry_provenance_rejects_publication_and_old_downloads(paper):
    from app.briefs.service import BriefError
    s=paper['service'];b=verify(paper,create(paper));x=export(paper,b)
    with s.store.connect() as c:
        c.execute("UPDATE registry_datasets SET kind='illustrative' WHERE workspace_id=%s AND id=(SELECT dataset_id FROM registry_snapshots WHERE workspace_id=%s AND id=%s)",(paper['settings'].workspace_id,paper['settings'].workspace_id,b['provenance']['evidence_registry_snapshot_id']))
    with pytest.raises(BriefError,match='ILLUSTRATIVE_NOT_ALLOWED'):s.create(paper['body'],uuid4())
    with pytest.raises(BriefError,match='ILLUSTRATIVE_NOT_ALLOWED'):export(paper,b)
    assert s.get(b['id'])['content'] is None and s.get_export(x['id'])['content'] is None


def resolve_body(paper,action,body,brief_id=None):
    from app.briefs.service import browser_body_sha256
    return {'action':action,'run_id':paper['run_id'],'brief_id':brief_id,
            'expected_revision_id':body.get('expected_revision_id'),'body_sha256':browser_body_sha256(body)}


@pytest.mark.parametrize('action',['create','edit','verify','review','export'])
def test_resolution_recovers_exact_committed_operation_after_source_withdrawal(paper,action):
    s=paper['service'];key=uuid4();b=None
    if action!='create':b=verify(paper,create(paper))
    body=paper['body'] if action=='create' else {'expected_revision_id':b['revision_id']}
    if action=='edit':body={**body,**b['content']}
    if action=='review':body={**body,'verification_id':b['verification']['id'],'attest_human':True,'reason':'Isolated resolution review fixture.'}
    if action=='export':body={**body,'format':'markdown','mode':'verified'}
    outcome=getattr(s,action)(body,key) if action=='create' else getattr(s,action)(b['id'],body,key)
    v=outcome.get('brief');x=outcome.get('export');binding=resolve_body(paper,action,body,b['id'] if b else None)
    with s.store.connect() as c:c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(paper['settings'].workspace_id,paper['draft']['citations'][0]['document_id']))
    result=s.resolve_operation(key,binding)
    assert result['status']=='committed' and result['receipt']['brief_id']==(v or x)['id' if v else 'brief_id']
    assert result['receipt']['revision_id']==(v or x)['revision_id']
    assert result['receipt']['verification_id']==(v['verification']['id'] if action in ('verify','review') else None)
    assert result['receipt']['review_id']==(v['review']['id'] if action=='review' else None)
    assert result['receipt']['export_id']==(x['id'] if x else None)
    assert s.resolve_operation(key,binding)==result
    assert 'claims' not in json.dumps(result) and 'notes' not in json.dumps(result)


@pytest.mark.parametrize('action',['create','edit'])
def test_retired_key_fences_late_original_request_and_binding_conflicts(paper,action):
    from app.briefs.service import BriefError
    s=paper['service'];b=create(paper) if action=='edit' else None;key=uuid4()
    body={**b['content'],'expected_revision_id':b['revision_id']} if b else paper['body']
    binding=resolve_body(paper,action,body,b['id'] if b else None)
    result=s.resolve_operation(key,binding)
    assert result['status']=='retired' and result['receipt'] is None and s.resolve_operation(key,binding)==result
    with pytest.raises(BriefError,match='IDEMPOTENCY_CONFLICT'):s.resolve_operation(key,{**binding,'body_sha256':'f'*64})
    with pytest.raises(BriefError,match='OPERATION_RETIRED'):
        if b:s.edit(b['id'],body,key)
        else:s.create(body,key)
    with s.store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM brief_operation_keys WHERE workspace_id=%s AND key=%s',(paper['settings'].workspace_id,key)).fetchone()['n']==0
        assert c.execute('SELECT count(*) AS n FROM brief_revisions WHERE workspace_id=%s',(paper['settings'].workspace_id,)).fetchone()['n']==(1 if b else 0)


def test_resolution_waits_for_inflight_original_commit_and_returns_its_receipt(paper,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    s=paper['service'];key=uuid4();entered=Event();release=Event();resolving=Event();resolved=Event();original=s._bind
    def paused(*args,**kwargs):
        original(*args,**kwargs);entered.set();assert release.wait(1)
    monkeypatch.setattr(s,'_bind',paused)
    binding=resolve_body(paper,'create',paper['body'])
    def resolve():
        resolving.set();result=s.resolve_operation(key,binding);resolved.set();return result
    with ThreadPoolExecutor(max_workers=2) as pool:
        write=pool.submit(s.create,paper['body'],key);assert entered.wait(10)
        read=pool.submit(resolve);assert resolving.wait(1)
        assert not resolved.wait(.1);release.set()
        result=read.result(timeout=10);committed=write.result(timeout=10)
    assert result['status']=='committed' and result['receipt']['revision_id']==committed['brief']['revision_id']


def test_resolution_does_not_acknowledge_wrong_original_binding(paper):
    from app.briefs.service import BriefError
    s=paper['service'];key=uuid4();s.create(paper['body'],key);binding=resolve_body(paper,'create',paper['body'])
    for wrong in ({**binding,'body_sha256':'f'*64},{**binding,'run_id':str(uuid4())},{**binding,'action':'edit','brief_id':str(uuid4()),'expected_revision_id':str(uuid4())}):
        with pytest.raises(BriefError,match='IDEMPOTENCY_CONFLICT'):s.resolve_operation(key,wrong)


def test_resolution_rejects_foreign_scope_without_recording_tombstone(paper):
    from app.briefs.service import BriefError
    s=paper['service'];key=uuid4();body=resolve_body(paper,'create',paper['body'])
    with pytest.raises(BriefError,match='NOT_FOUND'):s.resolve_operation(key,{**body,'run_id':str(uuid4())})
    with s.store.connect() as c:assert c.execute('SELECT 1 FROM brief_retired_operation_keys WHERE workspace_id=%s AND key=%s',(paper['settings'].workspace_id,key)).fetchone() is None


def test_source_metadata_correction_withholds_verified_brief_and_preserves_its_original_pins(paper):
    from app.ingestion.contracts import CurrentMetadata, MetadataCorrection
    from app.ingestion.store import IngestionStore
    from app.retrieval.providers import RetrievalError
    from app.briefs.service import BriefError

    brief = verify(paper, create(paper))
    saved = export(paper, brief)
    citation = paper["draft"]["citations"][0]
    store = IngestionStore(paper["settings"])
    before = store.detail(citation["document_id"])
    current = CurrentMetadata.model_validate(before["document"]["metadata"]).model_dump(mode="json")
    replacement = {**current, "publication_status":"retraction_notice", "status_checked_at":"2026-01-02T09:00:00Z",
                   "status_check_note":"Illustrative correction regression"}
    store.correct_metadata(citation["document_id"], MetadataCorrection(expected_metadata_revision_id=citation["metadata_revision_id"],
                           reason="Checked fixture status", metadata=replacement), uuid4())
    service = paper["service"]
    assert service.get(brief["id"])["availability"] == "source_unavailable"
    assert service.get_export(saved["id"])["content"] is None
    with pytest.raises(BriefError, match="SOURCE_UNAVAILABLE"):
        verify(paper, brief)
    frozen = paper["reviews"].get(paper["run_id"])["scope"]["parent"]["members"][0]
    assert frozen["metadata_revision_id"] == citation["metadata_revision_id"]
    with pytest.raises(RetrievalError, match="DENSE_STAGE_INCOMPLETE"):
        paper["reviews"].hybrid.dense.submit([frozen["chunk_set_id"]], uuid4())
    assert store.detail(citation["document_id"])["versions"] == before["versions"]
