"""Opt-in limited M08 actual source/citation acceptance. Never substitutes test doubles.

Two fixed development cases per explicit evaluation revision. Durable case IDs allow read-back of an
interrupted attempt; idempotency prevents an automatic new generation attempt.
"""
import argparse
from datetime import datetime, timezone
import json
import math
import re
from pathlib import Path
import sys
import time
from uuid import UUID, uuid5, NAMESPACE_URL
import httpx
from langsmith import Client
from urllib3.util.retry import Retry

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'services/api'));sys.path.insert(0,str(ROOT/'scripts'))
from app.config import Settings
from app.observability import TraceRecorder
from app.retrieval.filters import FilterSpec
from app.retrieval.providers import input_hash
from m06_smoke import QUESTIONS, PARAMETERS

MODEL='gpt-5.4-mini-2026-03-17'
UNANSWERABLE='What randomized intervention effect does this paper report for an HSD17B13-targeted treatment in children?'
NARROW_ANSWERABLE='Which genetic model was described as most robust for predicting advanced and significant fibrosis when added to well-known clinical factors?'


def verify_draft(draft,context,details):
    """Independent acceptance invariants, never invokes production verifier."""
    assert draft['status']=='completed' and draft['model']==MODEL
    assert draft['context_id']==context['id']
    for key in ('search_id','snapshot_id','query_hash'):assert draft[key]==context[key]
    candidates={r['candidate']['chunk_id']:r['candidate'] for r in context['candidates'] if r['candidate']['chunk_id'] in context['context_chunk_ids']}
    evidence={e['id']:e for e in draft['evidence']};claims={c['id']:c for c in draft['claims']};citations={c['id']:c for c in draft['citations']}
    assert len(evidence)==len(draft['evidence'])<=8 and len(claims)==len(draft['claims'])<=8 and len(citations)==len(draft['citations'])<=24
    for e in evidence.values():
        assert e['chunk_ids'] and set(e['chunk_ids'])<=candidates.keys()
        available={s['source_span_id'] for chunk in e['chunk_ids'] for s in details[chunk]['source_excerpts']}
        assert e['source_span_ids'] and set(e['source_span_ids'])<=available
    for citation in citations.values():
        candidate=candidates[citation['chunk_id']] if citation['chunk_id'] in candidates else None
        assert candidate is not None and citation['claim_id'] in claims
        assert citation['claim_revision']==claims[citation['claim_id']]['revision']
        assert citation['document_id']==candidate['document_id'] and citation['version_id']==candidate['version_id']
        if 'metadata_revision_id' in candidate:assert citation['metadata_revision_id']==candidate['metadata_revision_id']
        detail=details[citation['chunk_id']]
        assert detail['chunk']['id']==citation['chunk_id'] and detail['chunk']['document_version_id']==citation['version_id']
        excerpts=[s for s in detail['source_excerpts'] if s['source_span_id']==citation['source_span_id'] and s['source_start']<=citation['source_start']<citation['source_end']<=s['source_end']]
        assert excerpts,'Citation extends outside a selected mapped excerpt.'
        assert any(s['context_text'][citation['source_start']-s['context_start']:citation['source_end']-s['context_start']]==citation['quote'] for s in excerpts)
        assert citation['identity_check']=='passed' and citation['location_check']=='passed'
    supported=[]
    for claim in claims.values():
        assert not claim['count_summary_ids'],'M08 cannot claim a nonexistent count basis.'
        assert set(claim['evidence_ids'])<=evidence.keys() and set(claim['citation_ids'])<=citations.keys()
        assert all(citations[c]['claim_id']==claim['id'] for c in claim['citation_ids'])
        if claim['verification_status']=='supported':
            # Independent acceptance policy: M08 has no curated identity/count basis.
            # Treat identity-bearing study/cohort prose conservatively rather than
            # trusting the service's status or the model's semantic verdict.
            words=set(re.findall(r'[a-z]+',claim['claim_text'].lower()))
            identity_terms={'study','studies','cohort','cohorts','analysis','analyses','participants','patients','individuals','subjects'}
            identity_qualifiers={'another','additional','separate','different','other','independent','independence','distinct','unique','both','multiple','several','one','two','three','four','five','six','seven','eight','nine','ten','total','combined','pooled','disjoint'}
            assert not (words & identity_terms and (words & identity_qualifiers or re.search(r'\d',claim['claim_text']))),'Supported assertion lacks a curated identity/count basis.'
            assert claim['evidence_ids'] and claim['citation_ids']
            allowed_spans={s for e in claim['evidence_ids'] for s in evidence[e]['source_span_ids']}
            for identity in claim['citation_ids']:
                c=citations[identity]
                assert claim['claim_text'] in c['quote'],'Supported wording introduces text absent from the cited quotation.'
                assert c['source_span_id'] in allowed_spans and c['numeric_check'] in ('passed','not_applicable') and c['support_check']=='supported'
            supported.append(claim['id'])
    usage=draft['usage']
    assert type(usage['generation_calls']) is int and 1<=usage['generation_calls']<=5
    assert not usage['uncertain'] and usage['cost_status']=='partial'
    assert all(type(usage[k]) is int and usage[k]>=0 for k in ('input_tokens','output_tokens'))
    assert usage['output_tokens']<=2000*usage['generation_calls']
    assert all(math.isfinite(usage[k]) and 0<=usage[k]<=.25 for k in ('estimated_generation_usd','reserved_generation_usd'))
    if draft['answer_status']=='supported':assert supported and len(supported)==len(claims)
    if draft['answer_status']=='insufficient':assert not supported
    return {'status':'passed','claims':len(claims),'supported_claims':len(supported),'citations':len(citations),'evidence_records':len(evidence),'answer_status':draft['answer_status'],'usage':usage}


