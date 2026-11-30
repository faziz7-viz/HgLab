import test from 'node:test';import assert from 'node:assert/strict';
import {finalRun,evidence,overlap} from './run-fixtures.ts';
const m=await import('../src/lib/brief-controller.ts').catch(()=>({})) as Record<string,any>;
const memory=()=>{const values=new Map<string,string>();return {getItem:(k:string)=>values.get(k)??null,setItem:(k:string,v:string)=>{values.set(k,v);},values};};
const request=async(path:string)=>path.endsWith('/evidence')?structuredClone(evidence):path.endsWith('/overlap')?structuredClone(overlap):structuredClone(finalRun);
test('ambiguous draft creation persists only opaque metadata and retries only the original key and exact body',async()=>{
 assert.equal(typeof m.createBriefController,'function');const storage=memory();let state:any;const posts:{path:string;body:string;key:string}[]=[];
 const send=async(path:string,init?:RequestInit)=>{if(init?.method==='POST'){posts.push({path,body:String(init.body),key:new Headers(init.headers).get('Idempotency-Key')!});throw Object.assign(Error('unconfirmed'),{status:503,code:'INTERNAL_ERROR'});}return request(path);};
 const c=m.createBriefController({runId:finalRun.run_id,request:send,storage,onChange:(s:any)=>{state=s;}});await c.load();await c.mutate('create');
 assert.equal(posts.length,1);assert.equal(state.pending.action,'create');assert.ok(![...storage.values.values()].join('').includes(evidence.draft!.claims[0].claim_text));
 c.change({claims:[],notes:'Changed input'});await c.mutate('create');assert.equal(posts.length,1);
 c.dispose();const reopened=m.createBriefController({runId:finalRun.run_id,request:send,storage,onChange:(s:any)=>{state=s;}});await reopened.load();await reopened.retry();assert.equal(posts.length,2);assert.equal(posts[1].key,posts[0].key);assert.equal(posts[1].body,posts[0].body);reopened.dispose();
 const different='00000000-0000-4000-8000-000000000999';const other=m.createBriefController({runId:different,request:async(path:string,init?:RequestInit)=>{if(init?.method==='POST'){posts.push({path,body:'wrong',key:'wrong'});throw Error();}throw Error('unavailable');},storage,onChange:(s:any)=>{state=s;}});await other.mutate('create');assert.equal(posts.length,2);other.dispose();
});

test('storage failure prevents admission and a disposed source load cannot publish stale evidence',async()=>{
 assert.equal(typeof m.createBriefController,'function');let state:any,posts=0;
 const c=m.createBriefController({runId:finalRun.run_id,request:async(path:string,init?:RequestInit)=>{if(init?.method==='POST')posts++;return request(path);},storage:{getItem(){return null;},setItem(){throw Error('quota');}},onChange:(s:any)=>{state=s;}});await c.load();await c.mutate('create');assert.equal(posts,0);assert.match(state.error,/save|storage|key/i);c.dispose();
 let release:(value:unknown)=>void=()=>{};const states:any[]=[];const d=m.createBriefController({runId:finalRun.run_id,request:()=>new Promise(resolve=>{release=resolve;}),storage:memory(),onChange:(s:any)=>states.push(s)});const pending=d.load();d.dispose();const count=states.length;release(finalRun);await pending;assert.equal(states.length,count);
});

import {fresh} from './brief-fixtures.ts';
test('double clicks cannot allocate two keys while hashing one creation request',async()=>{
 let posts=0;const c=m.createBriefController({runId:finalRun.run_id,storage:memory(),onChange(){},request:async(path:string,init?:RequestInit)=>{if(init?.method==='POST'){posts++;throw Object.assign(Error(),{status:503,code:'INTERNAL_ERROR'});}return request(path);}});
 await c.load();await Promise.all([c.mutate('create'),c.mutate('create')]);assert.equal(posts,1);c.dispose();
});
test('a late verification cannot replace newer unsaved edits or enable their export',async()=>{
 const f=fresh();let state:any,resolve:(v:unknown)=>void=()=>{},posts=0;
 const c=m.createBriefController({briefId:f.created.brief.id,storage:memory(),onChange:(s:any)=>{state=s;},request:async(_path:string,init?:RequestInit)=>{if(init?.method==='POST'){posts++;return new Promise(r=>{resolve=r;});}return f.created.brief;}});
 await c.load();const checking=c.mutate('verify');while(!posts)await new Promise(r=>setTimeout(r,0));
 c.change({claims:[{...state.input.claims[0],text:'A new unverified interpretation.'}],notes:''});resolve(f.verified);await checking;
 assert.equal(state.dirty,true);assert.equal(state.input.claims[0].text,'A new unverified interpretation.');assert.equal(state.lastExport,null);
 await c.mutate('export',{format:'markdown',mode:'verified'});assert.equal(posts,1);c.dispose();
});
test('reloading withdrawn source clears claims, edited text, excerpts and downloads',async()=>{
 const f=fresh();let state:any,removed=false;
 const c=m.createBriefController({briefId:f.verified.brief.id,storage:memory(),onChange:(s:any)=>{state=s;},request:async()=>removed?f.unavailable:f.verified.brief});
 await c.load();assert.ok(state.input);c.change({...state.input,notes:'An unsaved note'});removed=true;await c.reload();
 assert.equal(state.view.availability,'source_unavailable');assert.equal(state.input,null);assert.equal(state.excerpt,null);assert.equal(state.lastExport,null);assert.equal(state.dirty,false);c.dispose();
});

