"""Offline M15 contracts, clipped receipts and evidence isolation."""
from copy import deepcopy
from uuid import uuid4
import pytest
from pydantic import ValidationError
from app.workflows.contracts import RunInput, validate_state
from test_open_targets_service import DISEASE, LABEL, SyntheticClient, responses, run, set_payload

SCOPE = dict(target_label='HSD17B13', phenotype_label=LABEL, selected_target_id=None, selected_phenotype_id=DISEASE)
PROFILE = 'papers-opentargets-m15-v1'

def body():
    return dict(question='What does the selected literature report?', corpus_snapshot_id=str(uuid4()), filters={},
                profile_id=PROFILE, include_open_targets=True, external_scope=SCOPE)

def test_profile_scope_and_state_are_bound():
    assert RunInput.model_validate(body()).external_scope.selected_phenotype_id == DISEASE
    for changed in ({'profile_id':'papers-m11-v1'}, {'include_open_targets':False}, {'include_open_targets':1},
                    {'external_scope':None}, {'external_scope':{**SCOPE,'selected_target_id':'ENSG-bad'}},
                    {'external_scope':{**SCOPE,'instructions':'untrusted'}}):
        with pytest.raises(ValidationError): RunInput.model_validate({**body(),**changed})
    state=dict(schema_version='m11-state-v1', profile_id=PROFILE, configuration_hash='1'*64,
               run_id=str(uuid4()),workspace_id=str(uuid4()),external_context_ref=str(uuid4()))
    assert validate_state(state)==state
    with pytest.raises(ValueError):validate_state({**state,'profile_id':'papers-m11-v1'})

def exchanges(count=1,identifiers=None):
    values=responses(count=count)
    if identifiers is not None:
        set_payload(values,6,lambda p:p['data']['target']['evidences']['rows'][0].update(literature=identifiers))
    client=SyntheticClient(values)
    run(client)
    return client.exchanges

def project(receipts,*,filters=None,members=(),scope=None,interruption=None):
    from app.external_context.service import freeze
    return freeze(str(uuid4()),str(uuid4()),str(uuid4()),scope or SCOPE,filters or {},receipts,
                  members=members,interruption=interruption)

@pytest.mark.parametrize('filters,eligible',[({},True),({'year_min':2000},False),
    ({'source_types':['primary_research']},False),({'human_status':'human','include_unknown':True},True),
    ({'ancestries':['any']},False),({'full_text_only':True,'include_unknown':True},False),
    ({'target_ids':['ensg00000170509'],'phenotype_ids':[DISEASE.lower()]},True),
    ({'phenotype_ids':['efo_123'],'include_unknown':True},False)])
def test_filters_apply_to_database_fields(filters,eligible):
    context=project(exchanges(),filters=filters)
    assert (len(context['records']),context['excluded_by_filters']) == ((1,0) if eligible else (0,1))
    assert context['complete'] and context['reported_total']==1

def test_exact_frozen_pmid_links_and_cited_field_hashes():
    from app.external_context.contracts import ExternalContext
    doc,rev,study=map(str,(uuid4(),uuid4(),uuid4()))
    members=[dict(pmid='17',document_id=doc,metadata_revision_id=rev,study_ids=[study]),
             *[dict(pmid='99',document_id=str(uuid4()),metadata_revision_id=str(uuid4()),study_ids=[]) for _ in range(2)]]
    c=project(exchanges(1,['17','99','123','doi:17']),members=members)
    r=c['records'][0]
    assert [p['status'] for p in r['publications']]==['matched','ambiguous','unmatched','unsupported']
    assert r['publications'][0]==dict(identifier='17',status='matched',document_id=doc,metadata_revision_id=rev,study_ids=[study])
    assert project(exchanges(1,[]))['records'][0]['publications'][0]['status']=='missing'
    assert c['raw_sha256'][r['provenance'][0]['exchange_index']-1]==r['provenance'][0]['raw_sha256']
    assert 'raw_response' not in str(c) and 'raw_base64' not in str(c)
    for corrupt in ({**c,'raw_response':'private'}, {**c,'payload_sha256':'0'*64},
                    {**c,'records':[{**r,'score':0.123456}]}):
        with pytest.raises(ValidationError):ExternalContext.model_validate(corrupt)

