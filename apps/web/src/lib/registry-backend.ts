// No caller can choose the backend, workspace, actor, dataset policy or fixture content.
import {UUID} from "./retrieval-validation.ts";
import type {RegistryView,RegistryRecord,SourceOption,Assessment} from "./registry-types.ts";
import {FIXTURE_SLUGS} from "./registry-types.ts";
import {validateRegistryWrite,validateRegistryView,assertRegistryBinding,validateRecord,validateAssertion,validateAssessment,validateCountValidation,validateFixtures,validateSnapshotDetail,assertCountValidationBinding} from "./registry-validation.ts";
const BASE="http://127.0.0.1:8000/api/v1/registry/";
const messages:Record<string,string>={INVALID_REQUEST:"The registry request is invalid. Check the labeled fields.",NOT_FOUND:"The requested registry record or assessment was not found.",REGISTRY_CONFLICT:"This record changed. Reload the registry and inspect the current revision before saving again.",REGISTRY_SOURCE_UNAVAILABLE:"A cited source is unavailable or its eligibility changed. Review the source before continuing.",REGISTRY_LIMIT_REACHED:"The bounded registry view or write limit was reached.",REGISTRY_UNAVAILABLE:"The local registry is unavailable. Check the local API."};
function error(status:number,code:string,message:string,retryable=status>=500,request_id=crypto.randomUUID()){return Response.json({code,message,retryable,request_id},{status,headers:{"Cache-Control":"no-store"}});}
async function bounded(body:ReadableStream<Uint8Array>|null,max:number,signal:AbortSignal){signal.throwIfAborted();if(!body)return new Uint8Array();const reader=body.getReader(),chunks:Uint8Array[]=[];let size=0,abort=()=>{};const cancelled=new Promise<never>((_,reject)=>{abort=()=>reject(Error("Request ended."));signal.addEventListener("abort",abort,{once:true});if(signal.aborted)abort();});try{while(true){const x=await Promise.race([reader.read(),cancelled]);if(x.done)break;size+=x.value.byteLength;if(size>max)throw new RangeError();chunks.push(x.value);}}catch(cause){void reader.cancel().catch(()=>{});throw cause;}finally{signal.removeEventListener("abort",abort);reader.releaseLock();}const result=new Uint8Array(size);let offset=0;for(const c of chunks){result.set(c,offset);offset+=c.length;}return result;}
function route(path:string,method:string){
 const [raw,query]=path.split("?");if(path.split("?").length>2)return false;
 const parts=raw.split("/");
 if(method==="GET"&&parts[0]==="drafts"&&parts.length===2&&UUID.test(parts[1]))return query===undefined||/^assessment_id=[a-fA-F0-9-]{36}$/.test(query)&&UUID.test(query.slice(14));
 if(query!==undefined)return false;
 if(method==="GET"&&raw==="fixtures")return true;
 if(parts.length===2&&parts[0]==="fixtures"&&FIXTURE_SLUGS.includes(parts[1] as any))return ["GET","POST"].includes(method);
 if(method==="GET"&&parts.length===2&&["assessments","snapshots"].includes(parts[0])&&UUID.test(parts[1]))return true;
 return method==="POST"&&["assertions","records","reviews","assessments","validate-count"].includes(raw);
}
export async function proxyRegistry(path:string,method:"GET"|"POST",body?:unknown,fetcher:typeof fetch=fetch,key?:string,signal?:AbortSignal){
 if(!route(path,method))return error(400,"INVALID_REQUEST","Unknown registry route or query.");
 let checked:any;
 try{if(method==="POST"){checked=validateRegistryWrite(path,body);if(new TextEncoder().encode(JSON.stringify(checked)).length>65536)throw new RangeError();if(path==="assessments"&&(!key||!UUID.test(key)))throw Error();}}
 catch(cause){return error(cause instanceof RangeError?413:400,"INVALID_REQUEST",messages.INVALID_REQUEST);}
 const deadline=AbortSignal.any([signal??new AbortController().signal,AbortSignal.timeout(35000)]);
 async function upstream(target:string,verb:"GET"|"POST",data?:unknown){deadline.throwIfAborted();const response=await fetcher(new URL(target,BASE),{method:verb,headers:{Accept:"application/json",...(verb==="POST"?{"Content-Type":"application/json"}:{}),...(target==="assessments"?{"Idempotency-Key":key!}:{})},...(verb==="POST"?{body:JSON.stringify(data)}:{}),cache:"no-store",redirect:"error",signal:deadline});return {response,value:JSON.parse(new TextDecoder().decode(await bounded(response.body,2000000,deadline)))};}
 function safeFailure(response:Response,value:any){if(!value||typeof value!=="object"||Array.isArray(value)||Object.keys(value).sort().join(",")!=="code,message,request_id,retryable"||!Object.hasOwn(messages,value.code)||![400,404,409,429,503].includes(response.status)||!UUID.test(value.request_id)||typeof value.retryable!=="boolean")throw Error();return error(response.status,value.code,messages[value.code],value.retryable,value.request_id);}
 try{
  let before:RegistryView|undefined,target:RegistryRecord|undefined,expectedSource:{option:SourceOption;start:number}|undefined,countBasis:Assessment|undefined;
  if(method==="POST"&&["assertions","records","reviews"].includes(path)){
   const pre=await upstream(`drafts/${checked.draft_id}`,"GET");if(!pre.response.ok)return safeFailure(pre.response,pre.value);
   before=validateRegistryView(pre.value);assertRegistryBinding(before,{draftId:checked.draft_id});
   if(checked.record_id){target=before.records.find(r=>r.id===checked.record_id);if(!target||target.revision_id!==checked.expected_revision_id)return error(409,"REGISTRY_CONFLICT",messages.REGISTRY_CONFLICT);}
   if(path==="assertions"){
    const matches:{option:SourceOption;start:number}[]=[];
    for(const option of before.source_options.filter(s=>s.chunk_id===checked.chunk_id&&s.source_span_id===checked.source_span_id)){let offset=0;while(true){const at=option.text.indexOf(checked.quote,offset);if(at<0)break;matches.push({option,start:option.source_start+Array.from(option.text.slice(0,at)).length});offset=at+1;}}
    if(matches.length!==1)return error(400,"INVALID_REQUEST","Use one unique exact quote from the selected canonical passage.");expectedSource=matches[0];
   }
   if(path==="records"&&checked.source_assertion_ids.some((id:string)=>!before!.assertions.some(a=>a.id===id)))return error(400,"INVALID_REQUEST",messages.INVALID_REQUEST);
  }
  if(method==="POST"&&path==="validate-count"){const pre=await upstream(`assessments/${checked.assessment_id}`,"GET");if(!pre.response.ok)return safeFailure(pre.response,pre.value);countBasis=validateAssessment(pre.value);if(countBasis.id!==checked.assessment_id)throw Error();}
  const {response,value}=await upstream(path,method,checked);
  if(!response.ok)return safeFailure(response,value);
  if(![200,201].includes(response.status))throw Error();
  let result:unknown;
  if(path==="fixtures")result=validateFixtures(value);
  else if(path.startsWith("drafts/")||path.startsWith("fixtures/")){const v=validateRegistryView(value);if(path.startsWith("drafts/")){const [draft,query]=path.slice(7).split("?");assertRegistryBinding(v,{draftId:draft},query?.slice(14));}else assertRegistryBinding(v,{fixture:path.split("/")[1] as any});result=v;}
  else if(path.startsWith("snapshots/")){const d=validateSnapshotDetail(value);if(d.snapshot.id!==path.split("/")[1])throw Error();result=d;}
  else if(path==="assertions"){const a=validateAssertion(value);if(a.chunk_id!==checked.chunk_id||a.source_span_id!==checked.source_span_id||a.quote!==checked.quote||a.statement!==checked.statement||a.coverage==="illustrative"||a.dataset_id!==before!.dataset.id||a.document_id!==expectedSource!.option.document_id||a.source_start!==expectedSource!.start||a.source_end!==expectedSource!.start+Array.from(checked.quote).length||a.title!==expectedSource!.option.title)throw Error();result=a;}
  else if(path==="records"||path==="reviews"){const r=validateRecord(value);if(checked.record_id&&r.id!==checked.record_id||checked.expected_revision_id&&r.revision_id===checked.expected_revision_id||r.status==="fixture_curated"||r.dataset_id!==before!.dataset.id||target&&r.revision!==target.revision+1||!target&&before!.records.some(z=>z.id===r.id))throw Error();if(path==="records"&&(r.type!==checked.type||JSON.stringify(r.data)!==JSON.stringify(checked.data)||r.status!=="proposed"||r.latest_review!==null))throw Error();if(path==="reviews"&&(!r.latest_review||r.latest_review.from_revision_id!==checked.expected_revision_id||r.latest_review.method!==checked.method||r.latest_review.decision!==checked.decision||r.latest_review.reason!==checked.reason||JSON.stringify(r.data)!==JSON.stringify(target!.data)||JSON.stringify(r.source_assertion_ids)!==JSON.stringify(target!.source_assertion_ids)||r.identity_ambiguity!==target!.identity_ambiguity))throw Error();result=r;}
  else if(path==="assessments"||path.startsWith("assessments/")){const a=validateAssessment(value);if(path==="assessments"?(a.draft_id!==checked.draft_id||a.basis!=="explicit_reassessment"):a.id!==path.split("/")[1])throw Error();result=a;}
  else {const c=validateCountValidation(value);assertCountValidationBinding(c,countBasis!,checked.text,checked.count_summary_ids);const after=await upstream(`assessments/${checked.assessment_id}`,"GET");if(!after.response.ok)return safeFailure(after.response,after.value);if(JSON.stringify(validateAssessment(after.value))!==JSON.stringify(countBasis))throw Error();result=c;}
  return Response.json(result,{status:response.status,headers:{"Cache-Control":"no-store"}});
 }catch{return error(502,"BACKEND_UNAVAILABLE","The local API did not return a valid, scope-bound registry response. Reload after checking local source eligibility.");}
}
export async function submitRegistry(request:Request,path:string,fetcher:typeof fetch=fetch){
 const host=request.headers.get("host")??new URL(request.url).host;
 if(!["127.0.0.1:3000","localhost:3000"].includes(host)||request.headers.get("origin")!==`http://${host}`)return error(403,"INVALID_ORIGIN","Use the local Evidence Workspace to edit the registry.");
 if(!route(path,"POST"))return error(400,"INVALID_REQUEST","Unknown registry route or query.");
 if(!/^application\/json(?:;|$)/i.test(request.headers.get("content-type")??""))return error(415,"INVALID_REQUEST","Provide a JSON registry request.");
 try{const bytes=await bounded(request.body,65536,AbortSignal.any([request.signal,AbortSignal.timeout(8000)]));const data=JSON.parse(new TextDecoder().decode(bytes));return proxyRegistry(path,"POST",data,fetcher,request.headers.get("idempotency-key")??undefined,request.signal);}catch(cause){return error(cause instanceof RangeError?413:400,"INVALID_REQUEST",messages.INVALID_REQUEST);}
}
