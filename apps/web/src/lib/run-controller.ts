import {UUID} from './retrieval-validation.ts';
import {RUN_ERRORS,runStages,terminalRun} from './run-types.ts';
import {validateRunRequest,validateRunEnvelope,validateRun,validateRunEvidence,validateRunOverlap,validateRunEvent,assertRunInputHashes} from './run-validation.ts';
import {validateSnapshotDetail} from './registry-validation.ts';
import type {RunView,RunEvidence,RunOverlap,RunEvent,RunRequest} from './run-types';

type RequestJson=(path:string,init?:RequestInit)=>Promise<unknown>;
/** Preserve a typed, safe admission rejection; network/proxy ambiguity stays distinct. */
export async function runJson(path:string,init?:RequestInit):Promise<unknown>{
 const response=await fetch(path,{...init,cache:'no-store',signal:init?.signal??AbortSignal.timeout(15000)});const value=await response.json();
 if(!response.ok){const safe=value&&typeof value==='object'&&RUN_ERRORS.includes(value.code)&&typeof value.message==='string'&&value.message.length<=500;throw Object.assign(new Error(safe?value.message:'The saved review request could not be confirmed.'),{status:response.status,code:safe?value.code:'BACKEND_UNAVAILABLE'});}return value;
}
export type RunStorage=Pick<Storage,'getItem'|'setItem'>;
export function runStorage():RunStorage {try{if(typeof window!=='undefined')return window.sessionStorage;}catch{}return {getItem:()=>{throw Error('Session storage unavailable.');},setItem:()=>{throw Error('Session storage unavailable.');}};}
const canonical=(v:unknown):string=>Array.isArray(v)?`[${v.map(canonical).join(',')}]`:v&&typeof v==='object'?`{${Object.entries(v).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>`${JSON.stringify(k)}:${canonical(x)}`).join(',')}}`:JSON.stringify(v);
async function digest(v:string){const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(v));return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');}
const CREATE_INDEX='m11:create:index';
// Include extraction changes without changing the citation verification policy.
const GENERATION_POLICY='m08-v5-exact-extraction';
type SavedCreation={hash:string;key:string;id?:string;rejected?:boolean;generationPolicy?:string};
export type AdmissionState={busy:boolean;ambiguous:boolean;hasUnconfirmed:boolean;runId:string|null;error:string};
export const emptyAdmission=():AdmissionState=>({busy:false,ambiguous:false,hasUnconfirmed:false,runId:null,error:''});
/** Only request identities, policy and admission status persist; question/source text stays in memory. */
export function createRunAdmission({request,onChange,storage=runStorage()}:{request:RequestJson;onChange:(state:AdmissionState)=>void;storage?:RunStorage}){
 let active=true,state=emptyAdmission(),frozen:RunRequest|null=null,ctrl:AbortController|null=null,scopeRevision=0;
 const publish=(patch:Partial<AdmissionState>)=>{if(active){state={...state,...patch};onChange(state);}};
 function entries():SavedCreation[]{const raw=JSON.parse(storage.getItem(CREATE_INDEX)??'[]');if(!Array.isArray(raw)||raw.some(v=>!v||typeof v.hash!=='string'||!/^[a-f0-9]{64}$/.test(v.hash)||!UUID.test(v.key)||v.id!==undefined&&!UUID.test(v.id)))throw Error('Review session storage is invalid.');return raw;}
 try{const all=entries();publish({hasUnconfirmed:all.some(v=>!v.id&&!v.rejected),runId:all.at(-1)?.id??null});}catch{}
 async function submit(input:unknown,forceNew=false){
  if(!active||state.busy)return;const revision=scopeRevision;publish({busy:true,error:'',runId:null});
  let sent=false,all:SavedCreation[]=[],saved:SavedCreation|undefined;
  try{
   const payload=structuredClone(validateRunRequest(input));
   const hash=await digest(canonical(payload));if(!active)return;
   all=entries();saved=all.findLast(v=>v.hash===hash);
   if(saved?.id&&!forceNew&&saved.generationPolicy===GENERATION_POLICY){if(revision===scopeRevision)publish({runId:saved.id,ambiguous:false});return;}
   // Every egress path must recover the same unresolved identity; rejected entries are not an exception.
   if(all.some(v=>v!==saved&&!v.id&&!v.rejected))throw Error('An unconfirmed review request exists. Re-enter its original question, snapshot, filters and external scope before starting another review.');
   if(revision!==scopeRevision)return;
   frozen=payload;
   // Older uncertain requests must recover their original key and policy before a later explicit upgrade.
   if(!saved||saved.id){saved={hash,key:crypto.randomUUID(),generationPolicy:GENERATION_POLICY};all.push(saved);}
   // Every attempt must be durably unconfirmed before egress, including retries of rejected admissions.
   saved.rejected=false;
   // Admission cannot be sent without a durable key. A quota failure leaves no ambiguous POST.
   try{storage.setItem(CREATE_INDEX,JSON.stringify(all));}catch{throw Error('Browser session storage is required to preserve this review request safely.');}
   ctrl=new AbortController();const operation=ctrl;sent=true;
   const wire=validateRunEnvelope(await request('/api/runs',{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':saved.key},body:JSON.stringify(payload),signal:AbortSignal.any([operation.signal,AbortSignal.timeout(15000)])}));
   // Save accepted identity even if a local display unmounted during the response.
   saved.id=wire.run_id;saved.rejected=false;try{storage.setItem(CREATE_INDEX,JSON.stringify(all));}catch{}
   if(active&&ctrl===operation&&!operation.signal.aborted)publish({runId:revision===scopeRevision?wire.run_id:null,ambiguous:false,hasUnconfirmed:all.some(v=>!v.id&&!v.rejected)});
  }catch(cause){
   // A server failure can follow a committed admission; every 5xx must retain the original recovery identity.
   const rejection=cause as {status?:number;code?:any};const definitive=sent&&[404,409,413,422,429].includes(rejection?.status??0)&&RUN_ERRORS.includes(rejection?.code)&&rejection?.code!=='IDEMPOTENCY_CONFLICT';
   if(definitive&&saved){saved.rejected=true;try{storage.setItem(CREATE_INDEX,JSON.stringify(all));}catch{}}
   const ambiguous=sent&&!definitive;
   const changed=revision!==scopeRevision;
   if(changed&&!ambiguous)frozen=null;
   const message=cause instanceof Error?cause.message:'Check the review question and source scope.';
   const error=ambiguous?'The admission response was not confirmed. Retry the same saved request to check it with its original key.':changed?'':message;
   publish({ambiguous,hasUnconfirmed:ambiguous||all.some(v=>!v.id&&!v.rejected),error});
  }
  finally{publish({busy:false});}
 }
 return {submit,scopeChanged(){scopeRevision++;if(!state.busy&&!state.ambiguous)frozen=null;publish({runId:null,...(state.ambiguous?{}:{error:''})});},newReview:(input:unknown)=>submit(input,true),retry:()=>frozen?submit(frozen):Promise.resolve(),dispose(){active=false;ctrl?.abort();}};
}

export type RunState={run:RunView|null;evidence:RunEvidence|null;overlap:RunOverlap|null;events:RunEvent[];loading:boolean;mutating:'cancel'|'resume'|null;connection:'connecting'|'live'|'polling'|'paused'|'stopped';error:string;connectionWarning:string;mutationWarning:string};
export const emptyRunState=():RunState=>({run:null,evidence:null,overlap:null,events:[],loading:false,mutating:null,connection:'connecting',error:'',connectionWarning:'',mutationWarning:''});
export type RunStreamOptions={url:string;signal:AbortSignal;onEvent:(event:RunEvent)=>void;onError:()=>void;runId:string};
/** Incremental bounded SSE parsing. No generated scientific content is ever accepted here. */
export async function readRunEvents({url,signal,onEvent,onError,runId}:RunStreamOptions){
 let reader:ReadableStreamDefaultReader<Uint8Array>|undefined;
 try{
  const response=await fetch(url,{signal,cache:'no-store',headers:{Accept:'text/event-stream'}});
  if(!response.ok||!/^text\/event-stream(?:;|$)/i.test(response.headers.get('content-type')??'')||!response.body)throw Error();
  reader=response.body.getReader();const decoder=new TextDecoder('utf-8',{fatal:true});let pending='';
  const abort=()=>{void reader?.cancel().catch(()=>{});};signal.addEventListener('abort',abort,{once:true});
  try{while(!signal.aborted){const part=await reader.read();if(part.done)break;pending+=decoder.decode(part.value,{stream:true});pending=pending.replace(/\r\n/g,'\n');let boundary:number;
   while((boundary=pending.indexOf('\n\n'))>=0){const frame=pending.slice(0,boundary);pending=pending.slice(boundary+2);if(new TextEncoder().encode(frame).length>4608)throw Error();let id:string|undefined,type:string|undefined,data:string|undefined;for(const line of frame.split('\n')){if(!line||line.startsWith(':'))continue;const match=/^(id|event|data): ?(.*)$/.exec(line);if(!match)throw Error();if(match[1]==='id'){if(id!==undefined)throw Error();id=match[2];}else if(match[1]==='event'){if(type!==undefined)throw Error();type=match[2];}else{if(data!==undefined)throw Error();data=match[2];}}
    if(data===undefined){if(id!==undefined||type!==undefined)throw Error();continue;}if(id===undefined)throw Error();const e=validateRunEvent(JSON.parse(data),runId,id);if(type!==undefined&&type!==e.type)throw Error();onEvent(e);
   }if(new TextEncoder().encode(pending).length>4608)throw Error();
  }}finally{signal.removeEventListener('abort',abort);}
  if(!signal.aborted)throw Error();
 }catch{if(!signal.aborted)onError();}finally{if(reader){void reader.cancel().catch(()=>{});reader.releaseLock();}}
}

type ControllerOptions={runId:string;draftId?:string|null;request:RequestJson;onChange:(state:RunState)=>void;storage?:RunStorage;stream?:(options:RunStreamOptions)=>Promise<void>;schedule?:(fn:()=>void,ms:number)=>()=>void;now?:()=>number};
export function createRunController({runId,draftId,request,onChange,storage=runStorage(),stream=readRunEvents,schedule=(fn,ms)=>{const timer=setTimeout(fn,ms);return ()=>clearTimeout(timer);},now=Date.now}:ControllerOptions){
 let active=true,visible=true,state=emptyRunState(),read:AbortController|null=null,write:AbortController|null=null,events:AbortController|null=null,cancelTimer:(()=>void)|null=null,cancelEventTimer:(()=>void)|null=null,failedStream=false,failures=0,lastSeq=0,loadVersion=0,terminalReplayAttempted=false;
 const publish=(patch:Partial<RunState>)=>{if(active){state={...state,...patch};onChange(state);}};
 const stopTimer=()=>{cancelTimer?.();cancelTimer=null;};
 const stopStream=()=>{events?.abort();events=null;cancelEventTimer?.();cancelEventTimer=null;};
 function poll(){stopTimer();if(active&&visible&&failedStream&&!terminalRun(state.run?.status??'queued'))cancelTimer=schedule(()=>{cancelTimer=null;void load();},failures>=2?5000:2000);}
 function fallback(){if(!active||!visible||terminalRun(state.run?.status??'queued'))return;failedStream=true;stopStream();publish({connection:'polling',connectionWarning:'Live progress is unavailable. Checking saved status while this page is visible.'});poll();}
 function connect(replay=false){if(!active||!visible||!replay&&terminalRun(state.run?.status??'queued'))return;if(!replay&&failedStream){poll();return;}if(events)return;if(replay)terminalReplayAttempted=true;const controller=new AbortController();events=controller;publish({connection:replay?'stopped':'live'});
  const streamError=()=>{if(events!==controller)return;if(replay){stopStream();publish({connection:'stopped',connectionWarning:'Saved progress history could not be replayed. The authoritative final status remains above; reload this run to check its history.'});}else fallback();};
  void stream({url:`/api/runs/${runId}/events?after=${lastSeq}`,signal:controller.signal,runId,onEvent(value){
   if(!active||events!==controller||controller.signal.aborted)return;
   let e:RunEvent;try{e=validateRunEvent(value,runId,String(value.seq));}catch{return;}
   if(e.seq<=lastSeq||e.stage&&state.run&&!runStages(state.run.profile_id).some(stage=>stage===e.stage))return;const gap=e.seq>lastSeq+1;lastSeq=e.seq;publish({events:[...state.events,e]});
   if(replay||terminalRun(state.run?.status??'queued')){if(['completed','failed','cancelled'].includes(e.type)){stopStream();publish({connection:'stopped'});}return;}
   // Coalesce bursts; gaps and terminal notifications refresh authority immediately.
   if(gap||['completed','failed','cancelled'].includes(e.type)){cancelEventTimer?.();cancelEventTimer=null;void load();}
   else if(!cancelEventTimer)cancelEventTimer=schedule(()=>{cancelEventTimer=null;void load();},200);
  },onError:streamError}).catch(streamError);
 }
 function acceptRun(r:RunView){const old=state.run;if(old){
  const pins=['run_id','profile_id','configuration_hash','query_hash','corpus_snapshot_id','evidence_registry_snapshot_id','registry_revision','filter_hash','created_at'] as const;
  if(pins.some(k=>old[k]!==r[k]))throw Error('The saved review scope changed.');
  if(terminalRun(old.status)&&r.status!==old.status||r.progress.last_event_seq<old.progress.last_event_seq||r.execution_ms<old.execution_ms||old.cancel_requested_at!==null&&r.cancel_requested_at!==old.cancel_requested_at)return false;
  if(old.external_context&&r.external_context&&old.external_context.payload_sha256!==r.external_context.payload_sha256)throw Error('The bound external context changed.');
  for(const key of ['search_id','context_id','draft_id','assessment_id'] as const)if(old[key]!==null&&old[key]!==r[key])throw Error('The bound review artifact changed.');
 }
 if(draftId&&(!UUID.test(draftId)||r.draft_id!==draftId))throw Object.assign(Error('This draft link does not match the selected review. Open the run or its exact bound draft.'),{permanent:true});
 publish({run:r});return true;}
 async function load(allowHidden=false){
  if(!active||!visible&&!allowHidden||state.mutating)return;
  read?.abort();const op=new AbortController();read=op;const version=++loadVersion,current=()=>active&&read===op&&!op.signal.aborted&&version===loadVersion;
  publish({loading:true,error:'',evidence:null,overlap:null});
  const signal=AbortSignal.any([op.signal,AbortSignal.timeout(15000)]);
  try{
   if(!UUID.test(runId))throw Error('This evidence review link is invalid.');
   const r=validateRun(await request(`/api/runs/${runId}`,{signal}),runId);if(!current()||!acceptRun(r))return;
   const e=validateRunEvidence(await request(`/api/runs/${runId}/evidence`,{signal}),r);if(!current())return;await assertRunInputHashes(e,r);if(!current())return;
   let o:RunOverlap|null=null;
   if(e.availability!=='unavailable'){
    const raw=await request(`/api/runs/${runId}/overlap`,{signal});if(!current())return;
    const d=Array.isArray((raw as any)?.results)&&(raw as any).results.length?validateSnapshotDetail(await request(`/api/registry/snapshots/${r.evidence_registry_snapshot_id}`,{signal})):undefined;
    if(!current())return;o=validateRunOverlap(raw,r,e.assessment,d);
    // This later source check supersedes the earlier evidence read; never publish across withdrawal.
    if(o.warnings.some(w=>w.code==='SOURCE_VERIFICATION_UNAVAILABLE'))throw Object.assign(Error('A bound source became unavailable while verifying the saved review. No draft, counts or graph are displayed. Reload after reviewing its sources.'),{permanent:true});
   }
   if(!current())return;failures=0;publish({evidence:e,overlap:o});
   if(terminalRun(r.status)){stopStream();stopTimer();publish({connection:'stopped',connectionWarning:''});if(lastSeq<r.progress.last_event_seq&&!terminalReplayAttempted)connect(true);}else connect();
  }catch(cause){if(current()){failures++;publish({evidence:null,overlap:null,error:cause instanceof Error?cause.message:'The saved review is unavailable.'});if((cause as {permanent?:boolean})?.permanent){stopStream();stopTimer();failedStream=false;publish({connection:'stopped'});}else fallback();}}
  finally{if(current()){publish({loading:false});poll();}}
 }
 async function mutate(action:'cancel'|'resume'){
  const r=state.run;if(!active||!r||state.mutating||terminalRun(r.status))return;
  if(action==='cancel'&&r.cancel_requested_at!==null)return;
  if(action==='resume'&&(!r.resume_allowed||r.remaining_ms<=0||!r.deadline_at||Date.parse(r.deadline_at)<=now()))return;
  stopTimer();read?.abort();read=null;loadVersion++;write?.abort();const op=new AbortController();write=op;publish({mutating:action,error:'',mutationWarning:'',loading:false,evidence:null,overlap:null});
  try{
   let key:string|undefined;if(action==='resume'){const scope=`m11:resume:${runId}:${r.resume_count}`;key=storage.getItem(scope)??crypto.randomUUID();if(!UUID.test(key))throw Error('The saved resume key is invalid.');storage.setItem(scope,key);}
   const raw=await request(`/api/runs/${runId}/${action}`,{method:'POST',...(key?{headers:{'Idempotency-Key':key}}:{}),signal:AbortSignal.any([op.signal,AbortSignal.timeout(15000)])}) as any;
   if(!active||write!==op||op.signal.aborted)return;
   if(!raw||Object.keys(raw).sort().join(',')!==(action==='cancel'?'cancel_requested,run':'reused,run')||typeof raw[action==='cancel'?'cancel_requested':'reused']!=='boolean')throw Error('Invalid saved review update.');
   const updated=validateRun(raw.run,runId);if(action==='cancel'&&(raw.cancel_requested!==(updated.cancel_requested_at!==null)||!terminalRun(updated.status)&&!raw.cancel_requested))throw Error('Cancellation acknowledgement changed its durable flag.');acceptRun(updated);
  }catch{if(active&&write===op)publish({mutationWarning:action==='resume'?'Resume was not confirmed. Reload this same run; retry uses its saved resume key.':'Cancellation was not confirmed. Reload this same run before checking again.'});}
  finally{if(active&&write===op){publish({mutating:null});void load();}}
 }
 // Initial and explicit reads must work even when the browser reports a hidden tab.
 // Internal refreshes, streams and polling remain gated by visibility.
 return {load:()=>load(true),reload(){terminalReplayAttempted=false;return load(true);},invalidateEvidence(){read?.abort();read=null;loadVersion++;stopStream();stopTimer();publish({evidence:null,overlap:null,loading:false,error:'A bound source or saved artifact could not be revalidated. Reload this run after reviewing its sources.'});},cancel:()=>mutate('cancel'),resume:()=>mutate('resume'),setVisible(value:boolean){if(!active||visible===value)return;visible=value;if(!visible){stopTimer();stopStream();read?.abort();read=null;publish({connection:'paused',loading:false});}else{publish({connection:'connecting'});void load();}},dispose(){active=false;read?.abort();write?.abort();stopStream();stopTimer();}};
}