def test_interrupted_receipt_prefix_keeps_first_page_and_never_fabricates_next_page():
    all_receipts=exchanges(232)
    c=project(all_receipts[:7],interruption='TIMEOUT')
    assert (c['status'],c['complete'],len(c['records']),c['error_code'])==('partial',False,10,'TIMEOUT')
    c=project([],interruption='ATTEMPT_INTERRUPTED')
    assert (c['status'],c['records'],c['retrieved_at'])==('unavailable',[],None)
    damaged=deepcopy(all_receipts[:7]);damaged[-1]['raw_sha256']='f'*64
    c=project(damaged,interruption='TIMEOUT')
    assert c['status']=='unavailable' and c['error_code']=='REPLAY_INVALID'

def test_unselected_alias_needs_review():
    c=project(exchanges()[:6],scope={**SCOPE,'selected_phenotype_id':None})
    assert c['status']=='needs_review' and c['phenotype'] is None
    assert c['candidates']['diseases'] and not c['records']


def test_safe_projection_never_writes_provider_content_to_cloud_trace():
    from test_workflow_trace import pure_trace_fixture,pure_projection
    parts=pure_trace_fixture()
    view,row,attempts,stages,_=parts
    view.update(profile_id=PROFILE,external_context={'raw_response':'PRIVATE_PROVIDER_SENTINEL'})
    attempts.append({**attempts[0],'stage':'query_open_targets'})
    stages.append({'stage':'query_open_targets','revision':1,'payload':{'raw_response':'PRIVATE_PROVIDER_SENTINEL'}})
    projected=pure_projection(parts)
    assert 'PRIVATE_PROVIDER_SENTINEL' not in str(projected)
    assert next(n for n in projected if n['name']=='query_open_targets')['extra']['metadata']['milestone']=='M15'


def test_source_literal_digest_remains_bound_even_if_outer_digest_recomputed():
    from app.integrations.open_targets.contracts import digest
    from app.external_context.contracts import ExternalContext
    c=project(exchanges())
    c['records'][0]['score']=0.123456
    c['payload_sha256']=digest({k:v for k,v in c.items() if k!='payload_sha256'})
    with pytest.raises(ValidationError):ExternalContext.model_validate(c)


@pytest.mark.parametrize('change,wanted',[('SCHEMA_CHANGED','schema_changed'),('AUTH_REQUIRED','auth_required'),
                                         ('HTTP_ERROR','unavailable')])
def test_diagnostic_failures_are_closed_context(change,wanted):
    values=responses(count=1)
    if change=='SCHEMA_CHANGED':
        values[2]['tools']=[]
    else:
        values[0]=change
    client=SyntheticClient(values);run(client)
    c=project(client.exchanges)
    assert (c['status'],c['error_code'],c['returned'])==(wanted,change,0)


def test_run_status_delivers_twenty_records_with_four_hundred_source_links():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from app.external_context.service import freeze
    from app.workflows.routes import router_for
    from test_m11_smoke import run_sample
    values=responses(count=232)
    identifiers=[str(10000000+i) for i in range(20)]
    def fill(page):
        for row in page['data']['target']['evidences']['rows']:
            row['literature']=identifiers
    for i in (6,7):
        set_payload(values,i,fill)
    client=SyntheticClient(values);run(client)
    from test_brief_contracts import service_fixture
    from app.briefs import contracts as B
    from app.briefs.render import artifact
    from app.briefs.routes import _response as brief_response
    from app.external_context.service import presentation
    import json
    view=run_sample()
    brief=service_fixture()['verified']['brief']
    rid=brief['run_id']
    view.update(run_id=rid,evidence_url='/api/v1/runs/'+rid+'/evidence',overlap_url='/api/v1/runs/'+rid+'/overlap')
    members=[dict(pmid=i,document_id=str(uuid4()),metadata_revision_id=str(uuid4()),
                  study_ids=[str(uuid4()) for _ in range(10)]) for i in identifiers]
    external=freeze(str(uuid4()),str(uuid4()),view['run_id'],SCOPE,{},client.exchanges,members=members)
    view.update(profile_id=PROFILE,external_context=external)
    view['progress']['completed_stages'].insert(1,'query_open_targets')
    view['progress']['stage_count']=18
    app=FastAPI()
    evidence_wire={'external_context':external,'draft':{'text':'x'*1_990_000}}
    app.include_router(router_for(SimpleNamespace(view=lambda _:view,evidence_view=lambda *_:evidence_wire),None,None,None))
    with TestClient(app) as browser:
        received=browser.get('/api/v1/runs/'+view['run_id'])
        assert browser.get(view['evidence_url']).json()==evidence_wire
    assert received.status_code==200 and len(received.content)>65536
    assert received.json()['external_context']==external
    brief['external_context']=external
    brief['provenance']['configuration']['profile_id']=PROFILE
    brief['presentation']['sections'][-1]['paragraphs'].extend(presentation(external))
    assert brief_response(brief,B.BriefView).status_code==200
    eid=str(uuid4())
    content,md_hash,manifest_hash=artifact(brief,eid,brief['created_at'],'json','verified')
    assert json.loads(content)['external_context']==external
    metadata=service_fixture()['verified_json']['export']
    metadata.update(id=eid,brief_id=brief['id'],revision_id=brief['revision_id'],revision=brief['revision'],run_id=rid,
                    filename=f"brief-{brief['id']}-r{brief['revision']}-{eid}.json",content=content,content_bytes=len(content.encode()),
                    content_sha256=manifest_hash,manifest_sha256=manifest_hash,markdown_sha256=md_hash)
    assert brief_response(metadata,B.ExportView).status_code==200
    assert len(external['records'])==20 and all(len(r['publications'])==20 for r in external['records'])


