// Only fixed local brief/export routes are reachable through this proxy.
import {BRIEF_UUID,BRIEF_MAX_BYTES,parseBriefJson,validateBriefInput,validateBrief,validateBriefMutation,validateExport,validateExportMutation,assertExportBytes,assertSubmittedContent,validateResolution} from './brief-validation.ts';
import {BRIEF_ERRORS} from './brief-types.ts';
import type {BriefAction} from './brief-types';
const BASE='http://127.0.0.1:8000/api/v1/';
const ERROR_STATUS:Record<string,number>={INVALID_REQUEST:422,INVALID_ORIGIN:403,NOT_FOUND:404,IDEMPOTENCY_CONFLICT:409,REVISION_CONFLICT:409,BRIEF_LIMIT_REACHED:409,RUN_UNAVAILABLE:409,PARTIAL_ACK_REQUIRED:409,SOURCE_UNAVAILABLE:409,ILLUSTRATIVE_NOT_ALLOWED:409,VERIFICATION_REQUIRED:409,REVIEW_NOT_ALLOWED:409,CONTENT_UNAVAILABLE:409,INTEGRITY_FAILED:409,REQUEST_TOO_LARGE:413,DATABASE_UNAVAILABLE:503,OPERATION_TIMEOUT:503,INTERNAL_ERROR:503,OPERATION_RETIRED:409};
const encoder=new TextEncoder();
const messages:Record<string,string>={SOURCE_UNAVAILABLE:'A bound source is unavailable. Saved content and downloads are withheld.',REVISION_CONFLICT:'The brief changed. Reload its current revision before editing.',IDEMPOTENCY_CONFLICT:'This saved request key belongs to another operation.',VERIFICATION_REQUIRED:'Verified export requires passing checks for this exact revision.',UNVERIFIED_RUN_CONTEXT:'The original review contains unverified context.',PARTIAL_ACK_REQUIRED:'Acknowledge this partial or insufficient source review before creating a draft.',ILLUSTRATIVE_NOT_ALLOWED:'Illustrative examples cannot become research briefs.',REVIEW_NOT_ALLOWED:'Human attestation requires the current passed verification.',NOT_FOUND:'The saved brief or export was not found.',REQUEST_TOO_LARGE:'The brief request exceeds its size limit.'};
function failure(status:number,code:string,id=crypto.randomUUID()){return Response.json({code,message:messages[code]??'The brief operation could not be confirmed. Reload the saved artifact and retain its request key.',request_id:id,retryable:false},{status,headers:{'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}});}
export type BriefRoute={target:string;kind:'brief'|'export'|'resolution';id?:string;revision?:string;action?:BriefAction|'resolve'};
export function briefRoute(path:string,method:string):BriefRoute|null{
 const [pathname,query,...rest]=path.split('?');if(rest.length||query==='')return null;
 const p=pathname.split('/');if(p.some(x=>!x||x.includes('%')))return null;
 if(method==='GET'){
  if(p.length!==2||!['briefs','exports'].includes(p[0])||!BRIEF_UUID.test(p[1]))return null;
  if(query!==undefined){if(p[0]!=='briefs'||!/^revision=/.test(query))return null;const params=new URLSearchParams(query);if([...params.keys()].length!==1||params.getAll('revision').length!==1||!BRIEF_UUID.test(params.get('revision')??''))return null;return {target:`${pathname}?revision=${params.get('revision')}`,kind:'brief',id:p[1],revision:params.get('revision')!};}
  return {target:pathname,kind:p[0]==='briefs'?'brief':'export',id:p[1]};
 }
 if(query!==undefined)return null;
 if(method==='POST'&&p[0]==='brief-operations'&&p.length===3&&BRIEF_UUID.test(p[1])&&p[2]==='resolve')return {target:pathname,kind:'resolution',id:p[1],action:'resolve'};
 if(method==='POST'&&pathname==='briefs')return {target:pathname,kind:'brief',action:'create'};
 if(p[0]!=='briefs'||!BRIEF_UUID.test(p[1]??''))return null;
 if(method==='PATCH'&&p.length===2)return {target:pathname,kind:'brief',id:p[1],action:'edit'};
 if(method==='POST'&&p.length===3&&['verify','reviews','exports'].includes(p[2]))return {target:pathname,kind:p[2]==='exports'?'export':'brief',id:p[1],action:({verify:'verify',reviews:'review',exports:'export'} as const)[p[2] as 'verify'|'reviews'|'exports']};
 return null;
}
export async function boundedBriefBody(body:ReadableStream<Uint8Array>|null,maximum:number,signal:AbortSignal):Promise<Uint8Array>{
 signal.throwIfAborted();if(!body)return new Uint8Array();const reader=body.getReader(),chunks:Uint8Array[]=[];let size=0;
 const abort=()=>{void reader.cancel().catch(()=>{});};signal.addEventListener('abort',abort,{once:true});
 try{while(true){signal.throwIfAborted();const part=await reader.read();signal.throwIfAborted();if(part.done)break;size+=part.value.length;if(size>maximum)throw new RangeError('Bounded body exceeded.');chunks.push(part.value);}}
 catch(error){void reader.cancel().catch(()=>{});throw error;}finally{signal.removeEventListener('abort',abort);reader.releaseLock();}
 const result=new Uint8Array(size);let at=0;for(const chunk of chunks){result.set(chunk,at);at+=chunk.length;}return result;
}
function lengthWithin(headers:Headers,limit:number){const length=headers.get('content-length');if(length!==null&&(!/^\d{1,10}$/.test(length)||Number(length)>limit))throw new RangeError();}
export async function handleBriefRequest(request:Request,path:string,fetcher:typeof fetch=fetch){
 const route=briefRoute(path,request.method);if(!route)return failure(422,'INVALID_REQUEST');
 const signal=AbortSignal.any([request.signal,AbortSignal.timeout(35000)]);let payload:unknown,key:string|undefined;
 try{
  const origin=request.headers.get('origin'),host=request.headers.get('host')??new URL(request.url).host;
  if(!['localhost:3000','127.0.0.1:3000'].includes(host)||origin!==null&&origin!==`http://${host}`||route.action&&origin!==`http://${host}`)return failure(403,'INVALID_ORIGIN');
  if(route.action){
   key=request.headers.get('idempotency-key')??undefined;if(!key||!BRIEF_UUID.test(key)||route.kind==='resolution'&&key!==route.id)return failure(422,'INVALID_REQUEST');
   if(!/^application\/json(?:;|$)/i.test(request.headers.get('content-type')??''))return failure(422,'INVALID_REQUEST');
   lengthWithin(request.headers,32768);payload=parseBriefJson(new TextDecoder('utf-8',{fatal:true}).decode(await boundedBriefBody(request.body,32768,signal)));payload=validateBriefInput(route.action,payload);
  }
 }catch(error){return failure(error instanceof RangeError?413:422,error instanceof RangeError?'REQUEST_TOO_LARGE':'INVALID_REQUEST');}
 try{
  const response=await fetcher(new URL(route.target,BASE),{method:request.method,redirect:'error',cache:'no-store',signal,headers:{Accept:'application/json',Origin:'http://127.0.0.1:3000',...(route.action?{'Content-Type':'application/json','Idempotency-Key':key!}:{})},...(route.action?{body:JSON.stringify(payload)}:{})});
  if(response.status>=300&&response.status<400)throw Error();
  if(!/^application\/json(?:;|$)/i.test(response.headers.get('content-type')??''))throw Error();
  lengthWithin(response.headers,BRIEF_MAX_BYTES);
  const raw=parseBriefJson(new TextDecoder('utf-8',{fatal:true}).decode(await boundedBriefBody(response.body,BRIEF_MAX_BYTES,signal)));
  if(!response.ok){
   // Error text is never trusted or passed through, even when the code is valid.
   if(!raw||Object.keys(raw).sort().join(',')!=='code,message,request_id,retryable'||!BRIEF_ERRORS.includes(raw.code)||!BRIEF_UUID.test(raw.request_id)||raw.retryable!==false||ERROR_STATUS[raw.code]!==response.status)throw Error();
   return failure(response.status,raw.code,raw.request_id);
  }
  let result:unknown;
  if(route.kind==='resolution'){if(response.status!==200)throw Error();result=validateResolution(raw,{...(payload as any),key:route.id!});}
  else if(route.kind==='export'){
   const body=payload as any;
   if(route.action){const x=validateExportMutation(raw,{briefId:route.id,revisionId:body.expected_revision_id,format:body.format,mode:body.mode});if(response.status!==(x.reused?200:201))throw Error();if(x.export.availability==='available')await assertExportBytes(x.export);result=x;}
   else {if(response.status!==200)throw Error();const x=validateExport(raw,{id:route.id});if(x.availability==='available')await assertExportBytes(x);result=x;}
  }else if(route.action){
   const body=payload as any,x=validateBriefMutation(raw,{id:route.id,runId:route.action==='create'?body.run_id:undefined});
   if(response.status!==(route.action==='create'&&!x.reused?201:200))throw Error();
   if(['create','edit'].includes(route.action))assertSubmittedContent(x.brief,body);
   if(route.action==='create'&&(x.brief.revision!==1||!x.reused&&x.brief.status!=='draft'))throw Error();
   if(route.action==='edit'&&(x.brief.revision_id===body.expected_revision_id||!x.reused&&x.brief.status!=='draft'||!x.brief.history.some(r=>r.id===x.brief.revision_id&&r.parent_revision_id===body.expected_revision_id)))throw Error();
   if(['verify','review'].includes(route.action)&&x.brief.revision_id!==body.expected_revision_id)throw Error();
   if(route.action==='review'&&x.brief.availability==='available'&&(x.brief.status!=='reviewed'||x.brief.review?.verification_id!==body.verification_id))throw Error();
   result=x;
  }else {if(response.status!==200)throw Error();result=validateBrief(raw,{id:route.id,revisionId:route.revision});}
  signal.throwIfAborted();const encoded=JSON.stringify(result);if(encoder.encode(encoded).length>BRIEF_MAX_BYTES)throw Error();
  return new Response(encoded,{status:response.status,headers:{'Content-Type':'application/json','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}});
 }catch{return failure(502,'BACKEND_UNAVAILABLE');}
}
