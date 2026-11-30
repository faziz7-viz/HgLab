import {BRIEF_UUID,BRIEF_MAX_BYTES,parseBriefJson,validateBriefInput,validateBrief,validateBriefMutation,validateExportMutation,validateExport,assertExportBytes,assertSubmittedContent,sha256,validateResolution} from './brief-validation.ts';
import {validateRun,validateRunEvidence,validateRunOverlap,assertRunInputHashes} from './run-validation.ts';
import {assertCitationSource} from './evidence-draft-validation.ts';
import type {BriefAction,BriefView,BriefContent,BriefExport,BriefCreate,ExportFormat,ExportMode,BriefResolution,BriefResolutionInput} from './brief-types';
import type {RunView,RunEvidence} from './run-types';
import type {DraftState} from './evidence-draft';
import type {ChunkDetail} from './chunking';
type Storage=Pick<globalThis.Storage,'getItem'|'setItem'>;
type Requester=(path:string,init?:RequestInit)=>Promise<unknown>;
export type BriefPending={version:'m12-pending-v1';key:string;action:BriefAction;path:string;hash:string;runId:string;briefId:string|null;expectedRevisionId:string|null;verificationId:string|null;format:ExportFormat|null;mode:ExportMode|null};
export type BriefState={view:BriefView|null;source:RunEvidence|null;run:RunView|null;input:BriefContent|null;acknowledgePartial:boolean;loading:boolean;mutating:BriefAction|'resolve'|null;dirty:boolean;pending:BriefPending|null;storageFault:boolean;error:string;notice:string;inspecting:boolean;excerpt:DraftState['excerpt'];lastExport:BriefExport|null;resolution:BriefResolution|null};
export const emptyBriefState=():BriefState=>({view:null,source:null,run:null,input:null,acknowledgePartial:false,loading:false,mutating:null,dirty:false,pending:null,storageFault:false,error:'',notice:'',inspecting:false,excerpt:null,lastExport:null,resolution:null});
const KEY='m12:pending';
const memory=new Map<string,string>();
const fallback:Storage={getItem:k=>memory.get(k)??null,setItem:(k,v)=>{memory.set(k,v);}};
function storageDefault():Storage{if(typeof window==='undefined')return fallback;try{return window.sessionStorage;}catch{return {getItem(){throw Error('Storage unavailable');},setItem(){throw Error('Storage unavailable');}};}}
function canonical(value:any):string{if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';if(value&&typeof value==='object')return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';return JSON.stringify(value);}
function clone<T>(x:T):T{return structuredClone(x);}
function pendingValue(raw:string|null):BriefPending|null{
 if(raw===null||raw==='null')return null;const x=JSON.parse(raw);
 if(!x||Object.keys(x).sort().join(',')!=='action,briefId,expectedRevisionId,format,hash,key,mode,path,runId,verificationId,version'||x.version!=='m12-pending-v1'||!BRIEF_UUID.test(x.key)||!BRIEF_UUID.test(x.runId)||!['create','edit','verify','review','export'].includes(x.action)||!/^[a-f0-9]{64}$/.test(x.hash))throw Error('The saved request record is invalid.');
 for(const field of ['briefId','expectedRevisionId','verificationId'])if(x[field]!==null&&!BRIEF_UUID.test(x[field]))throw Error('The saved request record is invalid.');
 const path=x.action==='create'?'/api/briefs':`/api/briefs/${x.briefId}${x.action==='edit'?'':'/'+({verify:'verify',review:'reviews',export:'exports'} as any)[x.action]}`;
 if(x.path!==path||(x.action==='create')!==(x.briefId===null&&x.expectedRevisionId===null)||x.action!=='create'&&(!x.briefId||!x.expectedRevisionId)||x.action==='review'&&!x.verificationId||x.action!=='review'&&x.verificationId!==null||x.action==='export'&&(!['markdown','json'].includes(x.format)||!['draft','verified'].includes(x.mode))||x.action!=='export'&&(x.format!==null||x.mode!==null))throw Error('The saved request record is invalid.');
 return x;
}
export async function briefJson(path:string,init:RequestInit={}):Promise<unknown>{
 if(!/^\/api\/(?:brief-operations\/[0-9a-f-]{36}\/resolve|briefs(?:\/[0-9a-f-]{36}(?:\/(?:verify|reviews|exports))?)?(?:\?revision=[0-9a-f-]{36})?|exports\/[0-9a-f-]{36}|runs\/[0-9a-f-]{36}(?:\/(?:evidence|overlap))?|chunks\/[0-9a-f-]{36})$/.test(path))throw Error('Invalid local brief route.');
 const signal=AbortSignal.any([init.signal??new AbortController().signal,AbortSignal.timeout(40000)]);
 const response=await fetch(path,{...init,signal,cache:'no-store',redirect:'error'}),limit=path.endsWith('/overlap')?6100000:BRIEF_MAX_BYTES;
 const length=response.headers.get('content-length');if(length!==null&&(!/^\d{1,10}$/.test(length)||Number(length)>limit))throw Error('The response exceeds its limit.');
 if(!response.headers.get('content-type')?.startsWith('application/json')||!response.body)throw Error('The local response is unavailable.');
 const reader=response.body.getReader();let size=0;const chunks:Uint8Array[]=[];const abort=()=>{void reader.cancel().catch(()=>{});};signal.addEventListener('abort',abort,{once:true});
 try{while(true){signal.throwIfAborted();const r=await reader.read();signal.throwIfAborted();if(r.done)break;size+=r.value.length;if(size>limit)throw Error('The response exceeds its limit.');chunks.push(r.value);}}catch(e){void reader.cancel().catch(()=>{});throw e;}finally{signal.removeEventListener('abort',abort);reader.releaseLock();}
 const bytes=new Uint8Array(size);let at=0;for(const c of chunks){bytes.set(c,at);at+=c.length;}const value=parseBriefJson(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
 if(!response.ok)throw Object.assign(Error('The local brief request could not be confirmed.'),{status:response.status,code:typeof value?.code==='string'?value.code:'BACKEND_UNAVAILABLE'});
 return value;
}
export function createBriefController({briefId,runId,revisionId,request=briefJson,onChange,storage=storageDefault(),deadline=()=>AbortSignal.timeout(40000)}:{briefId?:string;runId?:string;revisionId?:string;request?:Requester;onChange:(state:BriefState)=>void;storage?:Storage;deadline?:()=>AbortSignal}){
 let state=emptyBriefState(),active=true,read:AbortController|null=null,write:AbortController|null=null,inspectOp:AbortController|null=null,inputVersion=0,loadVersion=0,preparing=false;
 try{state.pending=pendingValue(storage.getItem(KEY));}catch{state.storageFault=true;state.error='The saved request key cannot be read safely. New brief writes are disabled.';}
 function publish(patch:Partial<BriefState>){if(active){state={...state,...patch};onChange(state);}}
 function clearScientific(message:string){inspectOp?.abort();publish({view:null,source:null,run:null,input:null,excerpt:null,inspecting:false,lastExport:null,dirty:false,error:message});}
 function currentId(){return briefId??state.view?.id;}
 function currentRun(){return runId??state.view?.run_id;}
 function persist(value:BriefPending|null){try{storage.setItem(KEY,JSON.stringify(value));}catch{throw Error('The request key could not be saved safely in browser storage.');}publish({pending:value,storageFault:false});}
 function acceptView(v:BriefView,resetInput=true){if(v.availability==='source_unavailable'){publish({view:v,source:null,run:null,input:null,excerpt:null,lastExport:null,inspecting:false,dirty:false,error:'A bound source is unavailable. Scientific content and downloads are withheld.'});return;}
  const input=resetInput?clone(v.content!):state.input;publish({view:v,source:null,run:null,input,dirty:canonical(input)!==canonical(v.content),excerpt:null,lastExport:null,error:''});}
 async function load(){
  if(!active||state.mutating||preparing)return;read?.abort();inspectOp?.abort();const op=new AbortController();read=op;const version=++loadVersion,current=()=>active&&read===op&&!op.signal.aborted&&version===loadVersion;
  publish({loading:true,view:null,source:null,run:null,input:null,dirty:false,excerpt:null,inspecting:false,lastExport:null,error:state.storageFault?state.error:''});
  try{
   const signal=AbortSignal.any([op.signal,deadline()]);
   if(briefId){if(!BRIEF_UUID.test(briefId)||revisionId&&!BRIEF_UUID.test(revisionId))throw Error('The saved brief link is invalid.');const v=validateBrief(await request(`/api/briefs/${briefId}${revisionId?'?revision='+revisionId:''}`,{signal}),{id:briefId,runId,revisionId});signal.throwIfAborted();if(current())acceptView(v);}
   else{
    if(!runId||!BRIEF_UUID.test(runId))throw Error('Choose a saved review before creating a brief.');const run=validateRun(await request(`/api/runs/${runId}`,{signal}),runId);signal.throwIfAborted();if(!current())return;
    if(!['completed','degraded','insufficient'].includes(run.status))throw Error('This review does not have a completed or explicitly partial brief basis.');
    const source=validateRunEvidence(await request(`/api/runs/${runId}/evidence`,{signal}),run);await assertRunInputHashes(source,run);signal.throwIfAborted();if(!current())return;
    if(!['available','empty'].includes(source.availability))throw Error('The source review is unavailable.');
    // Read the later overlap/source boundary before publishing a creation form.
    const overlap=await request(`/api/runs/${runId}/overlap`,{signal});signal.throwIfAborted();if(!current())return;
    if((overlap as any)?.warnings?.some((w:any)=>w.code==='SOURCE_VERIFICATION_UNAVAILABLE'))throw Error('A bound source became unavailable.');
    // Full graph rows belong to Evidence; bind the wrapper without inventing new graph conclusions.
    if((overlap as any)?.run_id!==runId||(overlap as any)?.assessment_id!==run.assessment_id||(overlap as any)?.evidence_registry_snapshot_id!==run.evidence_registry_snapshot_id)throw Error('The original overlap basis changed.');
    const input={claims:(source.draft?.claims??[]).filter(c=>c.verification_status==='supported').map(c=>({claim_id:c.id,text:c.claim_text})),notes:''};
    if(current())publish({run,source,input,dirty:false,error:'',notice:'This creates a saved draft. Verification and human attestation are separate actions.'});
   }
  }catch(error){if(current())clearScientific(error instanceof Error?error.message:'The brief basis is unavailable.');}
  finally{if(current())publish({loading:false});}
 }
 function change(input:BriefContent){if(!active||!state.input)return;inputVersion++;inspectOp?.abort();publish({input:clone(input),dirty:state.view?canonical(input)!==canonical(state.view.content):true,excerpt:null,inspecting:false,lastExport:null,error:'',notice:'Unsaved edits are draft. Save a new revision before verifying or exporting.'});}
 function optionsBody(action:BriefAction,options:any,pending?:BriefPending){
  const v=state.view,expected=pending?.expectedRevisionId??v?.revision_id;
  if(action==='create')return {run_id:pending?.runId??currentRun(),claims:state.input?.claims??[],notes:state.input?.notes??'',acknowledge_partial:state.acknowledgePartial};
  if(action==='edit')return {expected_revision_id:expected,claims:state.input?.claims??[],notes:state.input?.notes??''};
  if(action==='review')return {expected_revision_id:expected,verification_id:pending?.verificationId??v?.verification?.id,attest_human:options.attestHuman,reason:options.reason};
  if(action==='export')return {expected_revision_id:expected,format:pending?.format??options.format,mode:pending?.mode??options.mode};
  return {expected_revision_id:expected};
 }
 async function mutate(action:BriefAction,options:any={},retry=false):Promise<BriefExport|undefined>{
  if(!active||state.loading||state.mutating||preparing)return;
  if(state.storageFault){publish({error:'Browser storage cannot safely save this request key. No operation was sent.'});return;}
  const prior=state.pending,id=currentId(),scopeRun=currentRun()??(prior&&prior.briefId===id?prior.runId:undefined);
  if(prior&&!retry){publish({error:'An earlier request is unconfirmed. Retry that saved request before making another change.'});return;}
  if(retry&&(!prior||prior.action!==action||prior.runId!==scopeRun||prior.briefId!==(action==='create'?null:id))){publish({error:'The unconfirmed request belongs to another saved scope. Open that original brief or run.'});return;}
  if(!scopeRun||!state.input&&(!retry||action==='create'||action==='edit')||action==='create'&&!state.source||action!=='create'&&(!state.view||!state.view.is_current||state.view.availability!=='available')&&!retry){publish({error:'Load the current available brief or review before changing it.'});return;}
  if(!retry&&action!=='create'&&action!=='edit'&&state.dirty){publish({error:'Save the edited draft as a new revision before verifying, reviewing or exporting.'});return;}
  if(action==='review'&&(options.attestHuman!==true||!options.reason?.trim())){publish({error:'Human review requires an explicit attestation and a reason.'});return;}
  if(!retry&&action==='export'&&options.mode==='verified'&&state.view?.status==='draft'){publish({error:'Verified export requires passing checks for this exact revision.'});return;}
  let body:any,pending:BriefPending;const inputAtPrepare=inputVersion,op=new AbortController(),signal=AbortSignal.any([op.signal,deadline()]);preparing=true;
  try{
   body=validateBriefInput(action,optionsBody(action,options,retry?prior!:undefined));const hash=await sha256(canonical(body));signal.throwIfAborted();if(!active)return;
   if(prior){if(hash!==prior.hash)throw Error('Restore the exact submitted content and options to retry the saved request. No new operation was sent.');pending=prior;}
   else {pending={version:'m12-pending-v1',key:crypto.randomUUID(),action,path:action==='create'?'/api/briefs':`/api/briefs/${id}${action==='edit'?'':'/'+({verify:'verify',review:'reviews',export:'exports'} as any)[action]}`,hash,runId:scopeRun,briefId:action==='create'?null:id!,expectedRevisionId:action==='create'?null:body.expected_revision_id,verificationId:action==='review'?body.verification_id:null,format:action==='export'?body.format:null,mode:action==='export'?body.mode:null};persist(pending);}
  }catch(error){publish({error:error instanceof Error?error.message:'The request key could not be saved safely.'});return;}finally{preparing=false;}
  read?.abort();read=null;loadVersion++;inspectOp?.abort();write=op;const inputAtSend=inputAtPrepare,current=()=>active&&write===op&&!op.signal.aborted;
  publish({mutating:action,error:'',notice:'',excerpt:null,inspecting:false,lastExport:null});
  try{
   const raw=await request(pending.path,{method:action==='edit'?'PATCH':'POST',headers:{'Content-Type':'application/json','Idempotency-Key':pending.key},body:JSON.stringify(body),signal});signal.throwIfAborted();if(!current())return;
   if(action==='export'){
    const result=validateExportMutation(raw,{briefId:pending.briefId!,runId:pending.runId,revisionId:pending.expectedRevisionId!,format:pending.format!,mode:pending.mode!});
    // The saved download endpoint rechecks eligibility, rather than trusting cached bytes.
    const file=validateExport(await request(`/api/exports/${result.export.id}`,{signal}),{id:result.export.id,briefId:pending.briefId!,runId:pending.runId,revisionId:pending.expectedRevisionId!,format:pending.format!,mode:pending.mode!});
    signal.throwIfAborted();if(file.availability==='source_unavailable'){if(current()){persist(null);clearScientific('A bound source is unavailable. The export content is withheld.');}return;}
    await assertExportBytes(file);signal.throwIfAborted();if(!current())return;persist(null);
    if(inputVersion!==inputAtSend){publish({notice:'The export was saved, but newer unsaved edits are not part of it. Reload its revision before downloading.'});return;}
    publish({lastExport:file,notice:'The saved export was revalidated and its exact bytes passed the checksum check.'});return file;
   }
   const result=validateBriefMutation(raw,{id:pending.briefId??undefined,runId:pending.runId});
   if(action==='create'||action==='edit')assertSubmittedContent(result.brief,body);
   if(action==='create'&&result.brief.revision!==1||action==='edit'&&!result.brief.history.some(r=>r.id===result.brief.revision_id&&r.parent_revision_id===pending.expectedRevisionId)||['verify','review'].includes(action)&&result.brief.revision_id!==pending.expectedRevisionId)throw Error('The response changed its bound revision.');
   persist(null);acceptView(result.brief,inputVersion===inputAtSend);
   publish({notice:result.brief.availability==='source_unavailable'?'The saved operation exists, but its source is no longer available.':action==='verify'?(result.brief.verification?.status==='passed'?'This exact saved revision passed the conservative machine checks. Human review is separate.':'This revision remains a draft. Inspect every unresolved issue below.'):action==='review'?'Explicit local human attestation was recorded for this revision and check.':`Revision ${result.brief.revision} saved. It retains its original evidence basis.`});
  }catch(error){
   if(current()){
    const e=error as {status?:number;code?:string};const definite=typeof e.status==='number'&&e.status>=400&&e.status<500&&['INVALID_REQUEST','REQUEST_TOO_LARGE','INVALID_ORIGIN','NOT_FOUND','REVISION_CONFLICT','BRIEF_LIMIT_REACHED','RUN_UNAVAILABLE','PARTIAL_ACK_REQUIRED','ILLUSTRATIVE_NOT_ALLOWED','VERIFICATION_REQUIRED','REVIEW_NOT_ALLOWED'].includes(e.code??'');
    if(definite){try{persist(null);}catch{}}
    if(e.code==='SOURCE_UNAVAILABLE'||e.code==='CONTENT_UNAVAILABLE'||e.code==='INTEGRITY_FAILED')clearScientific('A bound source or saved artifact could not be revalidated. Scientific content and downloads are withheld.');
    publish({error:definite?'The request was rejected. Reload the current saved revision and review its checks before changing it.':'The operation was not confirmed. Keep the original request key and retry the exact saved request; no replacement was submitted.'});
   }
  }finally{if(current())publish({mutating:null});}
 }
 async function resolvePending(){
  const pending=state.pending;if(!active||!pending||state.loading||state.mutating||preparing)return;
  if(state.storageFault){publish({error:'The saved request key cannot be read safely. Resolution was not sent.'});return;}
  read?.abort();read=null;loadVersion++;inspectOp?.abort();const op=new AbortController(),signal=AbortSignal.any([op.signal,deadline()]),inputAtSend=inputVersion;write=op;
  const current=()=>active&&write===op&&!op.signal.aborted;
  const body:BriefResolutionInput={action:pending.action,run_id:pending.runId,brief_id:pending.briefId,expected_revision_id:pending.expectedRevisionId,body_sha256:pending.hash};
  let confirmed=false;publish({mutating:'resolve',error:'',notice:'',excerpt:null,inspecting:false,lastExport:null,resolution:null});
  try{
   const raw=await request(`/api/brief-operations/${pending.key}/resolve`,{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':pending.key},body:JSON.stringify(body),signal});signal.throwIfAborted();if(!current())return;
   const result=validateResolution(raw,{...body,key:pending.key});persist(null);confirmed=true;
   publish({resolution:result,notice:result.status==='retired'?'The original request did not commit and its key is now retired. A delayed copy cannot create it. No replacement operation was submitted.':`The original request committed as revision ${result.receipt!.revision}. Its receipt is confirmed; source availability is checked separately.`});
   // A receipt contains no prose. Only a fresh, bound read may restore an available view.
   const sameScope=pending.briefId===null?runId===pending.runId&&!briefId:currentId()===pending.briefId;
   if(result.status==='committed'&&sameScope){const r=result.receipt!,view=validateBrief(await request(`/api/briefs/${r.brief_id}?revision=${r.revision_id}`,{signal}),{id:r.brief_id,revisionId:r.revision_id,runId:result.run_id});signal.throwIfAborted();if(!current())return;
    if(view.revision!==r.revision)throw Error('The receipt revision changed.');acceptView(view,inputVersion===inputAtSend&&!state.dirty);
   }
  }catch{
   if(current()){
    if(confirmed)clearScientific('The saved request was resolved, but its source content could not be revalidated. The receipt remains available below.');
    else publish({error:'Resolution was not confirmed. The original request key remains saved; retry resolution without resubmitting research text.'});
   }
  }finally{if(current())publish({mutating:null});}
 }
 async function inspect(citationId:string){
  const view=state.view,citation=view?.presentation?.citations.find(c=>c.id===citationId);if(!active||!view||!citation||view.availability!=='available'||state.dirty||state.mutating)return;
  inspectOp?.abort();const op=new AbortController();inspectOp=op;const signal=AbortSignal.any([op.signal,deadline()]);const current=()=>active&&inspectOp===op&&!op.signal.aborted&&state.view===view&&!state.dirty;
  publish({excerpt:null,inspecting:true,error:''});
  async function recheck(){const fresh=validateBrief(await request(`/api/briefs/${view!.id}?revision=${view!.revision_id}`,{signal}),{id:view!.id,revisionId:view!.revision_id,runId:view!.run_id});signal.throwIfAborted();if(fresh.availability!=='available'||fresh.content_hash!==view!.content_hash||fresh.basis_hash!==view!.basis_hash||canonical(fresh.presentation?.citations.find(c=>c.id===citationId))!==canonical(citation))throw Error();}
  try{await recheck();if(!current())return;const detail=await request(`/api/chunks/${citation.chunk_id}`,{signal}) as ChunkDetail;signal.throwIfAborted();assertCitationSource(citation,detail);await recheck();signal.throwIfAborted();if(current())publish({excerpt:{citation,detail}});}catch{if(current())clearScientific('The exact source could not be revalidated. Reload the brief after reviewing its sources.');}finally{if(active&&inspectOp===op)publish({inspecting:false});}
 }
 return {load,reload:load,change,mutate,resolvePending,inspect,acknowledgePartial(value:boolean){publish({acknowledgePartial:value,lastExport:null});},retry(options:any={}){return state.pending?mutate(state.pending.action,options,true):Promise.resolve(undefined);},closeExcerpt(){inspectOp?.abort();inspectOp=null;publish({excerpt:null,inspecting:false});},dispose(){active=false;read?.abort();write?.abort();inspectOp?.abort();}};
}