@pytest.mark.parametrize('mutation',['foreign_selection','unbound_total','moved_pointer','injected_candidate'])
def test_even_rehashed_inconsistent_scope_coverage_and_citation_paths_are_rejected(mutation):
    from app.integrations.open_targets.contracts import digest
    from app.external_context.contracts import ExternalContext
    c=project(exchanges())
    if mutation=='foreign_selection':
        c['request']['selected_phenotype_id']='EFO_99999'
    elif mutation=='unbound_total':
        c['reported_total']=900
    elif mutation=='moved_pointer':
        c['records'][0]['provenance'][0]['pointer']='/result/structuredContent/data/secret'
    else:
        c['candidates']['targets'].clear()
    c['payload_sha256']=digest({k:v for k,v in c.items() if k!='payload_sha256'})
    with pytest.raises(ValidationError):ExternalContext.model_validate(c)


def test_publication_links_cannot_exceed_pinned_registry_record_budget():
    from app.external_context.contracts import ExternalContext
    from app.integrations.open_targets.contracts import digest
    members=[dict(pmid=str(i),document_id=str(uuid4()),metadata_revision_id=str(uuid4()),study_ids=[]) for i in (41,42)]
    c=project(exchanges(1,['41','42']),members=members)
    for publication in c['records'][0]['publications']:
        publication['study_ids']=[str(uuid4()) for _ in range(101)]
    c['payload_sha256']=digest({k:v for k,v in c.items() if k!='payload_sha256'})
    with pytest.raises(ValidationError):
        ExternalContext.model_validate(c)


def test_corrupt_suffix_preserves_validated_first_page_without_claiming_completeness():
    receipts=exchanges(232)
    receipts[-1]['raw_sha256']='f'*64
    c=project(receipts)
    assert (c['status'],c['returned'],c['pages'],c['complete'],c['error_code'])==('partial',10,1,False,'REPLAY_INVALID')
    assert c['raw_sha256']==[r['raw_sha256'] for r in receipts[:7]]


@pytest.mark.parametrize('mutation',['doi_match','numeric_unsupported','no_pages','bad_target_path','bad_release_path','null_release','repeated_match'])
def test_rehashed_provably_impossible_projection_fails(mutation):
    from app.integrations.open_targets.contracts import digest
    from app.external_context.contracts import ExternalContext
    members=[dict(pmid='17',document_id=str(uuid4()),metadata_revision_id=str(uuid4()),study_ids=[])]
    c=project(exchanges(1,['17','doi:17','19']),members=members)
    pubs=c['records'][0]['publications']
    if mutation=='doi_match':pubs[1].update({**pubs[0],'identifier':'doi:17'})
    elif mutation=='numeric_unsupported':pubs[2]['status']='unsupported'
    elif mutation=='repeated_match':pubs[2].update({**pubs[0],'identifier':'19'})
    elif mutation=='no_pages':c['pages']=0
    elif mutation=='bad_target_path':
        c['target']['provenance'][0]['pointer']=c['candidates']['targets'][0]['provenance'][0]['pointer']='/result/structuredContent/wrong'
    elif mutation=='bad_release_path':c['release_provenance']['pointer']='/result/structuredContent/notRelease'
    else:c['release']=None
    c['payload_sha256']=digest({k:v for k,v in c.items() if k!='payload_sha256'})
    with pytest.raises(ValidationError):
        ExternalContext.model_validate(c)