test('a pending metadata-only check can be confirmed after source withdrawal without restoring purged prose',async()=>{
 const f=fresh(),storage=memory();let state:any,calls=0,withdraw=false;
 const send=async(_path:string,init?:RequestInit)=>{if(init?.method==='POST'){calls++;if(calls===1)throw Object.assign(Error(),{status:503,code:'INTERNAL_ERROR'});return {brief:f.unavailable,reused:true};}return withdraw?f.unavailable:f.restored.brief;};
 const c=m.createBriefController({briefId:f.verified.brief.id,storage,request:send,onChange:(s:any)=>{state=s;}});await c.load();await c.mutate('verify');withdraw=true;await c.reload();assert.equal(state.input,null);await c.retry();assert.equal(calls,2);assert.equal(state.pending,null);assert.equal(state.view.availability,'source_unavailable');c.dispose();
});

test('an idempotency conflict after an ambiguous operation cannot retire the original key',async()=>{
 const f=fresh(),storage=memory();let state:any,calls=0;const keys:string[]=[];
 const send=async(_path:string,init?:RequestInit)=>{if(init?.method==='POST'){calls++;keys.push(new Headers(init.headers).get('Idempotency-Key')!);throw Object.assign(Error(),{status:calls===1?503:409,code:calls===1?'INTERNAL_ERROR':'IDEMPOTENCY_CONFLICT'});}return f.created.brief;};
 const c=m.createBriefController({briefId:f.created.brief.id,storage,request:send,onChange:(s:any)=>{state=s;}});await c.load();await c.mutate('verify');await c.retry();assert.equal(calls,2);assert.equal(keys[0],keys[1]);assert.equal(state.pending.key,keys[0]);await c.mutate('verify');assert.equal(calls,2);c.dispose();
});

test('one aggregate deadline covers export creation, saved readback and final download publication',async()=>{
 const f=fresh();let state:any,elapsed=0;const operation=new AbortController(),signals:AbortSignal[]=[];
 const c=m.createBriefController({briefId:f.verified.brief.id,storage:memory(),deadline:()=>operation.signal,onChange:(s:any)=>{state=s;},request:async(path:string,init?:RequestInit)=>{
  if(init?.method==='POST'||path.startsWith('/api/exports/')){signals.push(init!.signal!);elapsed+=25;if(elapsed>40)operation.abort();return init?.method==='POST'?f.verified_json:f.verified_json.export;}return f.verified.brief;
 }});
 await c.load();const file=await c.mutate('export',{format:'json',mode:'verified'});assert.equal(signals.length,2);assert.equal(signals[0],signals[1]);assert.equal(file,undefined);assert.equal(state.lastExport,null);assert.ok(state.pending);assert.equal(state.mutating,null);c.dispose();
});

test('one aggregate deadline prevents a late source recheck from publishing an excerpt',async()=>{
 const f=fresh();let state:any,elapsed=0,inspecting=false;const operation=new AbortController(),signals:AbortSignal[]=[];
 const c=m.createBriefController({briefId:f.verified.brief.id,storage:memory(),deadline:()=>operation.signal,onChange:(s:any)=>{state=s;},request:async(path:string,init?:RequestInit)=>{
  if(inspecting){signals.push(init!.signal!);elapsed+=15;if(elapsed>40)operation.abort();}
  return path.startsWith('/api/chunks/')?f.source_facts.details[f.verified.brief.presentation.citations[0].chunk_id]:f.verified.brief;
 }});
 await c.load();inspecting=true;await c.inspect(f.verified.brief.presentation.citations[0].id);assert.equal(signals.length,3);assert.ok(signals.every(signal=>signal===signals[0]));assert.equal(state.excerpt,null);assert.equal(state.inspecting,false);c.dispose();
});

test('load does not publish a response that ignores its expired aggregate deadline',async()=>{
 const f=fresh(),operation=new AbortController();let state:any;
 const c=m.createBriefController({briefId:f.verified.brief.id,storage:memory(),deadline:()=>operation.signal,onChange:(s:any)=>{state=s;},request:async()=>{operation.abort();return f.verified.brief;}});
 await c.load();assert.equal(state.view,null);assert.equal(state.input,null);assert.equal(state.loading,false);c.dispose();
});

