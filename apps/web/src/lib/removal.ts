import {REMOVAL_ERRORS,validateRemovalError,validateRemovalJob,validateRemovalRequest,validRemovalId} from "./removal-contract.ts";
import type {RemovalJob,RemovalRequest} from "./removal-contract";

const STORAGE_KEY="evidence-lab-removal-jobs";
type StorageAccess=Pick<Storage,"getItem"|"setItem">;
type Requester=(path:string,init?:RequestInit)=>Promise<unknown>;
type Receipt={document_id:string;version_id:string|null;key:string;job_id:string|null};
export type RemovalEntry=Receipt&{job:RemovalJob|null;error?:string};
export type RemovalState={entries:RemovalEntry[];busy:string|null;error:string};
export const emptyRemovalState=():RemovalState=>({entries:[],busy:null,error:""});
export const removalInProgress=(job:RemovalJob)=>job.status==="pending"||job.status==="running";
export const retryableRemoval=(job:RemovalJob)=>job.status==="failed"&&job.retryable;
const confirmedRequest=(row:Receipt):RemovalRequest=>({confirm_document_id:row.document_id,expected_version_id:row.version_id});

function browserStorage():StorageAccess{
 try{return window.sessionStorage;}catch{
  const unavailable=()=>{throw Error("Browser session storage is required to preserve a removal confirmation.");};
  return {getItem:unavailable,setItem:unavailable};
 }
}
function readReceipts(storage:StorageAccess):RemovalEntry[]{
 const data=JSON.parse(storage.getItem(STORAGE_KEY)??"[]");
 if(!Array.isArray(data))throw Error();
 const seen=new Set<string>();
 return data.map((value:Receipt)=>{
  if(!value||Object.keys(value).sort().join(",")!=="document_id,job_id,key,version_id"||!validRemovalId(value.key)||value.job_id!==null&&!validRemovalId(value.job_id)||seen.has(value.key))throw Error();
  validateRemovalRequest(confirmedRequest(value));
  seen.add(value.key);
  return {...value,job:null};
 });
}

export async function removalJson(path:string,init?:RequestInit):Promise<unknown>{
 const response=await fetch(path,{...init,cache:"no-store",redirect:"error"});
 const wire=await response.json();
 if(!response.ok){
  const safe=validateRemovalError(wire,response.status);
  throw Object.assign(Error(safe.message),{code:safe.code,status:response.status});
 }
 if(response.status!==(init?.method==="POST"?202:200))throw Error("The source removal response could not be verified.");
 return wire;
}

