import {SECRET,UUID} from './retrieval-validation.ts';
import {normalizeQuestion} from './retrieval.ts';
import {validateFilters} from './hybrid-validation.ts';
import {validateDraft} from './evidence-draft-validation.ts';
import {validateAssessment} from './registry-validation.ts';
import {validateGraphResult,assertGraphBinding} from './graph-validation.ts';
import {RUN_STATUSES,ENRICHED_RUN_STAGES,runStages,RUN_ERRORS,RUN_WARNINGS,RUN_LIMITATIONS,RUN_SKIPS,RUN_EVENT_TYPES,runSourceWithdrawn,terminalRun} from './run-types.ts';
import {assertExternalBinding,ENRICHED_PROFILE,PAPER_PROFILE,RUN_PROFILES,validateExternalContext,validateExternalScope} from './external-context.ts';
import type {RunRequest,RunView,RunEnvelope,RunUsage,RunEvidence,RunOverlap,RunEvent} from './run-types';
import type {Assessment,SnapshotDetail} from './registry-types';
type Check=(v:unknown)=>any;
function fail():never {throw Error('The evidence review response does not match its closed, pinned contract.');}
const shape=(required:Record<string,Check>,optional:Record<string,Check>={}):Check=>v=>{
 if(!v||typeof v!=='object'||Array.isArray(v))return fail();
 const x=v as Record<string,unknown>,allowed={...required,...optional};
 if(Object.keys(required).some(k=>!Object.hasOwn(x,k))||Object.keys(x).some(k=>!Object.hasOwn(allowed,k)))fail();
 return Object.fromEntries(Object.entries(allowed).filter(([k])=>Object.hasOwn(x,k)).map(([k,c])=>[k,c(x[k])]));
};
const str=(max=300,min=0):Check=>v=>typeof v==='string'&&Array.from(v).length<=max&&v.trim().length>=min&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(v)&&!SECRET.test(v)?v:fail();
const one=(xs:readonly unknown[]):Check=>v=>xs.includes(v)?v:fail();
const num=(max=Number.MAX_SAFE_INTEGER,min=0,integer=true):Check=>v=>typeof v==='number'&&Number.isFinite(v)&&v>=min&&v<=max&&(!integer||Number.isSafeInteger(v))?v:fail();
const arr=(c:Check,max:number):Check=>v=>Array.isArray(v)&&v.length<=max?v.map(c):fail();
const nil=(c:Check):Check=>v=>v===null?null:c(v);
const bool=one([true,false]),id:Check=v=>typeof v==='string'&&UUID.test(v)&&v===v.toLowerCase()?v:fail();
const hash:Check=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v)?v:fail();
const date:Check=v=>typeof v==='string'&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(v)&&Number.isFinite(Date.parse(v))?v:fail();
const distinct=(xs:unknown[])=>{if(new Set(xs).size!==xs.length)fail();};
const stage=one(ENRICHED_RUN_STAGES),status=one(RUN_STATUSES),answer=one(['pending','supported','partial','insufficient']);
const warning=shape({code:one(RUN_WARNINGS),message:str(300,1),stage:nil(stage)});
export function validateRunUsage(v:unknown):RunUsage{
 const x:RunUsage=shape({generation_calls:num(5),repair_count:num(1),embedding_calls:num(1),rerank_calls:num(1),graph_queries:num(3),new_estimated_usd:num(Number.MAX_VALUE,0,false),reused_estimated_usd:num(Number.MAX_VALUE,0,false),reserved_usd:num(Number.MAX_VALUE,0,false),uncertain_usd:num(Number.MAX_VALUE,0,false),cost_status:one(['partial','unknown']),uncertain:bool})(v);
 if(x.uncertain_usd>0&&!x.uncertain||x.new_estimated_usd+x.reserved_usd>.25+1e-9)fail();return x;
}
export function validateRunRequest(v:unknown):RunRequest{
 const x=shape({question:str(2000,1),corpus_snapshot_id:id,filters:validateFilters,include_open_targets:bool,profile_id:one(RUN_PROFILES)},{external_scope:nil(validateExternalScope)})(v);
 if(!normalizeQuestion(x.question))fail();
 if(x.include_open_targets?(x.profile_id!==ENRICHED_PROFILE||!x.external_scope):(x.profile_id!==PAPER_PROFILE||x.external_scope!=null))fail();
 return x;
}
export function validateRunEnvelope(v:unknown,httpStatus?:number):RunEnvelope{const x:RunEnvelope=shape({run_id:id,status,reused:bool,status_url:str(150),events_url:str(150),evidence_url:str(150),overlap_url:str(150)})(v);for(const [key,suffix] of [['status_url',''],['events_url','/events'],['evidence_url','/evidence'],['overlap_url','/overlap']] as const)if(x[key]!==`/api/v1/runs/${x.run_id}${suffix}`)fail();if(!x.reused&&x.status!=='queued'||httpStatus!==undefined&&(httpStatus!==(terminalRun(x.status)?200:202)||httpStatus===200&&!x.reused))fail();return x;}
export function validateRun(v:unknown,expectedId?:string):RunView{
 const x:RunView=shape({run_id:id,schema_version:one(['m11-run-v1']),status,answer_status:answer,created_at:date,execution_started_at:nil(date),finished_at:nil(date),deadline_at:nil(date),execution_ms:num(120000),remaining_ms:num(120000),queued_ms:num(2147483647),cancel_requested_at:nil(date),profile_id:one(RUN_PROFILES),configuration_hash:hash,query_hash:hash,corpus_snapshot_id:id,evidence_registry_snapshot_id:id,registry_revision:num(),filter_hash:hash,search_id:nil(id),context_id:nil(id),draft_id:nil(id),assessment_id:nil(id),graph_result_ids:arr(id,3),draft_url:nil(str(150)),evidence_url:str(150),overlap_url:str(150),progress:shape({current_stages:arr(stage,2),completed_stages:arr(stage,18),stage_count:one([17,18]),last_event_seq:num(500)}),warnings:arr(warning,32),limitations:arr(one(RUN_LIMITATIONS),32),usage:validateRunUsage,resume_allowed:bool,resume_count:num(2),error:nil(shape({code:one(RUN_ERRORS),retryable:bool})),trace:shape({id,delivery_status:one(['disabled','pending','submitted','failed'])})},{external_context:nil(validateExternalContext)})(v);
 assertExternalBinding(x.external_context,x.run_id,x.profile_id);
 const stages=runStages(x.profile_id);
 if(stages.length!==x.progress.stage_count||[...x.progress.current_stages,...x.progress.completed_stages].some(stage=>!stages.some(allowed=>allowed===stage)))fail();
 if(expectedId&&x.run_id!==expectedId||terminalRun(x.status)!==(x.finished_at!==null)||x.draft_url!==(x.draft_id?`/api/v1/evidence-drafts/${x.draft_id}`:null)||x.evidence_url!==`/api/v1/runs/${x.run_id}/evidence`||x.overlap_url!==`/api/v1/runs/${x.run_id}/overlap`)fail();
 for(const xs of [x.graph_result_ids,x.limitations,x.progress.current_stages,x.progress.completed_stages])distinct(xs);
 if(x.progress.current_stages.some(s=>x.progress.completed_stages.includes(s))||x.progress.current_stages.length===2&&!x.progress.current_stages.every(s=>['retrieve_dense','retrieve_lexical'].includes(s)))fail();
 if(x.resume_allowed&&(x.status!=='interrupted'||x.usage.uncertain||x.usage.uncertain_usd>0||x.remaining_ms===0||x.resume_count>=2||x.deadline_at===null||x.error?.code==='PROVIDER_OUTCOME_UNKNOWN'))fail();
 if((x.execution_started_at===null)!==(x.deadline_at===null))fail();
 const created=Date.parse(x.created_at),started=x.execution_started_at===null?null:Date.parse(x.execution_started_at);
 if(started!==null&&(started<created||Date.parse(x.deadline_at!)-started!==120000))fail();
 if(x.finished_at!==null&&Date.parse(x.finished_at)<(started??created)||x.cancel_requested_at!==null&&Date.parse(x.cancel_requested_at)<created)fail();
 if(['completed','insufficient','degraded'].includes(x.status)&&started===null)fail();
 if(['completed','degraded'].includes(x.status)&&!['supported','partial'].includes(x.answer_status)||x.status==='insufficient'&&x.answer_status!=='insufficient'||x.status==='failed'&&x.error===null)fail();
 if(x.error&&!['failed','cancelled','interrupted'].includes(x.status)||x.error?.code==='PROVIDER_OUTCOME_UNKNOWN'&&(x.error.retryable||!x.usage.uncertain))fail();
 return x;
}
function bindAssessment(a:Assessment,r:RunView){if(a.id!==r.assessment_id||a.basis!=='original_draft'||a.draft_id!==r.draft_id||a.context_id!==r.context_id||a.snapshot_id!==r.corpus_snapshot_id||a.evidence_registry_snapshot_id!==r.evidence_registry_snapshot_id||a.registry_revision!==r.registry_revision)fail();}
export function validateRunEvidence(v:unknown,r:RunView):RunEvidence{
 const x:RunEvidence=shape({run_id:id,status,answer_status:answer,input:shape({question:str(2000,1),normalized_question:str(2000,1),filters:validateFilters,corpus_snapshot_id:id}),draft:nil(validateDraft),assessment:nil(validateAssessment),availability:one(['pending','available','empty','unavailable']),unavailable_reason:nil(one(RUN_ERRORS))},{external_context:nil(validateExternalContext)})(v);
 assertExternalBinding(x.external_context,x.run_id,r.profile_id);
 if(x.external_context&&runSourceWithdrawn(x.unavailable_reason))fail();
 if(r.external_context&&x.external_context&&JSON.stringify(r.external_context)!==JSON.stringify(x.external_context))fail();
 if(x.run_id!==r.run_id||x.status!==r.status||x.answer_status!==r.answer_status||x.input.corpus_snapshot_id!==r.corpus_snapshot_id||normalizeQuestion(x.input.question)!==x.input.normalized_question)fail();
 if(x.assessment)bindAssessment(x.assessment,r);
 if(x.availability==='available'){
  const d=x.draft;if(!d||!x.assessment||!terminalRun(r.status)||['failed','cancelled'].includes(r.status)||x.unavailable_reason!==null)fail();
  if(d.status!=='completed'||d.id!==r.draft_id||d.context_id!==r.context_id||d.search_id!==r.search_id||d.snapshot_id!==r.corpus_snapshot_id||d.query_hash!==r.query_hash||d.answer_status!==r.answer_status||d.revision>2||d.claims.some(c=>c.revision>2)||d.citations.some(c=>c.claim_revision>2))fail();
 }else if(x.draft!==null)fail();
 if(x.availability==='pending'&&(terminalRun(r.status)||x.assessment!==null||x.unavailable_reason!==null)||x.availability==='empty'&&(r.status!=='insufficient'||x.assessment!==null||x.unavailable_reason!==null))fail();
 return x;
}
export function validateRunOverlap(v:unknown,r:RunView,a?:Assessment|null,d?:SnapshotDetail):RunOverlap{
 const x:RunOverlap=shape({run_id:id,assessment_id:nil(id),evidence_registry_snapshot_id:id,coverage:one(['pending','not_assessable','bounded_subset','available','unavailable']),status:one(['pending','ready','stale','unavailable','truncated','not_assessed']),results:arr(validateGraphResult,3),warnings:arr(warning,32)})(v);
 if(x.run_id!==r.run_id||x.assessment_id!==r.assessment_id||x.evidence_registry_snapshot_id!==r.evidence_registry_snapshot_id)fail();distinct(x.results.map(z=>z.id));distinct(x.results.map(z=>z.template));
 for(const g of x.results){if(!r.graph_result_ids.includes(g.id)||g.assessment_id!==r.assessment_id||g.evidence_registry_snapshot_id!==r.evidence_registry_snapshot_id||g.registry_revision!==r.registry_revision||!a||!d)fail();bindAssessment(a,r);if(g.dataset_id!==a.dataset_id)fail();assertGraphBinding(g,a,d);}
 const unavailable=x.coverage==='unavailable'&&x.status==='unavailable',sourceUnavailable=x.warnings.some(w=>w.code==='SOURCE_VERIFICATION_UNAVAILABLE');
 if(sourceUnavailable){if(!unavailable||x.results.length)fail();}
 else if(x.results.length!==r.graph_result_ids.length||r.graph_result_ids.some(id=>!x.results.some(g=>g.id===id)))fail();
 // Coverage describes selection breadth separately from the recorded query execution state.
 switch(x.status){
  case 'pending':if(x.coverage!=='pending'||x.results.length)fail();break;
  case 'not_assessed':if(x.coverage!=='not_assessable'||x.results.length)fail();break;
  case 'unavailable':if(x.coverage!=='unavailable'||!sourceUnavailable&&!x.warnings.some(w=>w.code==='GRAPH_UNAVAILABLE'))fail();break;
  case 'ready':if(!['available','bounded_subset'].includes(x.coverage)||!x.results.length||x.results.some(g=>g.state!=='ready'||g.truncated))fail();break;
  case 'stale':if(x.coverage!=='bounded_subset'||!x.results.some(g=>g.state==='stale')||x.results.some(g=>g.truncated||!['ready','stale'].includes(g.state)))fail();break;
  case 'truncated':if(x.coverage!=='bounded_subset'||!x.results.some(g=>g.truncated)||x.results.some(g=>!['ready','stale','truncated'].includes(g.state)))fail();break;
 }
 return x;
}
export function validateRunEvent(v:unknown,runId:string,sseId?:string):RunEvent{
 if(new TextEncoder().encode(JSON.stringify(v)).length>4096)fail();
 const x:RunEvent=shape({run_id:id,seq:num(500,1),type:one(RUN_EVENT_TYPES),occurred_at:date,status,stage:nil(stage),stage_status:nil(one(['pending','running','succeeded','skipped','failed','cancelled'])),code:nil(one([...RUN_ERRORS,...RUN_WARNINGS,...RUN_SKIPS])),summary:str(300),usage:nil(validateRunUsage)})(v);
 if(x.run_id!==runId||sseId!==undefined&&String(x.seq)!==sseId||x.type==='completed'&&!['completed','insufficient','degraded'].includes(x.status)||x.type==='failed'&&x.status!=='failed'||x.type==='cancelled'&&x.status!=='cancelled'||x.type==='stage_started'&&(x.stage===null||x.stage_status!=='running')||x.type==='stage_completed'&&(x.stage===null||!['succeeded','skipped'].includes(x.stage_status??'')))fail();return x;
}

/** Python json.dumps(sort_keys=True,separators=(',',':')) parity for the pinned M06 filters. */
function canonicalPin(v:unknown):string {const json=Array.isArray(v)?`[${v.map(canonicalPin).join(',')}]`:v&&typeof v==='object'?`{${Object.entries(v).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([k,x])=>`${JSON.stringify(k)}:${canonicalPin(x)}`).join(',')}}`:JSON.stringify(v);return json.replace(/[\u007f-\uffff]/g,c=>`\\u${c.charCodeAt(0).toString(16).padStart(4,'0')}`);}
export async function assertRunInputHashes(e:RunEvidence,r:RunView){
 const sha=async(text:string)=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,'0')).join('');
 const [question,filters]=await Promise.all([sha(e.input.normalized_question),sha(canonicalPin(e.input.filters))]);if(question!==r.query_hash||filters!==r.filter_hash)fail();
}