test('resolving a withdrawn ambiguous prose operation sends only its saved opaque metadata and preserves uncertainty',async()=>{
 const storage=memory();let state:any,withdrawn=false,mutations=0,resolutions=0;const sends:{path:string;body:any;key:string}[]=[];
 const c=m.createBriefController({runId:finalRun.run_id,storage,onChange:(s:any)=>{state=s;},request:async(path:string,init?:RequestInit)=>{
  if(init?.method==='POST'){const body=JSON.parse(String(init.body));sends.push({path,body,key:new Headers(init.headers).get('Idempotency-Key')!});if(path.includes('/resolve'))resolutions++;else mutations++;throw Object.assign(Error(),{status:503,code:'INTERNAL_ERROR'});}if(withdrawn)throw Object.assign(Error(),{status:409,code:'SOURCE_UNAVAILABLE'});return request(path);
 }});
 await c.load();await c.mutate('create');const original=structuredClone(state.pending);withdrawn=true;await c.reload();assert.equal(state.input,null);assert.equal(state.source,null);
 assert.equal(typeof c.resolvePending,'function');await c.resolvePending();assert.equal(mutations,1);assert.equal(resolutions,1);assert.equal(sends[1].path,`/api/brief-operations/${original.key}/resolve`);assert.equal(sends[1].key,original.key);assert.deepEqual(sends[1].body,{action:original.action,run_id:original.runId,brief_id:original.briefId,expected_revision_id:original.expectedRevisionId,body_sha256:original.hash});assert.deepEqual(state.pending,original);assert.equal(state.input,null);assert.equal(state.mutating,null);c.dispose();
});

test('actual committed and retired receipts release withdrawn create/edit keys without restoring prose or repeating a mutation',async()=>{
 const f=fresh();assert.ok(f.resolution_requests);assert.ok(f.resolutions);
 for(const name of ['committed_create','committed_edit','retired_create','retired_edit']){
  const {key,body}=f.resolution_requests[name],receipt=f.resolutions[name],storage=memory();let state:any,resolves=0,originalWrites=0,reads=0;
  const pending={version:'m12-pending-v1',key,action:body.action,path:body.action==='create'?'/api/briefs':`/api/briefs/${body.brief_id}`,hash:body.body_sha256,runId:body.run_id,briefId:body.brief_id,expectedRevisionId:body.expected_revision_id,verificationId:null,format:null,mode:null};storage.setItem('m12:pending',JSON.stringify(pending));
  const c=m.createBriefController({...(body.action==='create'?{runId:body.run_id}:{briefId:body.brief_id}),storage,onChange:(s:any)=>{state=s;},request:async(path:string,init?:RequestInit)=>{
   if(init?.method==='POST'){if(path.endsWith('/resolve')){resolves++;assert.equal(new Headers(init.headers).get('Idempotency-Key'),key);assert.deepEqual(JSON.parse(String(init.body)),body);return receipt;}originalWrites++;throw Error('No original mutation may repeat');}reads++;throw Object.assign(Error(),{status:409,code:'SOURCE_UNAVAILABLE'});
  }});
  await c.load();assert.equal(state.input,null);await c.resolvePending();assert.equal(resolves,1);assert.equal(originalWrites,0);assert.equal(state.pending,null);assert.equal(storage.getItem('m12:pending'),'null');assert.deepEqual(state.resolution,receipt);assert.equal(state.input,null);assert.equal(state.lastExport,null);assert.equal(state.mutating,null);assert.equal(reads,receipt.status==='committed'?2:1);c.dispose();
  let otherWrites=0;const other=m.createBriefController({runId:finalRun.run_id,storage,onChange(){},request:async(path:string,init?:RequestInit)=>{if(init?.method==='POST'){otherWrites++;throw Object.assign(Error(),{status:503,code:'INTERNAL_ERROR'});}return request(path);}});await other.load();await other.mutate('create');assert.equal(otherWrites,1);other.dispose();
 }
});

test('a mismatched resolution receipt cannot clear the saved key or unlock another operation',async()=>{
 const f=fresh();assert.ok(f.resolution_requests);const {key,body}=f.resolution_requests.committed_create,storage=memory();let state:any;
 const pending={version:'m12-pending-v1',key,action:'create',path:'/api/briefs',hash:body.body_sha256,runId:body.run_id,briefId:null,expectedRevisionId:null,verificationId:null,format:null,mode:null};storage.setItem('m12:pending',JSON.stringify(pending));
 const c=m.createBriefController({runId:body.run_id,storage,onChange:(s:any)=>{state=s;},request:async()=>({...f.resolutions.committed_create,body_sha256:'f'.repeat(64)})});
 await c.resolvePending();assert.deepEqual(state.pending,pending);assert.equal(state.resolution,null);assert.equal(state.input,null);c.dispose();
});
