"""Safe, reference-only projections of authoritative workflow rows."""
from datetime import datetime,timezone
from uuid import NAMESPACE_URL,uuid5

from app.external_context.store import read_context
from .graph import stages_for

TERMINAL={'completed','insufficient','degraded','failed','cancelled'}
ERRORS={'INVALID_REQUEST','REQUEST_TOO_LARGE','NOT_FOUND','ENRICHMENT_NOT_ENABLED','PROFILE_UNAVAILABLE','CONFIGURATION_MISMATCH','IDEMPOTENCY_CONFLICT','SNAPSHOT_NOT_READY','SNAPSHOT_REVOKED','FILTER_SCOPE_MISMATCH','SOURCE_UNAVAILABLE','REGISTRY_SOURCE_UNAVAILABLE','CHECKPOINT_UNAVAILABLE','RUN_CONCURRENCY_LIMIT','RUN_BUDGET_EXCEEDED','DAILY_BUDGET_EXCEEDED','RUN_NOT_RESUMABLE','RUN_DEADLINE_EXCEEDED','PROVIDER_OUTCOME_UNKNOWN','PROVIDER_UNAVAILABLE','PROVIDER_RESPONSE_INVALID','RETRIEVAL_FAILED','VERIFICATION_FAILED','WORKER_OWNERSHIP_LOST','EVENT_CURSOR_INVALID','INTERNAL_ERROR'}


def _iso(value):
    return value.astimezone(timezone.utc).isoformat() if value else None


