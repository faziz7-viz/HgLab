"""Opt-in live M07 acceptance using the existing source snapshot and query vectors.

Three contexts maximum: the two M06 questions and a one-candidate scoped search.
No index creation, corpus embedding, model substitution or automatic paid retry.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
from uuid import UUID, uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/api'))
sys.path.insert(0, str(ROOT / 'scripts'))
from app.config import Settings
from app.observability import TraceRecorder
from app.retrieval.filters import FilterSpec
from m06_smoke import QUESTIONS, PARAMETERS, cached_vectors_and_ledger


def verify_context(result, search):
    """Independent acceptance invariants; does not call production selection."""
    assert all(result[k] == search[k] for k in ('snapshot_id', 'query_hash'))
    assert result['search_id'] == search['id'] and result['model'] == 'bge-reranker-v2-m3'
    assert result['mode'] == 'reranked', 'Live reranker success is required; fallback is not live acceptance.'
    expected = search['results'][:30]
    assert [r['candidate'] for r in result['candidates']] == expected
    ranked = [r for r in result['candidates'] if r['rerank_rank'] is not None]
    assert 0 < len(ranked) <= min(10, len(expected))
    assert sorted(r['rerank_rank'] for r in ranked) == list(range(1, len(ranked)+1))
    assert all(type(r['rerank_score']) in (int,float) and math.isfinite(r['rerank_score']) for r in ranked)
    ranked.sort(key=lambda r:r['rerank_rank'])
    assert [(r['rerank_score'],r['candidate']['chunk_id']) for r in ranked] == sorted(
        [(r['rerank_score'],r['candidate']['chunk_id']) for r in ranked],key=lambda r:(-r[0],r[1]))
    selected = [r for r in ranked if r['included']]
    assert [r['candidate']['chunk_id'] for r in selected] == result['context_chunk_ids']
    assert len(selected) == sum(r['included'] for r in result['candidates']) <= 8
    counts = Counter(r['candidate']['document_id'] for r in selected)
    assert max(counts.values(),default=0) <= 2
    assert result['context_tokens'] == sum(r['candidate']['token_count'] for r in selected) <= 6000
    assert all((r['exclusion_reason'] is None) == r['included'] for r in result['candidates'])
    assert all(r['rerank_score'] is None and not r['included'] for r in result['candidates'] if r['rerank_rank'] is None)
    original_ids = [x['chunk_id'] for x in expected[:len(ranked)]]
    new_ids = [x['candidate']['chunk_id'] for x in ranked]
    return {'status':'passed', 'candidate_count':len(expected), 'ranked_count':len(ranked),
        'selected_chunks':len(selected), 'selected_documents':len(counts), 'context_tokens':result['context_tokens'],
        'ordering_changed':original_ids != new_ids, 'context_chunk_ids':result['context_chunk_ids'],
        'ranks':[{'chunk_id':r['candidate']['chunk_id'],'fused_rank':r['candidate']['rank'],
            'rerank_rank':r['rerank_rank'],'rerank_score':r['rerank_score'],'included':r['included'],
            'exclusion_reason':r['exclusion_reason']} for r in result['candidates']]}


def exchange(client,path,body=None):
    response = client.request('GET' if body is None else 'POST',path,json=body,
        headers={'Idempotency-Key':str(uuid4())} if body is not None else {})
    if response.status_code != 200:
        raise RuntimeError(f'Local acceptance endpoint returned HTTP {response.status_code}.')
    return response.json()


def cloud_check(settings,records):
    assert settings.langsmith_enabled
    recorder=TraceRecorder(settings); summaries=[]
    try:
        for record in records:
            assert record['trace_delivery_status']=='submitted'
            runs=list(recorder.client.list_runs(trace_id=record['trace_id'],limit=6))
            root=next(r for r in runs if str(r.id)==record['trace_id'])
            children=[r for r in runs if str(r.parent_run_id)==record['trace_id']]
            assert root.name=='m07_context_prepare' and root.end_time and not root.error
            assert {r.name for r in children}=={'validate_scope','rerank','select_context','finalize'}
            for run in [root,*children]:
                assert run.end_time and not run.error and not run.inputs and not run.outputs
                metadata=(run.extra or {}).get('metadata',{})
                assert metadata.get('milestone')=='M07'
                encoded=run.model_dump_json()
                for secret in (settings.openai_api_key,settings.pinecone_api_key,settings.langsmith_api_key):
                    if secret:assert secret.get_secret_value() not in encoded
                assert 'HSD17B13' not in encoded and 'FAKE_SECRET' not in encoded
            summaries.append({'trace_id':record['trace_id'],'completed_children':len(children),'safe_metadata_checked':True})
    finally:recorder.close()
    return {'status':'passed','traces':summaries}


def write_report(path,report):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2)+'\n')


def live(snapshot_id,output):
    settings=Settings()
    report={'milestone':'M07','checked_at':datetime.now(timezone.utc).isoformat(),'status':'running','cases':[],
        'limitation':'Small development comparison, not a retrieval benchmark or scientific support assessment.'}
    write_report(output,report)
    try:
        before=cached_vectors_and_ledger(settings)
        records=[]
        with httpx.Client(base_url='http://127.0.0.1:3000',timeout=90,headers={'Origin':'http://127.0.0.1:3000'},follow_redirects=False,trust_env=False) as client:
            cases=[('exact_topic',QUESTIONS[0],PARAMETERS),('paraphrase',QUESTIONS[1],PARAMETERS),
                   ('single_candidate_unchanged',QUESTIONS[0],{**PARAMETERS,'fused_top_k':1})]
            for name,question,parameters in cases:
                search=exchange(client,'/api/hybrid/search',{'snapshot_id':snapshot_id,'question':question,
                    'filters':FilterSpec().model_dump(),'parameters':parameters})
                assert search['usage']['embedding_calls']==0
                result=exchange(client,'/api/contexts',{'search_id':search['id'],'question':question})
                summary=verify_context(result,search)
                for chunk_id in result['context_chunk_ids']:
                    detail=exchange(client,'/api/chunks/'+chunk_id)
                    candidate=next(x['candidate'] for x in result['candidates'] if x['candidate']['chunk_id']==chunk_id)
                    assert detail['chunk']['id']==chunk_id and detail['chunk']['text']==candidate['text']
                    assert detail['source_excerpts']
                    for excerpt in detail['source_excerpts']:
                        start=excerpt['source_start']-excerpt['context_start'];end=excerpt['source_end']-excerpt['context_start']
                        assert excerpt['context_text'][start:end]==excerpt['text']
                cached=exchange(client,'/api/contexts',{'search_id':search['id'],'question':question})
                assert cached['id']==result['id'] and cached['cached'] and cached['candidates']==result['candidates']
                saved=exchange(client,'/api/contexts/'+result['id'])
                assert saved['candidates']==result['candidates']
                summary.update(name=name,context_id=result['id'],search_id=search['id'],trace_id=result['trace_id'],
                    trace_delivery_status=result['trace_delivery_status'],usage=result['usage'],cache_reuse=True,source_excerpts_verified=True)
                report['cases'].append(summary);records.append(result);write_report(output,report)
            assert any(case['ordering_changed'] for case in report['cases'][:2]),'No changed ordering observed; further manual development comparison needed.'
            assert not report['cases'][2]['ordering_changed']
        after=cached_vectors_and_ledger(settings)
        assert before==after,'Acceptance must use the existing query vectors with no embedding calls.'
        report.update(embedding_ledger_before=before,embedding_ledger_after=after,new_embedding_calls=0)
        write_report(output,report)
        report['live_trace_readback']=cloud_check(settings,records)
        report['status']='passed';write_report(output,report)
        print(json.dumps({'status':'passed','report':str(output),'cases':len(report['cases'])}))
    except Exception:
        report['status']='failed';report['safe_error']='Acceptance stopped; existing case evidence retained. Do not treat partial report as passed.'
        write_report(output,report)
        raise SystemExit('M07 live acceptance failed; inspect the sanitized report and local status.') from None


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true');parser.add_argument('--snapshot',type=UUID)
    parser.add_argument('--output',type=Path,default=ROOT/'.local/m07-smoke.json')
    args=parser.parse_args()
    if not args.live or not args.snapshot:parser.error('--live and an existing --snapshot UUID are required')
    live(str(args.snapshot),args.output)