def exchange(client,path,body=None,key=None):
    response=client.request('GET' if body is None else 'POST',path,json=body,headers={'Idempotency-Key':key} if body is not None else {})
    if response.status_code not in (200,202):raise RuntimeError(f'Local acceptance returned HTTP {response.status_code}.')
    return response.json()


def save(path,report):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(report,indent=2)+'\n')


def read_trace(settings,draft):
    assert draft['trace_delivery_status']=='submitted'
    # Acceptance reads can take longer than the deliberately short production
    # trace-write deadline. One bounded read, no SDK or application retry.
    client=Client(api_url='https://api.smith.langchain.com',api_key=settings.langsmith_api_key.get_secret_value(),
                  auto_batch_tracing=False,timeout_ms=(3000,20000),retry_config=Retry(total=0),info={},disable_prompt_cache=True)
    recorder=TraceRecorder(settings,client=client)
    try:
        runs=list(recorder.client.list_runs(trace_id=draft['trace_id'],limit=10))
        root=next(r for r in runs if str(r.id)==draft['trace_id'])
        assert root.name=='m08_evidence_draft' and root.end_time and not root.error
        children=[r for r in runs if str(r.parent_run_id)==draft['trace_id']]
        assert {'validate_scope','extract_evidence','finalize'}<={r.name for r in children}
        for run in [root,*children]:
            assert run.end_time and not run.inputs and not run.outputs
            assert (run.extra or {}).get('metadata',{}).get('milestone')=='M08'
            encoded=run.model_dump_json()
            for secret in (settings.openai_api_key,settings.pinecone_api_key,settings.langsmith_api_key):
                if secret:assert secret.get_secret_value() not in encoded
            assert 'HSD17B13' not in encoded and 'FAKE_SECRET' not in encoded
        return {'status':'passed','trace_id':draft['trace_id'],'children':len(children),'sanitized':True}
    finally:recorder.close()


def historical_unanswerable(path,snapshot):
    previous=json.loads(path.read_text())
    assert previous['snapshot_id']==snapshot
    case=next(c for c in previous['cases'] if c['name']=='unanswerable')
    result=case['actual_result']
    assert result['status']=='completed' and result['answer_status']=='insufficient' and not result['claims']
    assert result['id']==case['draft_id'] and result['context_id']==case['context_id'] and result['query_hash']==input_hash(UNANSWERABLE)
    return {k:case[k] for k in ('name','operation_key','context_id','search_id','draft_id')}|{'historical_reuse':True,'original_evaluation':previous['evaluation_revision']}


