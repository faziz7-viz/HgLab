"""Actual worker, PostgreSQL attempt receipts, source withdrawal and immutable Brief."""
import json
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from app.workflows.worker import Worker
from test_brief_service import paper, export, verify
from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid
from test_m15_external import PROFILE, SCOPE

def make_run(paper):
    service = paper['reviews']
    previous = service.get(paper['run_id'])
    return service.admit(dict(question='Illustrative context',corpus_snapshot_id=str(previous['corpus_snapshot_id']),
        profile_id=PROFILE,filters={},include_open_targets=True,external_scope=SCOPE),uuid4())['run_id']

def worker(paper):
    return Worker(paper['reviews'], InMemorySaver(), hybrid=paper['reviews'].hybrid,
                  context=paper['evidence'].context,evidence=paper['evidence'],graph_service=paper['graph'])

def offline_child(monkeypatch,pmid=None):
    from app.external_context import runner
    from time import monotonic
    import subprocess
    calls=[]
    original_popen=subprocess.Popen
    harness="""
import httpx,json,sys
sys.path.append('tests')
from test_open_targets_service import responses,set_payload
from app.external_context import runner
from functools import partial
values=responses(count=1)
if PMID:
    set_payload(values,6,lambda p:p['data']['target']['evidences']['rows'][0].update(literature=[PMID]))
values=iter(values)
def handle(request):
    sent=json.loads(request.content); value=next(values)
    if 'id' not in sent: return httpx.Response(202)
    return httpx.Response(200,json={'jsonrpc':'2.0','id':sent['id'],'result':value})
runner.MCPClient=partial(runner.MCPClient,transport=httpx.MockTransport(handle))
sys.exit(runner.main())
"""
    def start(command,**options):
        assert command[1:3]==['-m','app.external_context.runner']
        calls.append((command[3],float(command[-2])-monotonic()))
        if command[3]=='acquire':
            command=[command[0],'-c','PMID='+repr(pmid)+'\n'+harness,*command[3:]]
        return original_popen(command,**options)
    monkeypatch.setattr(runner.subprocess,'Popen',start)
    return calls


def test_enriched_worker_freezes_export_and_withdraws_derived_content(paper,monkeypatch):
    calls=offline_child(monkeypatch)
    reviews=paper['reviews'];rid=make_run(paper)
    w=worker(paper);assert w.run_once(rid)
    view=reviews.view(rid)
    assert view['status'] in ('completed','degraded') and 0 < calls[0][1] <= 20
    assert [phase for phase,_ in calls]==['acquire','publish'] and view['progress']['stage_count']==18
    c=view['external_context']
    assert c['status']=='complete' and c['records'] and c['run_id']==rid
    assert reviews.view(paper['run_id'])['external_context'] is None
    checkpoint=w.saver.get({'configurable':{'thread_id':rid}})['channel_values']
    assert checkpoint['external_context_ref']==c['id'] and 'raw_sha256' not in str(checkpoint)
    wire=reviews.evidence_view(rid,paper['evidence'],paper['registry'])
    old=reviews.evidence_view(paper['run_id'],paper['evidence'],paper['registry'])
    assert [(x['unit'],x['value']) for x in wire['assessment']['summaries']]==[(x['unit'],x['value']) for x in old['assessment']['summaries']]
    claims=[{'claim_id':claim['id'],'text':claim['claim_text']} for claim in wire['draft']['claims']]
    b=paper['service'].create(dict(run_id=rid,claims=claims,acknowledge_partial=False,notes=''),uuid4())['brief']
    assert b['external_context']==c and len(b['presentation']['sections'])==8
    b=verify(paper,b)
    saved=export(paper,b,format='json')
    assert json.loads(saved['content'])['external_context']==c
    assert 'Open Targets' in export(paper,b)['content']
    with reviews.store.connect() as conn:
        conn.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(reviews.settings.workspace_id,wire['draft']['citations'][0]['document_id']))
    assert reviews.view(rid)['external_context'] is None
    assert paper['service'].get_export(saved['id'])['content'] is None
    with reviews.store.connect() as conn:
        assert conn.execute('SELECT count(*) AS n FROM external_contexts WHERE run_id=%s',(rid,)).fetchone()['n']==0
        assert conn.execute('SELECT count(*) AS n FROM external_attempt_events WHERE run_id=%s',(rid,)).fetchone()['n']==0