export function createRemovalController({onChange,request=removalJson,storage=browserStorage()}:{
 onChange:(state:RemovalState)=>void;request?:Requester;storage?:StorageAccess;
}){
 let state=emptyRemovalState(),active=true,storageFault=false,write:AbortController|null=null;
 const reads=new Map<string,AbortController>();
 function publish(patch:Partial<RemovalState>){
  if(!active)return;
  state={...state,...patch};
  onChange(state);
 }
 try{publish({entries:readReceipts(storage)});}catch{
  storageFault=true;
  publish({error:"Saved removal requests could not be read. Browser session storage is required to preserve the confirmation key."});
 }
 function save(entries:RemovalEntry[]){
  storage.setItem(STORAGE_KEY,JSON.stringify(entries.map(({job,error,...receipt})=>receipt)));
 }
 function replace(entry:RemovalEntry){
  return [...state.entries.filter(row=>row.key!==entry.key),entry];
 }
 const message=(cause:unknown,fallback:string)=>cause instanceof Error?cause.message:fallback;

 async function confirm(value:unknown):Promise<RemovalJob|null>{
  if(!active||write||storageFault)return null;
  let input:RemovalRequest;
  try{input=validateRemovalRequest(value);}catch{
   publish({error:"Load the current source and confirm its exact document and version."});
   return null;
  }
  const previous=state.entries.find(row=>row.document_id===input.confirm_document_id&&row.version_id===input.expected_version_id);
  return submit(input,previous);
 }

 async function recover(key:string):Promise<RemovalJob|null>{
  const pending=state.entries.find(row=>row.key===key&&row.job_id===null);
  return pending?submit(confirmedRequest(pending),pending):null;
 }

 async function submit(input:RemovalRequest,previous?:RemovalEntry):Promise<RemovalJob|null>{
  if(!active||write||storageFault)return null;
  if(previous?.job)return previous.job;
  const entry:RemovalEntry=previous??{document_id:input.confirm_document_id,version_id:input.expected_version_id,key:crypto.randomUUID(),job_id:null,job:null};
  try{save(replace(entry));}catch{
   publish({error:"The browser could not save the removal key. The request was not submitted."});
   return null;
  }
  const op=new AbortController();
  write=op;
  publish({entries:replace(entry),busy:entry.document_id,error:""});
  try{
   const job=validateRemovalJob(await request(`/api/documents/${entry.document_id}/remove`,{method:"POST",
    headers:{"Content-Type":"application/json","Idempotency-Key":entry.key},body:JSON.stringify(input),
    signal:AbortSignal.any([op.signal,AbortSignal.timeout(15000)]),
   }),{request:input,...(entry.job_id?{jobId:entry.job_id}:{})});
   const entries=replace({...entry,job_id:job.id,job,error:undefined});
   // A saved confirmation remains replayable if recording the returned job ID fails.
   try{save(entries);}catch{}
   publish({entries});
   return active&&!op.signal.aborted?job:null;
  }catch(cause){
   const rejected=cause as {code?:string;status?:number};
   const keyConflict=rejected.status===409&&rejected.code==="IDEMPOTENCY_CONFLICT";
   const definitive=keyConflict||
    (rejected.status===404&&rejected.code==="NOT_FOUND")||
    (rejected.status===409&&rejected.code==="REMOVAL_CONFLICT")||
    (rejected.status===422&&rejected.code==="INVALID_REQUEST")||
    (rejected.status===403&&rejected.code==="INVALID_ORIGIN");
   if(definitive){
    const entries=state.entries.filter(row=>row.key!==entry.key);
    try{save(entries);}catch{}
    const error=keyConflict?REMOVAL_ERRORS.IDEMPOTENCY_CONFLICT.message:message(cause,"The source removal was rejected. Reload the current source.");
    publish({entries,error});
   }else publish({error:"The removal was not confirmed. Check this same saved confirmation with its original key."});
   return null;
  }finally{if(write===op){write=null;publish({busy:null});}}
 }

 async function update(jobId:string,retry:boolean){
  const entry=state.entries.find(row=>row.job_id===jobId);
  if(!active||!entry)return;
  if(retry&&(!entry.job||!retryableRemoval(entry.job)||write))return;
  if(!retry&&(reads.has(jobId)||state.busy===jobId))return;
  const op=new AbortController();
  if(retry){
   reads.get(jobId)?.abort();reads.delete(jobId);write=op;publish({busy:jobId,error:""});
  }else reads.set(jobId,op);
  const current=()=>active&&!op.signal.aborted&&(retry?write===op:reads.get(jobId)===op);
  try{
   const job=validateRemovalJob(await request(`/api/removals/${jobId}${retry?"/retry":""}`,{
    ...(retry?{method:"POST"}:{}),signal:AbortSignal.any([op.signal,AbortSignal.timeout(15000)]),
   }),{jobId,request:confirmedRequest(entry)});
   if(!current())return;
   if(entry.job&&job.attempt<entry.job.attempt)throw Error("The cleanup response belongs to an older attempt.");
   publish({entries:state.entries.map(row=>row.key===entry.key?{...row,job,error:undefined}:row)});
  }catch(cause){
   if(current())publish({entries:state.entries.map(row=>row.key===entry.key?{...row,error:message(cause,"Could not refresh the saved cleanup status.")}:row)});
  }finally{
   if(retry&&write===op){write=null;publish({busy:null});}
   if(!retry&&reads.get(jobId)===op)reads.delete(jobId);
  }
 }

 return {
  confirm,recover,refresh:(jobId:string)=>update(jobId,false),retry:(jobId:string)=>update(jobId,true),
  dispose(){active=false;write?.abort();for(const read of reads.values())read.abort();reads.clear();},
 };
}