def live(snapshot,output,evaluation_revision="m08-live-v1",reuse_unanswerable=None):
    settings=Settings()
    assert settings.openai_api_key and settings.pinecone_api_key and settings.langsmith_enabled and settings.langsmith_api_key, 'Required configured providers/tracing are missing; no live work started.'
    source_question=NARROW_ANSWERABLE if evaluation_revision=='m08-live-v5' else QUESTIONS[0]
    report=json.loads(output.read_text()) if output.exists() else {'milestone':'M08','started_at':datetime.now(timezone.utc).isoformat(),'snapshot_id':snapshot,'evaluation_revision':evaluation_revision,'source_question':source_question,'status':'running','cases':[]}
    assert report['snapshot_id']==snapshot and report.get('evaluation_revision','m08-live-v1')==evaluation_revision
    if reuse_unanswerable and not any(c['name']=='unanswerable' for c in report['cases']):
        report['cases'].append(historical_unanswerable(reuse_unanswerable,snapshot))
    report['status']='running';save(output,report)
    try:
        with httpx.Client(base_url='http://127.0.0.1:3000',timeout=90,headers={'Origin':'http://127.0.0.1:3000'},trust_env=False,follow_redirects=False) as client:
            records=[]
            for name,question in [('source_grounded',source_question),('unanswerable',UNANSWERABLE)]:
                case=next((c for c in report['cases'] if c['name']==name),None)
                if case is None:
                    case={'name':name,'operation_key':str(uuid5(NAMESPACE_URL,'human-genetics-'+evaluation_revision+':'+snapshot+':'+name))};report['cases'].append(case);save(output,report)
                if 'context_id' not in case:
                    search=exchange(client,'/api/hybrid/search',{'snapshot_id':snapshot,'question':question,'filters':FilterSpec().model_dump(),'parameters':PARAMETERS},case['operation_key'])
                    context=exchange(client,'/api/contexts',{'search_id':search['id'],'question':question},case['operation_key'])
                    case.update(context_id=context['id'],search_id=search['id']);save(output,report)
                context=exchange(client,'/api/contexts/'+case['context_id'])
                assert context['query_hash']==input_hash(question)
                assert context['context_chunk_ids'],'An unanswerable-with-evidence case is required.'
                if 'draft_id' not in case:
                    draft=exchange(client,'/api/evidence-drafts',{'context_id':context['id'],'question':question},case['operation_key'])
                    case['draft_id']=draft['id'];save(output,report)
                deadline=time.monotonic()+140
                while True:
                    draft=exchange(client,'/api/evidence-drafts/'+case['draft_id'])
                    case['last_status']=draft['status'];save(output,report)
                    if draft['status'] not in ('queued','running'):break
                    if time.monotonic()>=deadline:raise RuntimeError('Bounded draft did not complete.')
                    time.sleep(1)
                case['actual_result']=draft;save(output,report)
                details={identity:exchange(client,'/api/chunks/'+identity) for identity in context['context_chunk_ids']}
                summary=verify_draft(draft,context,details)
                snapshot_record=exchange(client,'/api/hybrid/snapshots/'+snapshot)
                members={m['document_id']:m for m in snapshot_record['members']}
                assert all(c['metadata_revision_id']==members[c['document_id']]['metadata_revision_id'] for c in draft['citations'])
                if name=='source_grounded':assert summary['supported_claims']>=1,'Actual source draft had no supported claim; inspect before proceeding.'
                else:assert draft['answer_status']=='insufficient' and summary['supported_claims']==0
                historical=case.get('historical_reuse',False)
                if historical:assert name=='unanswerable' and not draft['claims']
                cached=exchange(client,'/api/evidence-drafts/'+draft['id']) if historical else exchange(client,'/api/evidence-drafts',{'context_id':context['id'],'question':question},case['operation_key'])
                assert cached['id']==draft['id'] and cached['claims']==draft['claims'] and cached['citations']==draft['citations']
                case.update(summary=summary,cache_reused=not historical,historical_read_reused=historical,source_mappings_verified=True,actual_result=draft);save(output,report);records.append(draft)
            report['live_trace_readback']=[]
            for draft in records:
                report['checking_phase']='cloud_trace:'+draft['trace_id'];save(output,report)
                report['live_trace_readback'].append(read_trace(settings,draft));save(output,report)
            report['status']='passed';save(output,report)
            print(json.dumps({'status':'passed','report':str(output),'draft_ids':[d['id'] for d in records]}))
    except Exception as failure:
        report['status']='failed';report['safe_error']='Stopped on required acceptance failure. Existing IDs and evidence retained; do not delete to trigger new calls.'
        known={'AssertionError','StopIteration','RuntimeError','ReadTimeout','ConnectTimeout','LangSmithRateLimitError','LangSmithConnectionError','LangSmithAPIError'}
        report['failure_kind']=type(failure).__name__ if type(failure).__name__ in known else 'other_error'
        save(output,report)
        raise SystemExit('M08 live check failed; inspect sanitized local report before any further work.') from None


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--live',action='store_true');parser.add_argument('--snapshot',type=UUID);parser.add_argument('--output',type=Path,default=ROOT/'.local/m08-smoke.json');parser.add_argument('--evaluation-revision',choices=('m08-live-v1','m08-live-v2','m08-live-v3','m08-live-v4','m08-live-v5'),default='m08-live-v1');parser.add_argument('--reuse-unanswerable',type=Path);args=parser.parse_args()
    if not args.live or not args.snapshot:parser.error('--live and an existing --snapshot UUID required')
    live(str(args.snapshot),args.output,args.evaluation_revision,args.reuse_unanswerable)