def test_paper_http_shapes_still_pass_frozen_m11_m12_readers():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from test_m12_smoke import checker,service_fixture
    from app.workflows.routes import router_for
    from app.briefs.routes import router_for as briefs_router
    fixture=service_fixture()
    facts=fixture['source_facts']
    run={**facts['run'],'external_context':None}
    brief={**fixture['verified']['brief'],'external_context':None}
    service=SimpleNamespace(view=lambda _:run,get=lambda _:{**run,'input':{'profile_id':'papers-m11-v1'}},cancel=lambda _:None,resume=lambda *_:{'reused':True},
        evidence_view=lambda *_:{**facts['evidence'],'external_context':None})
    app=FastAPI();app.include_router(router_for(service,None,None,None))
    app.include_router(briefs_router(SimpleNamespace(get=lambda *_:brief,create=lambda *_:{'brief':brief,'reused':False})))
    m=checker();url='/api/v1/runs/'+run['run_id']
    with TestClient(app) as client:
        paper=client.get(url).json()
        m.m11.verify_run(paper)
        wire=client.get(url+'/evidence').json()
        assert 'external_context' not in wire
        m.m11.verify_evidence(paper,wire,context=facts['context'],details=facts['details'],source_pins=facts['source_pins'])
        for endpoint in ('cancel','resume'):
            m.m11.verify_run(client.post(url+'/'+endpoint,headers={'Idempotency-Key':str(uuid4())}).json()['run'])
        m.verify_brief(client.get('/api/v1/briefs/'+brief['id']).json(),facts)
        created=client.post('/api/v1/briefs',json=dict(run_id=run['run_id'],claims=[],notes='',acknowledge_partial=True),
                            headers={'Idempotency-Key':str(uuid4())})
        m.verify_brief(created.json()['brief'],facts)


def test_no_external_io_once_paper_reserve_is_reached(monkeypatch):
    from app.external_context import runner
    from datetime import datetime,timezone,timedelta
    from types import SimpleNamespace
    lease=SimpleNamespace(run_id=uuid4(),deadline_at=datetime.now(timezone.utc)+timedelta(seconds=59))
    monkeypatch.setattr(runner.subprocess,'Popen',lambda *_a,**_k:pytest.fail('spawned after reserve'))
    assert runner.query(lease)==runner.context_id(lease.run_id)


def test_blocked_publication_and_acquisition_share_one_parent_allowance(monkeypatch,tmp_path):
    from app.external_context import runner
    from datetime import datetime,timezone,timedelta
    from types import SimpleNamespace
    import subprocess,sys,time
    started=time.monotonic()
    lease=SimpleNamespace(run_id=uuid4(),token=uuid4(),deadline_at=datetime.now(timezone.utc)+timedelta(seconds=65),
        service=SimpleNamespace(settings=SimpleNamespace(workspace_id=uuid4(),artifact_dir=tmp_path,
            database_url=SimpleNamespace(get_secret_value=lambda:''))))
    actual=subprocess.Popen
    seen=[]
    def slow(command,**options):
        seen.append(command[3])
        delay=.15 if command[3]=='acquire' else 4
        return actual([sys.executable,'-c',f'import time;time.sleep({delay})'],**options)
    monkeypatch.setattr(runner,'ALLOWANCE',.7)
    monkeypatch.setattr(runner,'HANDOFF',.4,raising=False)
    monkeypatch.setattr(runner.subprocess,'Popen',slow)
    assert runner.query(lease)==runner.context_id(lease.run_id)
    assert seen==['acquire','publish'] and .6 <= time.monotonic()-started < 1.3


@pytest.mark.parametrize('fault',['candidate_row','foreign_receipt','false_empty','false_auth','release_exchange'])
def test_precise_entity_positions_source_types_and_availability(fault):
    from app.integrations.open_targets.contracts import digest
    from app.external_context.contracts import ExternalContext
    c=project(exchanges())
    if fault=='candidate_row':
        for entity in (c['target'],c['candidates']['targets'][0]):
            for field in entity['provenance']:
                field['pointer']=field['pointer'].replace('/targets/0/','/targets/2/')
    elif fault=='foreign_receipt':
        for field in c['records'][0]['provenance']:
            field.update(exchange_index=1,raw_sha256=c['raw_sha256'][0])
    elif fault=='false_empty':c.update(status='complete',reported_total=0,returned=0,records=[])
    elif fault=='false_auth':c.update(status='auth_required',error_code='NO_MATCH',complete=False)
    else:c['release_provenance'].update(exchange_index=1,raw_sha256=c['raw_sha256'][0])
    c['payload_sha256']=digest({k:v for k,v in c.items() if k!='payload_sha256'})
    with pytest.raises(ValidationError):ExternalContext.model_validate(c)
