// Server-only fixed loopback routes. Provider responses never pass through unchecked.
import {UUID} from './retrieval-validation.ts';
import {RUN_ERRORS,terminalRun} from './run-types.ts';
import {validateRun,validateRunEnvelope,validateRunRequest,validateRunEvidence,validateRunOverlap,validateRunEvent,assertRunInputHashes} from './run-validation.ts';
import {validateSnapshotDetail} from './registry-validation.ts';
import {MAX_FILTERED_REQUEST_BYTES} from './hybrid-validation.ts';
import type {RunErrorCode} from './run-types';

const BASE='http://127.0.0.1:8000/api/v1/';
const ENCODER=new TextEncoder();
const MAX_ENVELOPE_BYTES=65_536;
const MAX_RUN_VIEW_BYTES=1_000_000;
const MAX_RUN_EVIDENCE_BYTES=3_000_000;
const MAX_RUN_OVERLAP_BYTES=6_100_000;
const MESSAGES:Partial<Record<RunErrorCode,string>>={
 INVALID_REQUEST:'Check the question, saved corpus and review settings.',
 REQUEST_TOO_LARGE:'The review request exceeds its size limit.',
 ENRICHMENT_NOT_ENABLED:'External enrichment is not enabled for this review.',
 SOURCE_UNAVAILABLE:'A source is unavailable. Reload the saved scope.',
 REGISTRY_SOURCE_UNAVAILABLE:'The saved registry source is unavailable.',
 PROVIDER_OUTCOME_UNKNOWN:'A provider request has an uncertain outcome. It cannot be repeated automatically.',
 RUN_NOT_RESUMABLE:'This review cannot safely resume.',
 RUN_DEADLINE_EXCEEDED:'The review reached its execution deadline.',
 RUN_CONCURRENCY_LIMIT:'The active review limit has been reached.',
 RUN_BUDGET_EXCEEDED:'The review budget does not admit this work.',
 DAILY_BUDGET_EXCEEDED:'The daily budget does not admit this work.',
};
function error(status:number,code:string,message?:string,retryable=false,request_id=crypto.randomUUID()){
 return Response.json({code,message:message??MESSAGES[code as RunErrorCode]??'The review operation could not complete. Inspect its saved status.',retryable,request_id},{status,headers:{'Cache-Control':'no-store'}});
}
function route(path:string,method:string){
 const p=path.split('/');
 if(method==='POST')return path===''||p.length===2&&UUID.test(p[0])&&['cancel','resume'].includes(p[1]);
 return method==='GET'&&UUID.test(p[0])&&(p.length===1||p.length===2&&['evidence','overlap'].includes(p[1]));
}
async function bounded(body:ReadableStream<Uint8Array>|null,max:number,signal:AbortSignal){
 signal.throwIfAborted();if(!body)return new Uint8Array();
 const reader=body.getReader(),chunks:Uint8Array[]=[];let size=0;
 const abort=()=>{void reader.cancel().catch(()=>{});};signal.addEventListener('abort',abort,{once:true});
 try{while(true){signal.throwIfAborted();const part=await reader.read();if(part.done)break;size+=part.value.byteLength;if(size>max)throw new RangeError();chunks.push(part.value);}}
 catch(e){void reader.cancel().catch(()=>{});throw e;}
 finally{signal.removeEventListener('abort',abort);reader.releaseLock();}
 signal.throwIfAborted();const bytes=new Uint8Array(size);let at=0;for(const c of chunks){bytes.set(c,at);at+=c.length;}return bytes;
}
function safeFailure(value:any,status:number,headers?:Headers){
 if(!value||Object.keys(value).sort().join(',')!=='code,message,request_id,retryable'||!RUN_ERRORS.includes(value.code)||!UUID.test(value.request_id)||typeof value.retryable!=='boolean'||![404,409,413,422,429,503].includes(status))throw Error();
 const result=error(status,value.code,undefined,value.retryable,value.request_id);const retry=headers?.get('Retry-After');if(status===429&&retry&&/^\d{1,5}$/.test(retry)&&Number(retry)<=86400)result.headers.set('Retry-After',retry);return result;
}