def run_view(service, identity):
    row=service.get(identity);workspace=service.settings.workspace_id;now=datetime.now(timezone.utc)
    with service.store.connect() as c:
        external=read_context(c,row,service)
        attempts=c.execute('SELECT * FROM review_stage_attempts WHERE workspace_id=%s AND run_id=%s',(workspace,identity)).fetchall()
        stages=c.execute('SELECT stage,payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND revision=1',(workspace,identity)).fetchall()
        budgets=c.execute('SELECT b.*,j.state AS journal_state FROM review_call_budgets b LEFT JOIN review_call_journal j ON j.workspace_id=b.workspace_id AND j.run_id=b.run_id AND j.operation=b.operation AND j.revision=b.revision WHERE b.workspace_id=%s AND b.run_id=%s',(workspace,identity)).fetchall()
        envelope=c.execute('SELECT remaining_usd FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s',(workspace,identity)).fetchone()
        owned=c.execute('SELECT d.id,p.assessment_id FROM evidence_drafts d LEFT JOIN registry_draft_pins p ON p.workspace_id=d.workspace_id AND p.draft_id=d.id WHERE d.workspace_id=%s AND d.workflow_run_id=%s',(workspace,identity)).fetchone()
        event_rows=c.execute('SELECT sequence,code FROM review_events WHERE workspace_id=%s AND run_id=%s ORDER BY sequence',(workspace,identity)).fetchall()
        seq=event_rows[-1]['sequence'] if event_rows else 0
    by_stage={item['stage']:item['payload'] for item in stages}
    topology=stages_for(row['profile']['id'])
    completed=[stage for stage in topology if any(a['stage']==stage and a['completed_at'] is not None for a in attempts)]
    current=[stage for stage in topology if row['status']=='running' and any(a['stage']==stage and a['active'] and a['completed_at'] is None for a in attempts)]
    if len(current)>2 or len(current)==2 and set(current)!={'retrieve_dense','retrieve_lexical'}:
        current=[]
    overlap=by_stage.get('check_overlap',{})
    warnings=list(overlap.get('warnings',[]));limitations=[]
    for warning in warnings:
        if warning.get('code') in {'GRAPH_NOT_ASSESSABLE','GRAPH_UNAVAILABLE','GRAPH_STALE','GRAPH_TRUNCATED','GRAPH_BOUNDED_SUBSET'}:
            limitations.append(warning['code'])
    rerank=by_stage.get('rerank',{})
    if rerank.get('mode')=='fused_fallback':
        warnings.append({'code':'RERANK_FALLBACK','message':'Reranking was unavailable; the original fused order is shown.','stage':'rerank'})
    extraction=by_stage.get('extract_evidence')
    if extraction is not None and not extraction.get('records'):
        warnings.append({'code':'NO_ACCEPTED_EVIDENCE','message':'No usable evidence was extracted from the selected context.','stage':'extract_evidence'})
    if row['status'] in ('completed','degraded') and row['answer_status']=='partial':
        warnings.append({'code':'PARTIAL_SUPPORT','message':'Only part of the proposed answer was supported.','stage':'verify_citations'})
    codes={event['code'] for event in event_rows if event['code']}
    for code,message,stage in [('EMPTY_SCOPE','No sources match the selected scope.','validate_scope'),
                               ('NO_RETRIEVAL_RESULTS','No passages matched the selected scope.','fuse'),
                               ('NO_SELECTED_CONTEXT','No passages were selected for context.','select_context'),
                               ('REPAIR_BUDGET_UNAVAILABLE','The bounded repair could not be admitted.','repair')]:
        if code in codes and not any(w['code']==code for w in warnings):
            warnings.append({'code':code,'message':message,'stage':stage})
    if 'REPAIR_BUDGET_UNAVAILABLE' in codes:limitations.append('REPAIR_BUDGET_UNAVAILABLE')
    limitations.extend(['PRICE_INCOMPLETE','MACHINE_REVIEW_ONLY'])
    actual=sum(float(b['actual_usd'] or 0) for b in budgets)
    held=sum(float(b['reserved_usd']) for b in budgets if b['actual_usd'] is None)
    uncertain=sum(float(b['reserved_usd']) for b in budgets if b['actual_usd'] is None and (b['journal_state']=='submitted' or row['status'] in TERMINAL and b['journal_state']=='received'))
    has_unknown=any(b['journal_state']=='submitted' for b in budgets)
    reused=0.
    dense=by_stage.get('retrieve_dense',{})
    if dense.get('cached'): reused+=float(dense.get('usage',{}).get('estimated_embedding_usd',0))
    if rerank.get('cached'): reused+=float(rerank.get('usage',{}).get('estimated_rerank_usd',0))
    graph_ids=overlap.get('results',[])
    usage={'generation_calls':sum(b['operation'] in {'extract','draft','support','repair','recheck'} for b in budgets),
           'repair_count':sum(b['operation']=='repair' for b in budgets),'embedding_calls':sum(b['operation']=='embedding' for b in budgets),
           'rerank_calls':sum(b['operation']=='rerank' for b in budgets),'graph_queries':len(graph_ids),
           'new_estimated_usd':actual,'reused_estimated_usd':reused,'reserved_usd':float(envelope['remaining_usd'])+held if envelope else held,
           'uncertain_usd':uncertain,'cost_status':'partial','uncertain':bool(has_unknown or uncertain)}
    started=row['execution_started_at'];deadline=row['deadline_at'];finished=row['finished_at']
    execution=int(row['execution_ms'])
    if row['status']=='running' and row['owner_started_at']:
        execution+=max(0,int((now-row['owner_started_at']).total_seconds()*1000))
    queued=max(0,int(((started or now)-row['created_at']).total_seconds()*1000))
    remaining=max(0,min(120000,int((deadline-now).total_seconds()*1000))) if deadline and row['status'] not in TERMINAL else 0 if deadline else 120000
    error_code=row['error_code'];error_code=error_code if error_code in ERRORS else 'INTERNAL_ERROR' if error_code else None
    draft_id=str(owned['id']) if owned else None;assessment_id=str(owned['assessment_id']) if owned and owned['assessment_id'] else None
    run_id=str(row['id'])
    return {'run_id':run_id,'schema_version':'m11-run-v1','status':row['status'],'answer_status':row['answer_status'],
            'created_at':_iso(row['created_at']),'execution_started_at':_iso(started),'finished_at':_iso(finished),'deadline_at':_iso(deadline),
            'execution_ms':min(120000,execution),'remaining_ms':remaining,'queued_ms':min(2147483647,queued),'cancel_requested_at':_iso(row['cancel_requested_at']),
            'profile_id':row['profile']['id'],'external_context':external,'configuration_hash':row['configuration_hash'],'query_hash':row['input']['query_hash'],
            'corpus_snapshot_id':str(row['corpus_snapshot_id']),'evidence_registry_snapshot_id':str(row['registry_snapshot_id']),
            'registry_revision':row['registry_revision'],'filter_hash':row['input']['filter_hash'],
            'search_id':by_stage.get('fuse',{}).get('search_id'),'context_id':by_stage.get('select_context',{}).get('context_id'),
            'draft_id':draft_id,'assessment_id':assessment_id,'graph_result_ids':graph_ids,'draft_url':f'/api/v1/evidence-drafts/{draft_id}' if draft_id else None,
            'evidence_url':f'/api/v1/runs/{run_id}/evidence','overlap_url':f'/api/v1/runs/{run_id}/overlap',
            'progress':{'current_stages':current,'completed_stages':completed,'stage_count':len(topology),'last_event_seq':seq},
            'warnings':warnings[:32],'limitations':list(dict.fromkeys(limitations))[:32], 'usage':usage,
            'resume_allowed':row['status']=='interrupted' and not row['cancel_requested_at'] and not has_unknown and remaining>0 and row['resume_count']<2,
            'resume_count':row['resume_count'],'error':{'code':error_code,'retryable':False} if error_code else None,
            'trace':{'id':str(row['trace_id'] or uuid5(NAMESPACE_URL,f'{workspace}:review-trace:{run_id}')),'delivery_status':row['trace_delivery_status']}}