def test_historical_enriched_brief_uses_saved_profile_without_permitting_execution(paper,monkeypatch):
    from copy import deepcopy
    from app.retrieval.service import digest
    from app.workflows.service import PROFILES, ReviewError
    offline_child(monkeypatch)
    reviews=paper['reviews'];rid=make_run(paper)
    assert worker(paper).run_once(rid)
    wire=reviews.evidence_view(rid,paper['evidence'],paper['registry'])
    context_before=wire['external_context']
    assert context_before and context_before['status']=='complete'
    claims=[{'claim_id':claim['id'],'text':claim['claim_text']} for claim in wire['draft']['claims']]
    brief=paper['service'].create(dict(run_id=rid,claims=claims,acknowledge_partial=False,notes=''),uuid4())['brief']
    brief=verify(paper,brief)
    saved=export(paper,brief,format='json')

    newer=deepcopy(PROFILES[PROFILE]);newer['evidence']['prompt_hash']='a'*64
    monkeypatch.setitem(PROFILES,PROFILE,newer)
    assert reviews.view(rid)['external_context']==context_before
    current=paper['service'].get(brief['id'])
    assert current['availability']=='available' and current['status']=='verified'
    assert paper['service'].get_export(saved['id'])['content']==saved['content']
    run=reviews.get(rid)
    with pytest.raises(ReviewError,match='CONFIGURATION_MISMATCH'):
        reviews.validate_pins(run)
    reviews.validate_read_pins(run)
    for status in ('queued','running','failed','cancelled'):
        with pytest.raises(ReviewError,match='CONFIGURATION_MISMATCH'):
            reviews.validate_read_pins({**run,'status':status})
    for fault in ('profile_hash','profile_id','external_flag'):
        altered=deepcopy(run)
        if fault=='profile_hash':altered['profile']['evidence']['prompt_hash']='b'*64
        elif fault=='profile_id':altered['profile']['id']='papers-m11-v1'
        else:altered['profile']['include_open_targets']=False
        if fault!='profile_hash':altered['configuration_hash']=digest(altered['profile'])
        with pytest.raises(ReviewError,match='CONFIGURATION_MISMATCH'):
            reviews.validate_read_pins(altered)
    with reviews.store.connect() as c:
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(reviews.settings.workspace_id,wire['draft']['citations'][0]['document_id']))
    assert reviews.view(rid)['external_context'] is None
    assert paper['service'].get_export(saved['id'])['content'] is None

def test_admitted_uncertain_attempt_is_not_reissued(paper,monkeypatch):
    from app.external_context.store import admit_attempt
    from app.external_context.runner import query
    from app.external_context import runner
    rid=make_run(paper)
    with paper['reviews'].owned(rid) as lease:
        assert admit_attempt(lease)[1] is True
        offline_child(monkeypatch)
        ref=query(lease)
        assert query(lease)==ref
        saved=paper['reviews'].view(rid)['external_context']
        assert saved['id']==ref and saved['error_code']=='ATTEMPT_INTERRUPTED'
        with paper['reviews'].store.connect() as c:
            assert not c.execute('SELECT 1 FROM external_attempt_events WHERE run_id=%s',(rid,)).fetchone()


def test_metadata_drift_withholds_enriched_content_privately_until_withdrawal(paper,monkeypatch):
    from app.external_context import runner
    from psycopg.types.json import Jsonb
    original=runner.launch
    def timeout(lease,phase,until,reason):
        if phase=='acquire':
            runner.admit_attempt(lease)
            return 'TIMEOUT'
        return original(lease,phase,until,reason)
    monkeypatch.setattr(runner,'launch',timeout)
    rid=make_run(paper);reviews=paper['reviews']
    assert worker(paper).run_once(rid)
    wire=reviews.evidence_view(rid,paper['evidence'],paper['registry'])
    assert wire['external_context']['error_code']=='TIMEOUT' and wire['availability']=='available'
    claims=[{'claim_id':x['id'],'text':x['claim_text']} for x in wire['draft']['claims']]
    b=paper['service'].create(dict(run_id=rid,claims=claims,acknowledge_partial=False,notes=''),uuid4())['brief']
    saved=export(paper,b,format='json',mode='draft')
    doc=wire['draft']['citations'][0]['document_id']
    with reviews.store.connect() as c:
        revision=uuid4()
        c.execute("INSERT INTO document_metadata_revisions(id,document_id,workspace_id,revision,metadata,provenance) VALUES(%s,%s,%s,2,%s,'{}')",
                  (revision,doc,reviews.settings.workspace_id,Jsonb({'title':'New metadata'})))
        c.execute('UPDATE documents SET metadata_revision_id=%s WHERE id=%s',(revision,doc))
    assert reviews.view(rid)['external_context'] is None
    assert paper['service'].get_export(saved['id'])['content'] is None
    reviews.initialize()
    with reviews.store.connect() as c:
        assert c.execute('SELECT 1 FROM external_contexts WHERE run_id=%s',(rid,)).fetchone()
        assert c.execute('SELECT 1 FROM brief_export_content WHERE export_id=%s',(saved['id'],)).fetchone()
        assert c.execute('SELECT source_revoked_at FROM review_runs WHERE id=%s',(rid,)).fetchone()['source_revoked_at'] is None
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(reviews.settings.workspace_id,doc))
        assert not c.execute('SELECT 1 FROM external_contexts WHERE run_id=%s',(rid,)).fetchone()
        assert not c.execute('SELECT 1 FROM brief_export_content WHERE export_id=%s',(saved['id'],)).fetchone()