export async function proxyRun(path:string,method:'GET'|'POST',body?:unknown,fetcher:typeof fetch=fetch,key?:string,signal?:AbortSignal){
 if(!route(path,method))return error(422,'INVALID_REQUEST');
 let checked:unknown;
 try{
  if(method==='POST'){
   if(path===''){checked=validateRunRequest(body);if(!key||!UUID.test(key))throw Error();}
   else {if(body!==undefined)throw Error();if(path.endsWith('/resume')&&(!key||!UUID.test(key)))throw Error();}
  }
 }catch{return error(422,'INVALID_REQUEST');}
 const deadline=AbortSignal.any([signal??new AbortController().signal,AbortSignal.timeout(12000)]);
 async function upstream(target:string,verb:'GET'|'POST'='GET',payload?:unknown,max=MAX_RUN_VIEW_BYTES){
  const response=await fetcher(new URL(target,BASE),{method:verb,cache:'no-store',redirect:'error',signal:deadline,headers:{Accept:'application/json',...(verb==='POST'?{'Content-Type':'application/json',...(key?{'Idempotency-Key':key}:{})}:{})},...(payload===undefined?{}:{body:JSON.stringify(payload)})});
  const value=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(await bounded(response.body,max,deadline)));
  if(!response.ok)throw safeFailure(value,response.status,response.headers);
  return {response,value};
 }
 try{
  const max=path===''?MAX_ENVELOPE_BYTES:path.endsWith('/overlap')?MAX_RUN_OVERLAP_BYTES:path.endsWith('/evidence')?MAX_RUN_EVIDENCE_BYTES:MAX_RUN_VIEW_BYTES;
  const wire=await upstream(`runs${path?'/'+path:''}`,method,checked,max);
  let result:unknown;
  if(path==='')result=validateRunEnvelope(wire.value,wire.response.status);
  else if(method==='POST'){
   const isCancel=path.endsWith('/cancel'),expected=isCancel?'cancel_requested,run':'reused,run';
   if(!wire.value||Object.keys(wire.value).sort().join(',')!==expected)throw Error();
   const run=validateRun(wire.value.run,path.split('/')[0]);
   if(isCancel){
    const terminal=terminalRun(run.status),statusAllowed=wire.response.status===200?terminal:wire.response.status===202&&wire.value.cancel_requested===true&&(!terminal||run.status==='cancelled');
    if(typeof wire.value.cancel_requested!=='boolean'||wire.value.cancel_requested!==(run.cancel_requested_at!==null)||!terminal&&!wire.value.cancel_requested||!statusAllowed)throw Error();
    result={run,cancel_requested:wire.value.cancel_requested};
   }
   else{if(typeof wire.value.reused!=='boolean'||wire.response.status!==202)throw Error();result={run,reused:wire.value.reused};}
  }else if(!path.includes('/')){if(wire.response.status!==200)throw Error();result=validateRun(wire.value,path);}
  else{
   if(wire.response.status!==200)throw Error();
   const id=path.split('/')[0],run=validateRun((await upstream(`runs/${id}`)).value,id);
   if(path.endsWith('/evidence')){
    const e=validateRunEvidence(wire.value,run);
    // The later status read can withdraw context that appeared in the earlier evidence read.
    if(e.external_context&&!run.external_context)return error(409,'SOURCE_UNAVAILABLE');
    await assertRunInputHashes(e,run);result=e;
   }
   else{
    if(Array.isArray(wire.value?.results)&&wire.value.results.length){
     const evidence=validateRunEvidence((await upstream(`runs/${id}/evidence`,'GET',undefined,MAX_RUN_EVIDENCE_BYTES)).value,run);
     if(evidence.availability!=='available'||!evidence.assessment)throw Error();
     const snapshot=validateSnapshotDetail((await upstream(`registry/snapshots/${run.evidence_registry_snapshot_id}`,'GET',undefined,2000000)).value);
     result=validateRunOverlap(wire.value,run,evidence.assessment,snapshot);
    }else result=validateRunOverlap(wire.value,run);
   }
  }
  deadline.throwIfAborted();return Response.json(result,{status:wire.response.status,headers:{'Cache-Control':'no-store'}});
 }catch(e){if(e instanceof Response)return e;return error(502,'BACKEND_UNAVAILABLE','The local API did not return a valid, bounded review response.',true);}
}