def evidence_view(service, identity, evidence, registry):
    from app.retrieval.providers import RetrievalError
    row=service.get(identity);view=run_view(service,identity)
    payload={'external_context':view['external_context'],'run_id':view['run_id'],'status':view['status'],'answer_status':view['answer_status'],
             'input':{'question':row['input']['question'],'normalized_question':row['input']['normalized_question'],
                      'filters':row['input']['filters'],'corpus_snapshot_id':str(row['corpus_snapshot_id'])},
             'draft':None,'assessment':None,'availability':'pending','unavailable_reason':None}
    if row.get('metadata_stale_at'):
        return {**payload,'availability':'unavailable','unavailable_reason':'SNAPSHOT_REVOKED','external_context':None}
    if row['status'] not in TERMINAL:
        return payload
    if row['status'] in ('failed','cancelled'):
        payload.update(availability='unavailable',unavailable_reason=view['error']['code'] if view['error'] else None)
        if payload['unavailable_reason'] in ('SOURCE_UNAVAILABLE','REGISTRY_SOURCE_UNAVAILABLE','SNAPSHOT_REVOKED'):
            payload['external_context']=None
        return payload
    if not view['draft_id']:
        payload['availability']='empty' if row['status']=='insufficient' else 'unavailable'
        return payload
    try:
        draft=evidence.get(view['draft_id'])
        assessment=registry.get_assessment(view['assessment_id'])
        if (draft['status']!='completed' or draft['id']!=view['draft_id'] or draft['context_id']!=view['context_id']
                or draft['search_id']!=view['search_id'] or draft['snapshot_id']!=view['corpus_snapshot_id']
                or draft['query_hash']!=view['query_hash'] or draft['answer_status']!=view['answer_status']
                or assessment['basis']!='original_draft' or assessment['draft_id']!=draft['id']
                or assessment['context_id']!=draft['context_id'] or assessment['snapshot_id']!=draft['snapshot_id']
                or assessment['evidence_registry_snapshot_id']!=view['evidence_registry_snapshot_id']
                or assessment['registry_revision']!=view['registry_revision']):
            raise ValueError()
        payload.update(draft=draft,assessment=assessment,availability='available')
    except (RetrievalError,ValueError,KeyError,TypeError):
        payload.update(availability='unavailable',unavailable_reason='SOURCE_UNAVAILABLE',external_context=None)
    return payload


def overlap_view(service, identity, evidence, registry, graph):
    from app.retrieval.providers import RetrievalError
    row=service.get(identity);view=run_view(service,identity)
    output={'run_id':view['run_id'],'assessment_id':view['assessment_id'],'evidence_registry_snapshot_id':view['evidence_registry_snapshot_id'],
            'coverage':'pending','status':'pending','results':[],'warnings':[]}
    if row.get('metadata_stale_at'):
        return {**output, 'coverage':'unavailable','status':'unavailable',
                'warnings':[{'code':'SOURCE_VERIFICATION_UNAVAILABLE','message':'A source metadata revision changed.','stage':'check_overlap'}]}
    with service.store.connect() as c:
        stage=c.execute("SELECT payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage='check_overlap' AND revision=1",(service.settings.workspace_id,identity)).fetchone()
    if not stage:
        if row['status']=='insufficient': output.update(coverage='not_assessable',status='not_assessed')
        elif row['status'] in ('failed','cancelled'): output.update(coverage='unavailable',status='unavailable')
        return output
    saved=stage['payload']
    try:
        if view['assessment_id']!=saved['assessment_id'] or view['evidence_registry_snapshot_id']!=saved['evidence_registry_snapshot_id']:
            raise ValueError()
        assessment=registry.get_assessment(view['assessment_id'])
        if assessment['basis']!='original_draft' or assessment['registry_revision']!=view['registry_revision']:
            raise ValueError()
        results=[graph.result(identity) for identity in saved['results']]
        if any(result['assessment_id']!=view['assessment_id'] or result['evidence_registry_snapshot_id']!=view['evidence_registry_snapshot_id'] or result['registry_revision']!=view['registry_revision'] for result in results):
            raise ValueError()
        output.update(coverage=saved['coverage'],status=saved['status'],results=results,warnings=saved['warnings'])
    except (RetrievalError,ValueError,KeyError,TypeError):
        output.update(coverage='unavailable',status='unavailable',results=[],warnings=[{'code':'SOURCE_VERIFICATION_UNAVAILABLE','message':'Saved graph sources cannot currently be verified.','stage':'check_overlap'}])
    return output
