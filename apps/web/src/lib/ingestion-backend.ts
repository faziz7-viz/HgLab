// Fixed local API boundary. This module is imported only by server routes.
import { chunkBuildResponse, chunkSetPageResponse, chunkPageResponse, chunkDetailResponse, validateChunkResponseRequest } from "./chunking-validation.ts";
import {REMOVAL_ERRORS,validateRemovalError,validateRemovalJob,validateRemovalRequest,validRemovalId} from "./removal-contract.ts";
import type {RemovalRequest} from "./removal-contract";
import {parseBriefJson as parseClosedJson} from "./brief-validation.ts";
import {sourceTypes,validateMetadataCorrection,validateMetadataReceipt,validateReviewedMetadata} from "./metadata-correction.ts";
import type {MetadataCorrection} from "./metadata-correction";
import {documentAccessLevels,documentStates,indexStates,type DocumentSummary} from "./ingestion.ts";
import {libraryPopulations,matchesLibraryMetadata,validLibraryYear,type LibraryFilters} from "./source-library.ts";
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const HASH=/^[a-f0-9]{64}$/;
const SECRET=/sk-(?:proj-)?[A-Za-z0-9_-]{20,}|lsv2_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|M0[13]_FAKE_SECRET_DO_NOT_SEND/;
const MAX_PDF=25*1024*1024,MAX_JSON=300000,MAX_RESPONSE=2000000;
const messages:Record<string,string>={NOT_FOUND:"Source or import job not found.",INVALID_REQUEST:"Check the import fields and rights confirmation.",VALIDATION_ERROR:"Check the import fields and rights confirmation.",DATABASE_UNAVAILABLE:"The local source store is unavailable.",IDEMPOTENCY_CONFLICT:"This request key was already used with different content. Start a new import.",RETRY_NOT_ALLOWED:"This import is not eligible for another retry.",SOURCE_NOT_ALLOWED:"This source is not permitted for public import.",UNSUPPORTED_FORMAT:"This file format is not supported.",FILE_TOO_LARGE:"The source exceeds the 25 MB limit.",IMPORT_UNAVAILABLE:"The import could not be completed.",METADATA_CONFLICT:"Source identifiers disagree and need review.",NOT_RETRYABLE:"This import cannot be retried.",INVALID_IDEMPOTENCY_KEY:"Start a new import request.",PAYLOAD_TOO_LARGE:"The import is too large.",UNSUPPORTED_MEDIA_TYPE:"Use JSON or a PDF upload."};
Object.assign(messages,{URL_NOT_ALLOWED:"This public source URL is not allowed.",FETCH_FAILED:"The public source could not be acquired.",TOO_LARGE:"The source exceeds the 25 MB limit.",UNSUPPORTED_TYPE:"Use permitted XML or a readable PDF.",UNREADABLE_SOURCE:"This source has no readable text. OCR is not available.",PARSE_FAILED:"The parser could not safely read this source.",SECRET_CONTENT:"The source contains content that cannot be imported.",RIGHTS_REVIEW_REQUIRED:"Reuse rights need review before this source can be used.",WORKER_FAILED:"The import worker could not complete this attempt."});
Object.assign(messages,{LOOKUP_UNSUPPORTED:"Use a DOI, PubMed, PMC or Europe PMC article link. For other publisher pages, copy the paper's DOI link.",LOOKUP_NOT_FOUND:"No matching paper was found. Check the link or try its DOI or PubMed link.",LOOKUP_UNAVAILABLE:"Paper details could not be retrieved. Try the lookup again shortly.",LOOKUP_AMBIGUOUS:"This link did not identify one matching paper. Try its PubMed or PMC article link.",LOOKUP_EXPIRED:"These paper details have expired. Look up the link again before importing.",LOOKUP_MISMATCH:"The paper details or license differ from the lookup. Look up the link again or use manual import to record corrections."});
Object.assign(messages,{CHUNK_NOT_ELIGIBLE:"This version needs parsed text and recorded reuse rights before chunks can be built.",CHUNK_SOURCE_INVALID:"The saved source could not be verified. Review this version before building chunks.",CHUNK_LIMIT_EXCEEDED:"This source exceeds the local chunk preview limits.",CHUNK_UNAVAILABLE:"The local chunk store is unavailable. Try again shortly."});
function error(status:number,code:string,message:string,request_id=crypto.randomUUID(),retryable=status>=500){return Response.json({code,message,request_id,retryable},{status,headers:{"Cache-Control":"no-store"}});}
function obj(v:unknown):Record<string,unknown>{if(!v||typeof v!=="object"||Array.isArray(v))throw Error();return v as Record<string,unknown>;}
type Check=(v:unknown)=>unknown;
const str=(max=2000):Check=>v=>{if(typeof v!=="string"||v.length>max&&Array.from(v).length>max||SECRET.test(v)||v.includes("\0"))throw Error();return v;};
const id:Check=v=>{if(typeof v!=="string"||!UUID.test(v))throw Error();return v;};
const hash:Check=v=>{if(typeof v!=="string"||!HASH.test(v))throw Error();return v;};
const bool:Check=v=>{if(typeof v!=="boolean")throw Error();return v;};
const num:Check=v=>{if(typeof v!=="number"||!Number.isFinite(v)||v<0)throw Error();return v;};
const date:Check=v=>{if(typeof v!=="string"||!/^\d{4}-\d\d-\d\dT/.test(v)||!Number.isFinite(Date.parse(v)))throw Error();return v;};
const nullable=(check:Check):Check=>v=>v===null?null:check(v);
const one=(values:readonly unknown[]):Check=>v=>{if(!values.includes(v))throw Error();return v;};
const array=(check:Check,max=5000):Check=>v=>{if(!Array.isArray(v)||v.length>max)throw Error();return v.map(check);};
const shape=(fields:Record<string,Check>):Check=>v=>{const input=obj(v);return Object.fromEntries(Object.entries(fields).map(([key,check])=>[key,check(input[key])]));};
const metadata=shape({title:nullable(str(1000)),authors:array(str(1000),150),publication_year:nullable(num),doi:nullable(str(200)),pmid:nullable(str(12)),pmcid:nullable(str(200)),canonical_url:nullable(str()),source_type:one(["primary_research","review","abstract","supplement","unknown"]),publication_status:one(["not_checked","no_notice_in_checked_record","correction_notice","retraction_notice","expression_of_concern"]),status_checked_at:nullable(date),status_check_note:nullable(str(1500))});
const rights=shape({license_label:str(200),license_url:nullable(str()),evidence_url:nullable(str()),statement:str(),reuse_permitted:bool});
const rightsProvenance=shape({asserted:rights,observed_license_label:nullable(str()),observed_license_url:nullable(str()),status:one(["recorded","review_required"])});
const publicUrl:Check=v=>{if(!validUrl(v)||SECRET.test(String(v)))throw Error();return v;};
const lookupShape=shape({lookup_id:id,input_url:publicUrl,metadata,rights,source_url:nullable(publicUrl),availability:one(["full_text_candidate","citation_only","rights_review"]),checked_at:date,expires_at:date,provider_url:publicUrl,warnings:array(str(),100)});
const lookupPreview:Check=v=>{const result=obj(lookupShape(v));if(obj(result.rights).reuse_permitted!==false||Date.parse(String(result.expires_at))<=Date.parse(String(result.checked_at)))throw Error();for(const name of ["license_url","evidence_url"]){const value=obj(result.rights)[name];if(value!==null&&!validUrl(value))throw Error();}if(result.availability==="full_text_candidate"&&(result.source_url===null||!obj(result.rights).evidence_url||obj(result.rights).license_label==="Unknown"))throw Error();return result;};
const currentMetadata:Check=v=>({...obj(metadata(v)),...validateReviewedMetadata(v,true)});
const summaryFields=shape({id,workspace_id:id,metadata:currentMetadata,identity_status:one(["verified","unverified","needs_review"]),state:one(documentStates),warnings:array(str()),created_at:date,indexing_status:one(indexStates),last_indexed_version_id:nullable(id),latest_version_id:nullable(id),latest_version_access_level:nullable(one(documentAccessLevels)),latest_job_id:v=>v===undefined?null:nullable(id)(v),metadata_revision_id:nullable(id)});
const summary:Check=v=>{
  const result=summaryFields(v) as DocumentSummary;
  const {latest_version_id,latest_version_access_level,last_indexed_version_id,indexing_status}=result;
  if((latest_version_id===null)!==(latest_version_access_level===null)||last_indexed_version_id&&!latest_version_id)throw Error();
  if(indexing_status==="not_started"&&last_indexed_version_id||indexing_status==="indexed"&&(!last_indexed_version_id||latest_version_access_level==="metadata_only"))throw Error();
  return result;
};
const version=shape({metadata,metadata_provenance:shape({submitted:metadata,extracted:metadata,conflicts:array(str()),rights:nullable(rightsProvenance),lookup:v=>v===undefined?null:nullable(lookupPreview)(v)}),id,workspace_id:id,document_id:id,content_hash:hash,artifact_uri:v=>{const s=str(80)(v) as string;if(!/^sha256:[a-f0-9]{64}$/.test(s))throw Error();return s;},acquired_at:date,source_url:nullable(str()),access_level:one(["full_text","abstract_only","metadata_only"]),rights,rights_status:one(["recorded","review_required"]),parser_version:str(200),parse_status:str(100),warnings:array(str()),supplements:array(shape({label:str(),href:str(),acquired:one([false])})),metadata_revision_id:nullable(id),parsed_artifact_hash:nullable(hash),raw_text_hash:nullable(hash)});
const span=shape({id,workspace_id:id,document_version_id:id,parsed_artifact_hash:hash,section_path:array(str(),30),kind:one(["paragraph","abstract","caption","table","heading"]),paragraph_id:nullable(str()),page_label:nullable(str()),table_id:nullable(str()),char_start:num,char_end:num,raw_text:str(200000),normalized_text:str(200000),normalized_text_hash:hash,locator_quality:one(["section_paragraph","page","abstract","metadata_only"]),table_rows:nullable(array(array(str(20000),100),1000))});
const jobStatus=one(["received","running","succeeded","needs_review","quarantined","failed"]);
const jobShape=shape({id,document_id:id,status:jobStatus,stage:str(100),attempt:num,max_attempts:num,retryable:bool,error_code:nullable(str(100)),error_message:nullable(str()),trace_id:id,trace_delivery_status:one(["disabled","pending","submitted","failed"]),duplicate:bool,version_id:nullable(id),events:array(shape({stage:str(100),status:str(100),started_at:date,ended_at:nullable(date),elapsed_ms:nullable(num),error_code:nullable(str(100))}),100)});
const job:Check=v=>{const result=obj(jobShape(v));if(result.error_code!==null)result.error_message=messages[String(result.error_code)]??"Import stopped safely. Inspect source warnings and local job details.";else result.error_message=null;return result;};
const page=(check:Check)=>shape({items:array(check,100),next_cursor:nullable(str(500))});
function route(path:string,method:"GET"|"POST"):{path:string;check:Check}|null {
  if(path.length>4000||path.includes("#"))return null;
  const [pathname,query]=path.split("?");if(path.split("?").length>2)return null;
  const parts=pathname.split("/");const params=new URLSearchParams(query);
  let check:Check,allowed:string[]=[];
  if(pathname==="documents"&&method==="POST")check=shape({document_id:id,job_id:id,status:jobStatus,reused_request:v=>v===undefined?false:bool(v),status_url:v=>{if(typeof v!=="string"||!/^\/api\/v1\/jobs\/[a-f0-9-]{36}$/.test(v))throw Error();return v;}});
  else if(pathname==="documents"){
    allowed=["cursor","limit","q","status","publication_year","source_type","human_status"];
    const scope={status:params.get("status")??"",publication_year:params.get("publication_year")??"",source_type:params.get("source_type")??"",human_status:params.get("human_status")??""} as Omit<LibraryFilters,"q">;
    const documentPage=page(summary);
    check=v=>{
      const result=obj(documentPage(v)),items=result.items as DocumentSummary[];
      const limit=Number(params.get("limit")??20);
      const cursor=nullable(id)(result.next_cursor);
      if(items.length>limit||cursor!==null&&cursor!==items.at(-1)?.id||items.some(item=>!matchesLibraryMetadata(item,scope))||new Set(items.map(item=>item.id)).size!==items.length)throw Error();
      return result;
    };
  }
  else if(parts[0]==="documents"&&UUID.test(parts[1]??"")&&method==="GET"&&parts.length===2){check=shape({document:summary,versions:array(version,100)});}
  else if(parts[0]==="documents"&&UUID.test(parts[1]??"")&&method==="GET"&&parts[2]==="spans"&&parts.length===3){check=page(span);allowed=["version_id","cursor","limit"];}
  else if(parts[0]==="documents"&&UUID.test(parts[1]??"")&&parts[2]==="chunk-sets"&&parts.length===3){check=method==="POST"?chunkBuildResponse:chunkSetPageResponse;allowed=method==="GET"?["version_id"]:[];if(method==="GET"&&!params.has("version_id"))return null;}
  else if(parts[0]==="chunk-sets"&&UUID.test(parts[1]??"")&&parts[2]==="chunks"&&parts.length===3&&method==="GET"){check=chunkPageResponse;allowed=["cursor","limit"];const cursor=params.get("cursor");if(cursor!==null&&(!/^\d+$/.test(cursor)||Number(cursor)>5000))return null;}
  else if(parts[0]==="chunks"&&UUID.test(parts[1]??"")&&parts.length===2&&method==="GET"){check=chunkDetailResponse;}
  else if(parts[0]==="jobs"&&UUID.test(parts[1]??"")&&((parts.length===2&&method==="GET")||(parts.length===3&&parts[2]==="retry"&&method==="POST"))){check=job;}
  else if(parts[0]==="sources"&&parts[1]==="spans"&&UUID.test(parts[2]??"")&&parts.length===3&&method==="GET"){check=span;}
  else if(pathname==="sources/lookup"&&method==="POST"){check=lookupPreview;}
  else return null;
  for(const [key,value]of params){
    if(!allowed.includes(key)||params.getAll(key).length!==1||value.length>500||SECRET.test(value))return null;
    if(key==="q"&&value.length>200||key==="limit"&&(!/^\d+$/.test(value)||+value<1||+value>100))return null;
    if(key==="version_id"&&!UUID.test(value)||key==="status"&&!documentStates.some(status=>status===value))return null;
    if(pathname==="documents"&&key==="cursor"&&!UUID.test(value))return null;
    if(key==="publication_year"&&!validLibraryYear(value)||key==="source_type"&&!sourceTypes.some(type=>type===value)||key==="human_status"&&!libraryPopulations.some(population=>population===value))return null;
  }
  return {path:pathname+(params.size?`?${params}`:""),check};
}
async function boundedBody(body:ReadableStream<Uint8Array>|null,max:number,signal=AbortSignal.timeout(8000)):Promise<Uint8Array>{
  signal.throwIfAborted();
  if(!body)return new Uint8Array();
  const reader=body.getReader(),chunks:Uint8Array[]=[];
  let size=0;
  let abort:()=>void=()=>{};
  const cancelled=new Promise<never>((_resolve,reject)=>{abort=()=>reject(new Error("Request cancelled"));signal.addEventListener("abort",abort,{once:true});});
  try{
    while(true){
      const value=await Promise.race([reader.read(),cancelled]);
      if(value.done)break;
      size+=value.value.byteLength;
      if(size>max)throw new RangeError();
      chunks.push(value.value);
    }
  }catch(cause){void reader.cancel().catch(()=>{});throw cause;}
  finally{signal.removeEventListener("abort",abort);reader.releaseLock();}
  const result=new Uint8Array(size);let offset=0;
  for(const chunk of chunks){result.set(chunk,offset);offset+=chunk.length;}
  return result;
}
function localApi(base:string){
  const upstream=new URL(base);
  if(upstream.protocol!=="http:"||!["127.0.0.1","localhost","[::1]"].includes(upstream.hostname)||upstream.username||upstream.password||upstream.search||upstream.hash||upstream.pathname!=="/")throw Error();
  return upstream;
}
export async function proxyIngestion(path:string,method:"GET"|"POST",body?:unknown,fetcher:typeof fetch=fetch,base=process.env.API_BASE_URL??"http://127.0.0.1:8000",key?:string){
  const target=route(path,method);if(!target)return error(400,"INVALID_REQUEST","Unknown source route or query.");
  let upstream:URL;try{upstream=localApi(base);}catch{return error(503,"INVALID_CONFIGURATION","The local API address is not configured correctly.");}
  try {const multipart=body instanceof FormData;const headers:Record<string,string>={Accept:"application/json"};if(!multipart)headers["Content-Type"]="application/json";if(key)headers["Idempotency-Key"]=key;
    const response=await fetcher(new URL(`/api/v1/${target.path}`,upstream),{method,headers,...(method==="POST"&&body!==undefined?{body:multipart?body:JSON.stringify(body)}:{}),redirect:"error",cache:"no-store",signal:AbortSignal.timeout(path==="sources/lookup"||method==="POST"&&path.endsWith("/chunk-sets")?35000:12000)});
    const bytes=await boundedBody(response.body,MAX_RESPONSE);const data=JSON.parse(new TextDecoder().decode(bytes));
    if(!response.ok){const value=obj(data);if(!messages[String(value.code)]||typeof value.request_id!=="string"||!UUID.test(value.request_id)||typeof value.retryable!=="boolean"||![400,404,409,413,415,422,429,500,503].includes(response.status))throw Error();return error(response.status,String(value.code),messages[String(value.code)],value.request_id,value.retryable);}
    if(response.status!==(method==="POST"&&path==="documents"?202:200))throw Error();const checked=obj(target.check(data));if(method==="POST"&&path==="documents"&&checked.status_url!==`/api/v1/jobs/${checked.job_id}`)throw Error();validateChunkResponseRequest(target.path,method,checked,body);return Response.json(checked,{status:response.status,headers:{"Cache-Control":"no-store"}});
  }catch{return error(502,"BACKEND_UNAVAILABLE","The local API did not return a valid source response. Check that it is running.");}
}
function sameOrigin(request:Request){const host=request.headers.get("host")??new URL(request.url).host;return ["127.0.0.1:3000","localhost:3000"].includes(host)&&request.headers.get("origin")===`http://${host}`;}
const metadataErrors={
  NOT_FOUND:[404,"This source is unavailable."],
  METADATA_REVISION_CONFLICT:[409,"The current metadata changed. Load the latest revision."],
  METADATA_IDENTITY_CONFLICT:[409,"Another source already uses one of these identifiers."],
  IDEMPOTENCY_CONFLICT:[409,"This correction key already belongs to different metadata."],
  INVALID_REQUEST:[422,"Check that the replacement changes the current metadata and includes any required publication-status check."],
  DATABASE_UNAVAILABLE:[503,"The local source store is unavailable."],
} as const;
export async function submitMetadataCorrection(request:Request,documentId:string,fetcher:typeof fetch=fetch,base=process.env.API_BASE_URL??"http://127.0.0.1:8000"){
  if(!sameOrigin(request))return error(403,"INVALID_ORIGIN","Use the local Library to correct source metadata.");
  const key=request.headers.get("idempotency-key"),url=new URL(request.url);
  const invalid=()=>error(422,"INVALID_REQUEST","Provide the current revision, full replacement metadata, and a correction reason.");
  if(request.method!=="PATCH"||url.search||!UUID.test(documentId)||!key||!UUID.test(key))return invalid();
  if(!/^application\/json(?:\s*;|$)/i.test(request.headers.get("content-type")??""))return error(415,"INVALID_REQUEST","Provide the metadata correction as JSON.");
  const signal=AbortSignal.any([request.signal,AbortSignal.timeout(12000)]);
  let correction:MetadataCorrection;
  try{
    const bytes=await boundedBody(request.body,MAX_JSON,signal);
    correction=validateMetadataCorrection(parseClosedJson(new TextDecoder("utf-8",{fatal:true}).decode(bytes)));
  }catch(cause){return cause instanceof RangeError?error(413,"INVALID_REQUEST","The metadata correction is too large."):invalid();}
  try{
    const response=await fetcher(new URL(`/api/v1/documents/${documentId}`,localApi(base)),{
      method:"PATCH",headers:{Accept:"application/json","Content-Type":"application/json","Idempotency-Key":key,Origin:request.headers.get("origin")!},
      body:JSON.stringify(correction),signal,redirect:"error",cache:"no-store",
    });
    if(!/^application\/json(?:\s*;|$)/i.test(response.headers.get("content-type")??""))throw Error();
    const wire=parseClosedJson(new TextDecoder("utf-8",{fatal:true}).decode(await boundedBody(response.body,8192,signal)));
    if(!response.ok){
      const value=obj(wire),code=value.code;
      if(Object.keys(value).sort().join(",")!=="code,message,request_id,retryable"||typeof code!=="string"||!Object.hasOwn(metadataErrors,code)||typeof value.request_id!=="string"||!UUID.test(value.request_id)||typeof value.retryable!=="boolean"||typeof value.message!=="string")throw Error();
      const [status,message]=metadataErrors[code as keyof typeof metadataErrors];
      if(response.status!==status)throw Error();
      return error(status,code,message,value.request_id,value.retryable);
    }
    if(response.status!==200)throw Error();
    const receipt=validateMetadataReceipt(wire,documentId,correction.expected_metadata_revision_id);
    return Response.json(receipt,{headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
  }catch{return error(502,"BACKEND_UNAVAILABLE","The local API did not return a valid metadata correction response.");}
}
function validUrl(value:unknown){if(typeof value!=="string"||value.length>2000)return false;try{const url=new URL(value);return url.protocol==="https:"&&!url.username&&!url.password&&(!url.port||url.port==="443");}catch{return false;}}
function validInput(value:unknown,upload=false){try{const input=obj(value);if(Object.keys(input).some(k=>!["kind","source_url","metadata","rights","public_confirmed","abstract_text","preset_id","lookup_id"].includes(k))||SECRET.test(JSON.stringify(input)))return false;if(input.lookup_id!==undefined&&(typeof input.lookup_id!=="string"||!UUID.test(input.lookup_id)||!["url","identifier"].includes(String(input.kind))))return false;if(input.kind==="preset")return input.preset_id==="hsd17b13-first"&&!upload;if(!["url","upload","abstract","identifier"].includes(String(input.kind))||(input.kind==="upload")!==upload)return false;
  const meta=input.metadata===undefined?{}:obj(input.metadata);if(Object.keys(meta).some(k=>!["title","authors","publication_year","doi","pmid","pmcid","canonical_url","source_type","publication_status","status_checked_at","status_check_note"].includes(k)))return false;
  if(input.kind==="identifier")return [meta.doi,meta.pmid,meta.pmcid].some(v=>typeof v==="string"&&v.length>0)&&!input.abstract_text;
  const rights=obj(input.rights);if(Object.keys(rights).some(k=>!["license_label","license_url","evidence_url","statement","reuse_permitted"].includes(k)))return false;
  return input.public_confirmed===true&&rights.reuse_permitted===true&&typeof rights.license_label==="string"&&rights.license_label.trim()!==""&&rights.license_label!=="Unknown"&&validUrl(rights.evidence_url)&&validUrl(input.source_url)&&(input.kind==="abstract"?typeof input.abstract_text==="string"&&input.abstract_text.trim().length>0&&input.abstract_text.length<=100000:input.abstract_text===undefined);
}catch{return false;}}
export async function submitImport(request:Request,fetcher:typeof fetch=fetch){
  if(!sameOrigin(request))return error(403,"INVALID_ORIGIN","Use this Library page to import a source.");
  const key=request.headers.get("idempotency-key");if(!key||!UUID.test(key))return error(400,"INVALID_REQUEST","Start a new import request.");
  const type=request.headers.get("content-type")??"";const multipart=type.startsWith("multipart/form-data;");if(!multipart&&!/^application\/json(?:;|$)/i.test(type))return error(415,"INVALID_REQUEST","Use JSON or a PDF upload.");
  try{const bytes=await boundedBody(request.body,multipart?MAX_PDF+MAX_JSON:MAX_JSON,AbortSignal.any([request.signal,AbortSignal.timeout(8000)]));let body:unknown;
    if(multipart){const form=await new Response(bytes.buffer as ArrayBuffer,{headers:{"content-type":type}}).formData();const meta=form.get("metadata"),file=form.get("file");if(file instanceof File&&file.size>MAX_PDF)return error(413,"INVALID_REQUEST","The PDF exceeds the 25 MB limit.");if([...form.keys()].length!==2||typeof meta!=="string"||meta.length>MAX_JSON||!(file instanceof File)||file.size>MAX_PDF||file.size===0||!file.name.toLowerCase().endsWith(".pdf")||!["application/pdf",""].includes(file.type)||!validInput(JSON.parse(meta),true))return error(400,"INVALID_REQUEST","Provide a PDF and complete public-source and rights metadata.");body=form;
    }else{body=JSON.parse(new TextDecoder().decode(bytes));if(!validInput(body))return error(400,"INVALID_REQUEST","Check the import fields and rights confirmation.");}
    return proxyIngestion("documents","POST",body,fetcher,undefined,key);
  }catch(cause){return cause instanceof RangeError?error(413,"INVALID_REQUEST","The import exceeds its size limit."):error(400,"INVALID_REQUEST","Check the import format and required fields.");}
}
export async function submitRetry(request:Request,jobId:string,fetcher:typeof fetch=fetch){if(!sameOrigin(request))return error(403,"INVALID_ORIGIN","Use this Library page to retry an import.");if(!UUID.test(jobId))return error(400,"INVALID_REQUEST","Unknown import job.");try{const bytes=await boundedBody(request.body,512,AbortSignal.any([request.signal,AbortSignal.timeout(8000)]));if(bytes.length&&new TextDecoder().decode(bytes)!=="{}")return error(400,"INVALID_REQUEST","Retry does not accept import data.");}catch{return error(413,"INVALID_REQUEST","Retry request is too large.");}return proxyIngestion(`jobs/${jobId}/retry`,"POST",undefined,fetcher);}

export async function submitLookup(request:Request,fetcher:typeof fetch=fetch){
  if(!sameOrigin(request))return error(403,"INVALID_ORIGIN","Use this Library page to look up a paper.");
  if(!/^application\/json(?:;|$)/i.test(request.headers.get("content-type")??""))return error(415,"INVALID_REQUEST","Provide a paper link as JSON.");
  try{
    const bytes=await boundedBody(request.body,4096,AbortSignal.any([request.signal,AbortSignal.timeout(8000)]));
    const input=obj(JSON.parse(new TextDecoder().decode(bytes)));
    if(Object.keys(input).length!==1||!validUrl(input.url)||SECRET.test(String(input.url)))return error(400,"INVALID_REQUEST","Paste a public HTTPS paper link without account details.");
    return proxyIngestion("sources/lookup","POST",{url:input.url},fetcher);
  }catch(cause){return cause instanceof RangeError?error(413,"INVALID_REQUEST","The paper link request is too large."):error(400,"INVALID_REQUEST","Paste a public HTTPS paper link.");}
}

export async function submitChunkBuild(request:Request,documentId:string,fetcher:typeof fetch=fetch){
  if(!sameOrigin(request))return error(403,"INVALID_ORIGIN","Use this Library page to build chunks.");
  if(!UUID.test(documentId))return error(400,"INVALID_REQUEST","Choose a saved document version.");
  if(!/^application\/json(?:;|$)/i.test(request.headers.get("content-type")??""))return error(415,"INVALID_REQUEST","Provide a chunk configuration as JSON.");
  try{
    const bytes=await boundedBody(request.body,4096,AbortSignal.any([request.signal,AbortSignal.timeout(8000)]));
    const input=obj(JSON.parse(new TextDecoder().decode(bytes)));
    if(Object.keys(input).some(key=>!["version_id","config"].includes(key))||typeof input.version_id!=="string"||!UUID.test(input.version_id))throw Error();
    const config=input.config===undefined?{}:obj(input.config);
    const max=config.max_tokens??500,overlap=config.overlap_tokens??75;
    if(Object.keys(config).some(key=>!["max_tokens","overlap_tokens"].includes(key))||
       ("max_tokens" in config&&config.max_tokens===null)||("overlap_tokens" in config&&config.overlap_tokens===null)||
       typeof max!=="number"||!Number.isInteger(max)||max<100||max>1000||
       typeof overlap!=="number"||!Number.isInteger(overlap)||overlap<0||overlap>200||overlap>=max)throw Error();
    return proxyIngestion(`documents/${documentId}/chunk-sets`,"POST",{version_id:input.version_id,config:{max_tokens:max,overlap_tokens:overlap}},fetcher);
  }catch(cause){return cause instanceof RangeError?error(413,"INVALID_REQUEST","The chunk configuration is too large."):error(400,"INVALID_REQUEST","Use a saved version, 100–1,000 tokens, and an overlap of 0–200 smaller than the chunk size.");}
}


type RemovalAction="remove"|"status"|"retry";
export async function handleRemovalRequest(request:Request,id:string,action:RemovalAction,fetcher:typeof fetch=fetch,base=process.env.API_BASE_URL??"http://127.0.0.1:8000"){
  const url=new URL(request.url),host=request.headers.get("host")??url.host,origin=request.headers.get("origin");
  const method=action==="status"?"GET":"POST";
  function invalid(){return error(422,"INVALID_REQUEST",REMOVAL_ERRORS.INVALID_REQUEST.message);}
  if(!["127.0.0.1:3000","localhost:3000"].includes(host)||origin!==null&&origin!==`http://${host}`||method==="POST"&&!sameOrigin(request)){
    return error(403,"INVALID_ORIGIN",REMOVAL_ERRORS.INVALID_ORIGIN.message);
  }
  if(request.method!==method||url.search||!validRemovalId(id))return invalid();
  const signal=AbortSignal.any([request.signal,AbortSignal.timeout(12000)]);
  let confirmation:RemovalRequest|undefined,key:string|undefined;
  if(method==="POST"){
    try{
      const bytes=await boundedBody(request.body,512,signal);
      if(action==="remove"){
        const header=request.headers.get("idempotency-key");
        if(!validRemovalId(header)||!/^application\/json(?:\s*;|$)/i.test(request.headers.get("content-type")??""))return invalid();
        key=header;
        confirmation=validateRemovalRequest(parseClosedJson(new TextDecoder("utf-8",{fatal:true}).decode(bytes)),id);
      }else if(bytes.length)return invalid();
    }catch{return invalid();}
  }
  try{
    const upstream=localApi(base);
    const path=action==="remove"?`documents/${id}/remove`:`removals/${id}${action==="retry"?"/retry":""}`;
    const response=await fetcher(new URL(`/api/v1/${path}`,upstream),{
      method,cache:"no-store",redirect:"error",signal,headers:{Accept:"application/json",...(method==="POST"&&origin?{Origin:origin}:{}),...(key?{"Content-Type":"application/json","Idempotency-Key":key}:{})},
      ...(confirmation?{body:JSON.stringify(confirmation)}:{}),
    });
    if(!/^application\/json(?:\s*;|$)/i.test(response.headers.get("content-type")??""))throw Error();
    const wire=parseClosedJson(new TextDecoder("utf-8",{fatal:true}).decode(await boundedBody(response.body,8192,signal)));
    if(!response.ok){const safe=validateRemovalError(wire,response.status);return error(response.status,safe.code,safe.message,safe.request_id,safe.retryable);}
    const expected=action==="status"?200:202;
    if(response.status!==expected)throw Error();
    const job=validateRemovalJob(wire,confirmation?{request:confirmation}:{jobId:id});
    return Response.json(job,{status:expected,headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
  }catch{return error(502,"BACKEND_UNAVAILABLE",REMOVAL_ERRORS.BACKEND_UNAVAILABLE.message);}
}