export async function submitRun(request:Request,path:string,fetcher:typeof fetch=fetch){
 const host=request.headers.get('host')??new URL(request.url).host;
 if(!['127.0.0.1:3000','localhost:3000'].includes(host)||request.headers.get('origin')!==`http://${host}`)return error(403,'INVALID_ORIGIN','Use the local Question or Evidence screen.');
 if(!route(path,'POST'))return error(422,'INVALID_REQUEST');
 const signal=AbortSignal.any([request.signal,AbortSignal.timeout(8000)]);
 try{
  const bytes=await bounded(request.body,path===''?MAX_FILTERED_REQUEST_BYTES:32768,signal);
  let body:unknown;
  if(path===''){
   if(!/^application\/json(?:;|$)/i.test(request.headers.get('content-type')??''))return error(415,'INVALID_REQUEST');
   body=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
  }else if(bytes.length)return error(422,'INVALID_REQUEST');
  return proxyRun(path,'POST',body,fetcher,request.headers.get('idempotency-key')??undefined,request.signal);
 }catch(e){return error(e instanceof RangeError?413:422,e instanceof RangeError?'REQUEST_TOO_LARGE':'INVALID_REQUEST');}
}

export async function streamRunEvents(request:Request,id:string,fetcher:typeof fetch=fetch){
 if(!UUID.test(id))return error(422,'INVALID_REQUEST');
 const url=new URL(request.url),cursor=request.headers.get('Last-Event-ID')??url.searchParams.get('after')??'0';
 if([...url.searchParams.keys()].some(k=>k!=='after')||url.searchParams.getAll('after').length>1||!/^\d{1,19}$/.test(cursor)||BigInt(cursor)>9223372036854775807n)return error(422,'INVALID_REQUEST');
 const abort=new AbortController(),signal=AbortSignal.any([request.signal,abort.signal,AbortSignal.timeout(65000)]);
 try{
  const response=await fetcher(new URL(`runs/${id}/events`,BASE),{method:'GET',cache:'no-store',redirect:'error',signal,headers:{Accept:'text/event-stream','Last-Event-ID':cursor}});
  if(!response.ok){const value=JSON.parse(new TextDecoder().decode(await bounded(response.body,65536,signal)));return safeFailure(value,response.status,response.headers);}
  if(response.status!==200||!/^text\/event-stream(?:;|$)/i.test(response.headers.get('content-type')??'')||!response.body)throw Error();
  let pending='',last=BigInt(cursor),count=0;const decoder=new TextDecoder('utf-8',{fatal:true});
  const transform=new TransformStream<Uint8Array,Uint8Array>({
   transform(chunk,controller){
    signal.throwIfAborted();pending+=decoder.decode(chunk,{stream:true});pending=pending.replace(/\r\n/g,'\n');
    let boundary:number;
    while((boundary=pending.indexOf('\n\n'))>=0){
     const frame=pending.slice(0,boundary);pending=pending.slice(boundary+2);
     if(ENCODER.encode(frame).length>4608)throw Error('Invalid progress frame.');
     if(!frame.trim()||frame.split('\n').every(line=>line.startsWith(':'))){controller.enqueue(ENCODER.encode(': heartbeat\n\n'));continue;}
     const fields:Record<string,string>={};
     for(const line of frame.split('\n')){
      if(line.startsWith(':'))continue;
      const match=/^(id|event|data): ?(.*)$/.exec(line);if(!match||Object.hasOwn(fields,match[1]))throw Error('Invalid progress frame.');fields[match[1]]=match[2];
     }
     if(!fields.id||!fields.data)throw Error('Invalid progress frame.');
     const event=validateRunEvent(JSON.parse(fields.data),id,fields.id);
     if(BigInt(event.seq)<=last||fields.event!==undefined&&fields.event!==event.type||++count>500)throw Error('Invalid progress sequence.');
     last=BigInt(event.seq);controller.enqueue(ENCODER.encode(`id: ${event.seq}\nevent: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`));
    }
    if(ENCODER.encode(pending).length>4608)throw Error('Invalid progress frame.');
   },
   flush(){pending+=decoder.decode();if(pending.trim())throw Error('Incomplete progress frame.');},
  });
  return new Response(response.body.pipeThrough(transform),{headers:{'Content-Type':'text/event-stream','Cache-Control':'no-store','X-Accel-Buffering':'no'}});
 }catch(e){abort.abort();if(e instanceof Response)return e;return error(502,'BACKEND_UNAVAILABLE','The progress stream is unavailable. Reload saved status.',true);}
}