@pytest.mark.parametrize('paper',['m15_origin'],indirect=True)
def test_revoked_outside_assertion_snapshot_purges_accepted_link_receipts_and_export(paper,monkeypatch):
    from app.registry.contracts import ReviewInput, RecordInput
    registry=paper['registry'];reviews=paper['reviews'];workspace=reviews.settings.workspace_id
    with reviews.store.connect() as c:
        study=registry.store.current(c,registry.store.research_dataset(c)['id'])[0]
        proof=c.execute('SELECT payload FROM registry_assertions WHERE workspace_id=%s',(workspace,)).fetchone()['payload']
        origin=c.execute('SELECT hs.id FROM evidence_drafts d JOIN contexts cx ON cx.id=d.context_id '
                         'JOIN hybrid_searches sr ON sr.id=cx.search_id JOIN hybrid_snapshots hs ON hs.id=sr.snapshot_id '
                         'WHERE d.id=%s',(proof['_draft_id'],)).fetchone()['id']
    did=proof['_draft_id']
    def accept(r):
        return registry.review(ReviewInput(draft_id=did,record_id=r['id'],expected_revision_id=r['revision_id'],
            decision='accept',method='human_attestation',human_attestation=True,reason='Synthetic test fixture.'))
    accept(study)
    accept(registry.save_record(RecordInput(draft_id=did,record_id=None,expected_revision_id=None,type='document_study',
        data={'document_id':proof['document_id'],'study_id':study['id']},source_assertion_ids=[proof['id']],identity_ambiguity=False)))
    offline_child(monkeypatch,pmid='17')
    rid=make_run(paper)
    assert origin!=reviews.get(rid)['corpus_snapshot_id']
    assert worker(paper).run_once(rid)
    c=reviews.view(rid)['external_context']
    assert c['records'][0]['publications'][0]['study_ids']==[study['id']]
    b=paper['service'].create(dict(run_id=rid,claims=[],notes='',acknowledge_partial=True),uuid4())['brief']
    saved=export(paper,b,format='json',mode='draft')
    with reviews.store.connect() as conn:
        conn.execute("UPDATE hybrid_snapshot_states SET status='indexing' WHERE workspace_id=%s AND snapshot_id=%s",(workspace,origin))
        assert conn.execute('SELECT 1 FROM external_contexts WHERE run_id=%s',(rid,)).fetchone()
        assert conn.execute('SELECT 1 FROM brief_export_content WHERE export_id=%s',(saved['id'],)).fetchone()
        conn.execute("UPDATE hybrid_snapshot_states SET status='ready' WHERE workspace_id=%s AND snapshot_id=%s",(workspace,origin))
    with reviews.store.connect() as conn:
        conn.execute("UPDATE hybrid_snapshot_states SET status='revoked',payload=payload || '{\"status\":\"revoked\"}'::jsonb "
                     "WHERE workspace_id=%s AND snapshot_id=%s",(workspace,origin))
    with reviews.store.connect() as conn:
        for table in ('external_attempt_events','external_contexts','external_dependencies'):
            assert not conn.execute('SELECT 1 FROM '+table+' WHERE run_id=%s',(rid,)).fetchone()
        assert not conn.execute('SELECT 1 FROM brief_export_content WHERE export_id=%s',(saved['id'],)).fetchone()
    assert reviews.view(rid)['external_context'] is None
    assert paper['service'].get_export(saved['id'])['content'] is None


def test_prebound_fallback_keeps_paper_answer_and_named_checkpoint_when_no_external_time(paper,monkeypatch):
    from app.external_context import runner
    from datetime import datetime,timezone,timedelta
    original=runner.query
    def drained(lease):
        lease.deadline_at=datetime.now(timezone.utc)+timedelta(seconds=60)
        return original(lease)
    monkeypatch.setattr(runner,'query',drained)
    monkeypatch.setattr(runner,'launch',lambda *_:pytest.fail('provider invoked with no allowance'))
    rid=make_run(paper);w=worker(paper);assert w.run_once(rid)
    view=paper['reviews'].view(rid)
    assert view['status'] in ('completed','degraded') and 'query_open_targets' in view['progress']['completed_stages']
    c=view['external_context'];assert c['status']=='unavailable' and c['error_code']=='PAPER_TIME_RESERVED'
    assert w.saver.get({'configurable':{'thread_id':rid}})['channel_values']['external_context_ref']==c['id']
    with paper['reviews'].store.connect() as db:
        assert not db.execute('SELECT 1 FROM external_attempts WHERE run_id=%s',(rid,)).fetchone()
