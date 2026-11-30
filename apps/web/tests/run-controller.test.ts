import test from 'node:test';import assert from 'node:assert/strict';
import {input,run,finalRun,envelope,id,other,evidence,pending,overlap,event} from './run-fixtures.ts';
const m=await import('../src/lib/run-controller.ts').catch(()=>({})) as Record<string,any>;
const storage=()=>{const map=new Map<string,string>();return {getItem:(k:string)=>map.get(k)??null,setItem:(k:string,v:string)=>{map.set(k,v);},map};};
const tick=()=>new Promise<void>(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve!:(v:any)=>void;const promise=new Promise<any>(r=>{resolve=r;});return {promise,resolve};};
function harness(){const waiters:{check:(s:any)=>boolean;resolve:()=>void}[]=[];const timers:{fn:()=>void;ms:number;cancelled:boolean}[]=[],states:any[]=[],streams:any[]=[];return {timers,states,streams,onChange:(s:any)=>{states.push(s);for(const w of waiters)if(w.check(s))w.resolve();},until:(check:(s:any)=>boolean)=>check(states.at(-1))?Promise.resolve():new Promise<void>(resolve=>waiters.push({check,resolve})),schedule:(fn:()=>void,ms:number)=>{const timer={fn,ms,cancelled:false};timers.push(timer);return ()=>{timer.cancelled=true;};},stream:async(o:any)=>{streams.push(o);await new Promise<void>(r=>o.signal.addEventListener('abort',()=>r(),{once:true}));},latest:()=>states.at(-1)};}
test('ambiguous creation persists same key across reload and never changes frozen retry payload',async()=>{
 assert.equal(typeof m.createRunAdmission,'function');const saved=storage(),sent:any[]=[],states:any[]=[];let fail=true;
 const request=async(path:string,init:RequestInit)=>{sent.push({path,key:new Headers(init.headers).get('Idempotency-Key'),body:JSON.parse(init.body as string)});if(fail)throw Error('disconnected');return envelope;};
 const c=m.createRunAdmission({request,onChange:(s:any)=>states.push(s),storage:saved});await c.submit(input);assert.equal(sent.length,1);assert.equal(states.at(-1).ambiguous,true);
 fail=false;await c.retry();assert.equal(sent[0].key,sent[1].key);assert.deepEqual(sent[1].body,input);assert.equal(states.at(-1).runId,id);assert.ok(![...saved.map.values()].join('').includes(input.question));c.dispose();
 const d=m.createRunAdmission({request,onChange:(s:any)=>states.push(s),storage:saved});await d.submit(input);assert.equal(sent.length,2);assert.equal(states.at(-1).runId,id);d.dispose();
 const ambiguous=storage();fail=true;const a=m.createRunAdmission({request,onChange:()=>{},storage:ambiguous});await a.submit(input);a.dispose();fail=false;const b=m.createRunAdmission({request,onChange:()=>{},storage:ambiguous});await b.submit(input);assert.equal(sent[2].key,sent[3].key);b.dispose();
});
test('create is double-submit safe, rejects unsupported input and cannot post without durable storage',async()=>{
 assert.equal(typeof m.createRunAdmission,'function');const saved=storage(),wait=deferred(),started=deferred(),states:any[]=[];let posts=0;
 const c=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request:async()=>{posts++;started.resolve(null);return wait.promise;}});
 const work=c.submit(input);await started.promise;await c.submit(input);assert.equal(posts,1);wait.resolve(envelope);await work;c.dispose();
 const bad=m.createRunAdmission({storage:{getItem:()=>null,setItem:()=>{throw Error('quota');}},onChange:(s:any)=>states.push(s),request:async()=>{posts++;return envelope;}});await bad.submit(input);assert.equal(posts,1);assert.match(states.at(-1).error,/storage/i);bad.dispose();
});
test('status/events failure falls back to visible polling without another POST and backs off',async()=>{
 assert.equal(typeof m.createRunController,'function');const h=harness(),paths:string[]=[];let fail=false;
 const c=m.createRunController({runId:id,...h,request:async(path:string)=>{paths.push(path);if(fail)throw Error();return path.endsWith('/evidence')?pending:path.endsWith('/overlap')?{...overlap,assessment_id:null,coverage:'pending',status:'pending'}:run;}});
 await c.load();await tick();assert.equal(h.latest().run.run_id,id);assert.equal(h.streams.length,1);h.streams[0].onError();await tick();assert.equal(h.latest().connection,'polling');assert.equal(h.timers.at(-1)?.ms,2000);fail=true;await c.load();await c.load();assert.equal(h.timers.at(-1)?.ms,5000);assert.ok(paths.every(p=>p!== '/api/runs'));
 c.setVisible(false);assert.equal(h.timers.at(-1)?.cancelled,true);const count=paths.length;c.setVisible(true);await tick();assert.ok(paths.length>count);c.dispose();
});
test('initially hidden evidence pages load the saved answer once without starting live updates',async()=>{
 const h=harness(),paths:string[]=[],final={...finalRun,progress:{...finalRun.progress,last_event_seq:2}};
 const c=m.createRunController({runId:id,...h,request:async(path:string,init?:RequestInit)=>{
  assert.equal(init?.method??'GET','GET');paths.push(path);
  return path.endsWith('/evidence')?evidence:path.endsWith('/overlap')?overlap:final;
 }});
 try{
  c.setVisible(false);await c.load();
  assert.equal(h.latest().evidence?.availability,'available');assert.equal(h.latest().evidence?.draft.id,id);
  assert.equal(paths.length,3);assert.equal(h.streams.length,0);assert.equal(h.timers.length,0);
 }finally{c.dispose();}
});
test('manual reload refreshes hidden evidence while stale background polling stays paused',async()=>{
 const h=harness(),paths:string[]=[];let current:typeof run|typeof finalRun=run;
 const c=m.createRunController({runId:id,...h,request:async(path:string,init?:RequestInit)=>{
  assert.equal(init?.method??'GET','GET');paths.push(path);
  return path.endsWith('/evidence')?(current===run?pending:evidence):path.endsWith('/overlap')?(current===run?{...overlap,assessment_id:null,coverage:'pending',status:'pending'}:overlap):current;
 }});
 try{
  await c.load();h.streams[0].onError();const timer=h.timers.at(-1)!;
  c.setVisible(false);assert.equal(timer.cancelled,true);timer.fn();await tick();assert.equal(paths.length,3);
  current=finalRun;await c.reload();
  assert.equal(h.latest().evidence?.availability,'available');assert.equal(h.latest().run.status,'completed');
  assert.equal(paths.length,6);assert.equal(h.streams.length,1);assert.ok(h.timers.every(t=>t.cancelled));
 }finally{c.dispose();}
});
test('event dedupe ignores stale runs, terminal events refresh authority and disposal ignores late reads',async()=>{
 assert.equal(typeof m.createRunController,'function');const h=harness();let current:any=run;const paths:string[]=[];
 const c=m.createRunController({runId:id,...h,request:async(path:string)=>{paths.push(path);return path.endsWith('/evidence')?(current===run?pending:evidence):path.endsWith('/overlap')?{...overlap,assessment_id:current.assessment_id,...(current===run?{coverage:'pending',status:'pending'}:{})}:current;}});
 await c.load();await tick();const stream=h.streams[0];stream.onEvent(event);stream.onEvent(event);stream.onEvent({...event,seq:2,run_id:other});await tick();assert.equal(h.latest().events.length,1);
 current=finalRun;stream.onEvent({...event,seq:3,type:'completed',status:'completed',stage:null,stage_status:null});await h.until(s=>s?.evidence?.draft!==null&&s?.evidence?.draft!==undefined);assert.equal(h.latest().run.status,'completed');assert.equal(h.latest().evidence.draft.id,id);assert.equal(stream.signal.aborted,true);
 c.dispose();const d=deferred(),h2=harness(),c2=m.createRunController({runId:id,...h2,request:()=>d.promise});const work=c2.load();c2.dispose();d.resolve(run);await work;assert.equal(h2.latest().run,null);
});
test('source withdrawal clears scientific content; run+draft mismatch never combines artifacts',async()=>{
 assert.equal(typeof m.createRunController,'function');let withdrawn=false;const h=harness();const request=async(path:string)=>path.endsWith('/evidence')?withdrawn?{...evidence,availability:'unavailable',draft:null,assessment:null,unavailable_reason:'SOURCE_UNAVAILABLE'}:evidence:path.endsWith('/overlap')?overlap:finalRun;
 const c=m.createRunController({runId:id,...h,request});await c.load();assert.equal(h.latest().evidence.draft.id,id);withdrawn=true;await c.load();assert.equal(h.latest().evidence.draft,null);assert.equal(h.latest().overlap,null);c.dispose();
 const h2=harness(),d=m.createRunController({runId:id,draftId:other,...h2,request});await d.load();assert.equal(h2.latest().evidence,null);assert.match(h2.latest().error,/does not match/i);d.dispose();
});
test('cancel and resume are single-flight and only use authoritative eligible interrupted runs',async()=>{
 assert.equal(typeof m.createRunController,'function');const h=harness(),saved=storage(),wait=deferred();let current:any=run;let posts=0;
 const request=async(path:string,init?:RequestInit)=>{if(init?.method==='POST'){posts++;assert.equal(init.body,undefined);return wait.promise;}return path.endsWith('/evidence')?{...pending,status:current.status}:path.endsWith('/overlap')?{...overlap,assessment_id:null,coverage:'pending',status:'pending'}:current;};
 const c=m.createRunController({runId:id,...h,request,storage:saved});await c.load();await c.resume();assert.equal(posts,0);const cancelled=c.cancel();await c.cancel();assert.equal(posts,1);wait.resolve({run:{...run,cancel_requested_at:run.created_at},cancel_requested:true});await cancelled;assert.equal(h.latest().run.cancel_requested_at,run.created_at);c.dispose();
 const h2=harness();current={...run,status:'interrupted',execution_started_at:run.created_at,deadline_at:finalRun.deadline_at,resume_allowed:true};const keys:string[]=[];
 const d=m.createRunController({runId:id,...h2,storage:saved,now:()=>Date.parse(run.created_at),request:async(path:string,init?:RequestInit)=>{if(init?.method==='POST'){keys.push(new Headers(init.headers).get('Idempotency-Key')!);throw Error('ambiguous');}return path.endsWith('/evidence')?{...pending,status:'interrupted'}:path.endsWith('/overlap')?{...overlap,assessment_id:null,coverage:'pending',status:'pending'}:current;}});await d.load();await d.resume();await d.resume();assert.equal(keys.length,2);assert.equal(keys[0],keys[1]);d.dispose();
 const h3=harness(),expired=m.createRunController({runId:id,...h3,storage:saved,now:()=>Date.parse(finalRun.deadline_at!),request});await expired.load();await expired.resume();assert.equal(posts,1);expired.dispose();
});

test('explicit source invalidation rejects a late successful evidence read',async()=>{
 assert.equal(typeof m.createRunController,'function');const h=harness(),wait=deferred();let slow=false;
 const c=m.createRunController({runId:id,...h,request:async(path:string)=>path.endsWith('/evidence')?(slow?wait.promise:evidence):path.endsWith('/overlap')?overlap:finalRun});await c.load();assert.equal(h.latest().evidence.availability,'available');slow=true;const work=c.load();await tick();c.invalidateEvidence();wait.resolve(evidence);await work;assert.equal(h.latest().evidence,null);assert.equal(h.latest().overlap,null);assert.match(h.latest().error,/source/i);c.dispose();
});

test('ambiguous reload cannot silently create a different request or retire the original key',async()=>{
 const saved=storage(),states:any[]=[];let posts=0;const request=async()=>{posts++;throw Error();};
 const c=m.createRunAdmission({request,storage:saved,onChange:(s:any)=>states.push(s)});await c.submit(input);c.dispose();
 const d=m.createRunAdmission({request,storage:saved,onChange:(s:any)=>states.push(s)});await d.submit({...input,question:'Different question'});assert.equal(posts,1);assert.match(states.at(-1).error,/original question/i);d.dispose();
});
test('SSE reader incrementally parses UTF8 and CRLF, rejects mismatch and caps frames without exposing claims',async()=>{
 assert.equal(typeof m.readRunEvents,'function');const original=globalThis.fetch,received:any[]=[];let errors=0;
 const stream=(text:string)=>{const bytes=new TextEncoder().encode(text);let i=0;return new ReadableStream({pull(c){if(i===bytes.length)c.close();else c.enqueue(bytes.slice(i,i+=1));}});};
 try{globalThis.fetch=async()=>new Response(stream(`: heartbeat\r\n\r\nid: 1\r\nevent: stage_started\r\ndata: ${JSON.stringify({...event,summary:'Safe progress é'})}\r\n\r\n`),{headers:{'Content-Type':'text/event-stream'}});await m.readRunEvents({url:`/api/runs/${id}/events`,signal:new AbortController().signal,runId:id,onEvent:(e:any)=>received.push(e),onError:()=>errors++});assert.equal(received.length,1);assert.equal(received[0].summary,'Safe progress é');assert.equal(errors,1);
  globalThis.fetch=async()=>new Response(`id: 1\nevent: claim\ndata: ${JSON.stringify(event)}\n\n`,{headers:{'Content-Type':'text/event-stream'}});await m.readRunEvents({url:'/',signal:new AbortController().signal,runId:id,onEvent:(e:any)=>received.push(e),onError:()=>errors++});assert.equal(received.length,1);assert.equal(errors,2);
  globalThis.fetch=async()=>new Response('data: '+'x'.repeat(5000),{headers:{'Content-Type':'text/event-stream'}});await m.readRunEvents({url:'/',signal:new AbortController().signal,runId:id,onEvent:(e:any)=>received.push(e),onError:()=>errors++});assert.equal(errors,3);
 }finally{globalThis.fetch=original;}
});

test('explicit admission rejection permits correcting scope; transport failure retains ambiguity',async()=>{
 assert.equal(typeof m.runJson,'function');const saved=storage(),states:any[]=[];let rejected=true;
 const c=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request:async()=>{if(rejected)throw Object.assign(new Error('The snapshot is not ready.'),{status:422,code:'SNAPSHOT_NOT_READY'});return envelope;}});
 await c.submit(input);assert.equal(states.at(-1).ambiguous,false);assert.equal(states.at(-1).hasUnconfirmed,false);rejected=false;await c.submit({...input,question:'Corrected question'});assert.equal(states.at(-1).runId,id);c.dispose();
});

test('a burst of consecutive progress events coalesces status reads and a gap refreshes authority immediately',async()=>{
 const h=harness();let reads=0;const c=m.createRunController({runId:id,...h,request:async(path:string)=>{if(path===`/api/runs/${id}`){reads++;return run;}return path.endsWith('/evidence')?pending:{...overlap,assessment_id:null,coverage:'pending',status:'pending'};}});
 await c.load();for(let seq=1;seq<=30;seq++)h.streams[0].onEvent({...event,seq});assert.equal(reads,1);assert.equal(h.latest().events.length,30);h.streams[0].onEvent({...event,seq:32});assert.equal(reads,2);c.dispose();
});

test('terminal deep link replays saved stage timestamps once and closes without polling or new work',async()=>{
 const h=harness(),paths:string[]=[];const final={...finalRun,progress:{...finalRun.progress,last_event_seq:2,completed_stages:['validate_scope','finalize']}};
 const c=m.createRunController({runId:id,...h,request:async(path:string)=>{paths.push(path);return path.endsWith('/evidence')?evidence:path.endsWith('/overlap')?overlap:final;}});await c.load();assert.equal(h.streams.length,1);
 const stream=h.streams[0];stream.onEvent({...event,type:'stage_completed',stage_status:'succeeded'});stream.onEvent({...event,seq:2,type:'completed',status:'completed',stage:'finalize',stage_status:'succeeded'});await tick();assert.equal(h.latest().events.length,2);assert.equal(stream.signal.aborted,true);assert.equal(h.latest().run.status,'completed');assert.equal(h.latest().connection,'stopped');assert.equal(paths.length,3);c.dispose();
});
test('an ambiguous mutation notice survives a successful read of unchanged saved status',async()=>{
 const h=harness();const c=m.createRunController({runId:id,...h,request:async(path:string,init?:RequestInit)=>{if(init?.method==='POST')throw Error();return path.endsWith('/evidence')?pending:path.endsWith('/overlap')?{...overlap,assessment_id:null,coverage:'pending',status:'pending'}:run;}});await c.load();await c.cancel();await h.until(s=>!s.loading);assert.match(h.latest().mutationWarning,/not confirmed/i);c.dispose();
});

test('failed terminal history replay retains the verified result and never starts polling',async()=>{
 const h=harness(),final={...finalRun,progress:{...finalRun.progress,last_event_seq:1}};
 const c=m.createRunController({runId:id,...h,request:async(path:string)=>path.endsWith('/evidence')?evidence:path.endsWith('/overlap')?overlap:final});await c.load();h.streams[0].onError();assert.equal(h.latest().evidence.availability,'available');assert.equal(h.latest().run.status,'completed');assert.equal(h.latest().connection,'stopped');assert.match(h.latest().connectionWarning,/history/i);assert.equal(h.timers.length,0);c.dispose();
});

test('idempotency conflict cannot retire an unconfirmed original operation',async()=>{
 const saved=storage(),states:any[]=[];let calls=0;const c=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request:async()=>{calls++;throw Object.assign(Error('Conflict'),{status:409,code:'IDEMPOTENCY_CONFLICT'});}});await c.submit(input);assert.equal(states.at(-1).ambiguous,true);await c.submit({...input,question:'New question'});assert.equal(calls,1);c.dispose();
});

test('an explicit new review uses a fresh key after acceptance while ordinary retry opens the saved run',async()=>{
 const saved=storage(),keys:string[]=[];const c=m.createRunAdmission({storage:saved,onChange:()=>{},request:async(_path:string,init:RequestInit)=>{keys.push(new Headers(init.headers).get('Idempotency-Key')!);return envelope;}});await c.submit(input);await c.submit(input);assert.equal(keys.length,1);await c.newReview(input);assert.equal(keys.length,2);assert.notEqual(keys[0],keys[1]);c.dispose();
});

test('legacy accepted requests receive one fresh generated-answer review while preserving saved history',async()=>{
 for(const generationPolicy of ['m08-v5',undefined,'m08-v4']){
  const saved=storage(),states:any[]=[],sent:{key:string;body:unknown}[]=[];
  const request=async(_path:string,init:RequestInit)=>{sent.push({key:new Headers(init.headers).get('Idempotency-Key')!,body:JSON.parse(init.body as string)});return envelope;};
  const old=m.createRunAdmission({storage:saved,onChange:()=>{},request});await old.submit(input);old.dispose();
  const history=JSON.parse(saved.getItem('m11:create:index')!);delete history[0].generationPolicy;if(generationPolicy)history[0].generationPolicy=generationPolicy;saved.setItem('m11:create:index',JSON.stringify(history));
  const current=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request});await current.submit(input);
  assert.equal(sent.length,2);assert.notEqual(sent[0].key,sent[1].key);assert.deepEqual(sent[1].body,input);assert.equal(states.at(-1).runId,id);
  const updated=JSON.parse(saved.getItem('m11:create:index')!);assert.equal(updated.length,2);assert.deepEqual(updated[0],history[0]);assert.equal(updated[1].hash,history[0].hash);assert.equal(updated[1].generationPolicy,'m08-v5-exact-extraction');
  await current.submit(input);assert.equal(sent.length,2);current.dispose();
  const reload=m.createRunAdmission({storage:saved,onChange:()=>{},request});await reload.submit(input);assert.equal(sent.length,2);reload.dispose();
 }
});

test('legacy unknown admissions recover the original key before a later explicit policy upgrade',async()=>{
 for(const generationPolicy of [undefined,'m08-v5']){
 const saved=storage(),states:any[]=[],keys:string[]=[];let confirm=false;
 const request=async(_path:string,init:RequestInit)=>{keys.push(new Headers(init.headers).get('Idempotency-Key')!);if(!confirm)throw Error('Accepted response lost');return envelope;};
 const old=m.createRunAdmission({storage:saved,onChange:()=>{},request});await old.submit(input);old.dispose();
 const history=JSON.parse(saved.getItem('m11:create:index')!);delete history[0].generationPolicy;if(generationPolicy)history[0].generationPolicy=generationPolicy;saved.setItem('m11:create:index',JSON.stringify(history));
 const current=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request});assert.equal(states.at(-1).hasUnconfirmed,true);
 await current.submit({...input,question:'Another scope'});assert.equal(keys.length,1);assert.deepEqual(JSON.parse(saved.getItem('m11:create:index')!),history);
 await current.newReview(input);assert.equal(keys.length,2);assert.equal(keys[0],keys[1]);assert.equal(states.at(-1).ambiguous,true);
 confirm=true;await current.retry();assert.equal(keys.length,3);assert.equal(keys[0],keys[2]);assert.equal(states.at(-1).runId,id);
 const recovered=JSON.parse(saved.getItem('m11:create:index')!);assert.equal(recovered.length,1);assert.equal(recovered[0].generationPolicy,generationPolicy);
 await current.submit(input);assert.equal(keys.length,4);assert.notEqual(keys[0],keys[3]);assert.equal(JSON.parse(saved.getItem('m11:create:index')!)[1].generationPolicy,'m08-v5-exact-extraction');
 await current.submit(input);assert.equal(keys.length,4);current.dispose();
 }
});

test('upgrading a legacy accepted request cannot bypass an unresolved request for another scope',async()=>{
 const saved=storage(),states:any[]=[];let calls=0;
 const request=async(_path:string,init:RequestInit)=>{calls++;if(JSON.parse(init.body as string).question!==input.question)throw Error('Response lost');return envelope;};
 const old=m.createRunAdmission({storage:saved,onChange:()=>{},request});await old.submit(input);await old.submit({...input,question:'Unconfirmed scope'});old.dispose();
 const history=JSON.parse(saved.getItem('m11:create:index')!);for(const entry of history)delete entry.generationPolicy;saved.setItem('m11:create:index',JSON.stringify(history));
 const current=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request});await current.submit(input);
 assert.equal(calls,2);assert.equal(states.at(-1).runId,null);assert.match(states.at(-1).error,/unconfirmed|original/i);assert.deepEqual(JSON.parse(saved.getItem('m11:create:index')!),history);current.dispose();
});

test('W1 rejected admission retry is durably unconfirmed before egress across reload',async()=>{
 for(const rejection of [{status:429,code:'RUN_CONCURRENCY_LIMIT'},{status:422,code:'SNAPSHOT_NOT_READY'}]){
  const saved=storage(),states:any[]=[],keys:string[]=[];let attempt=0;
  const request=async(_path:string,init:RequestInit)=>{keys.push(new Headers(init.headers).get('Idempotency-Key')!);attempt++;if(attempt===1)throw Object.assign(Error('Admission rejected'),rejection);if(attempt===2)throw Error('Accepted response lost');return envelope;};
  const first=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request});await first.submit(input);assert.equal(states.at(-1).hasUnconfirmed,false);await first.submit(input);assert.equal(states.at(-1).ambiguous,true);first.dispose();
  const reloaded=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request});assert.equal(states.at(-1).hasUnconfirmed,true);await reloaded.submit({...input,question:'Different question'});assert.equal(attempt,2);await reloaded.submit(input);assert.equal(attempt,3);assert.equal(new Set(keys).size,1);reloaded.dispose();
 }
});
test('W1 a failed pending-state storage write prevents retry network egress',async()=>{
 const saved=storage();let writesFail=false,attempts=0;const states:any[]=[];
 const durable={getItem:saved.getItem,setItem:(k:string,v:string)=>{if(writesFail)throw Error('Quota');saved.setItem(k,v);}};
 const c=m.createRunAdmission({storage:durable,onChange:(s:any)=>states.push(s),request:async()=>{attempts++;throw Object.assign(Error('Busy'),{status:429,code:'RUN_CONCURRENCY_LIMIT'});}});await c.submit(input);writesFail=true;await c.submit(input);assert.equal(attempts,1);assert.match(states.at(-1).error,/storage/i);c.dispose();
});

test('W2 newer source-withdrawal overlap suppresses earlier available paper evidence and counts',async()=>{
 const h=harness(),withdrawn={...overlap,status:'unavailable',coverage:'unavailable',results:[],warnings:[{code:'SOURCE_VERIFICATION_UNAVAILABLE',message:'A bound source is unavailable.',stage:'check_overlap'}]};
 const c=m.createRunController({runId:id,...h,request:async(path:string)=>path.endsWith('/evidence')?evidence:path.endsWith('/overlap')?withdrawn:finalRun});await c.load();assert.equal(h.states.some(s=>s.evidence?.availability==='available'),false);assert.equal(h.latest().evidence,null);assert.equal(h.latest().overlap,null);assert.match(h.latest().error,/source/i);assert.equal(h.latest().run.status,'completed');c.dispose();
});
test('W2 an ordinary graph outage preserves source-verified paper evidence and original counts',async()=>{
 const h=harness(),outage={...overlap,status:'unavailable',coverage:'unavailable',results:[],warnings:[{code:'GRAPH_UNAVAILABLE',message:'Projection unavailable.',stage:'check_overlap'}]};
 const c=m.createRunController({runId:id,...h,request:async(path:string)=>path.endsWith('/evidence')?evidence:path.endsWith('/overlap')?outage:finalRun});await c.load();assert.equal(h.latest().evidence.availability,'available');assert.equal(h.latest().evidence.assessment.id,evidence.assessment.id);assert.equal(h.latest().overlap.status,'unavailable');c.dispose();
});

test('W4 a rejected saved entry cannot bypass another unconfirmed request after reload',async()=>{
 const saved=storage(),states:any[]=[],sent:{key:string;question:string}[]=[];
 const accepted={...input,question:'Previously accepted scope'},unconfirmed={...input,question:'Unconfirmed scope'};let confirm=false;
 const request=async(_path:string,init:RequestInit)=>{const body=JSON.parse(init.body as string);sent.push({key:new Headers(init.headers).get('Idempotency-Key')!,question:body.question});if(body.question===input.question)throw Object.assign(Error('Busy'),{status:429,code:'RUN_CONCURRENCY_LIMIT'});if(body.question===unconfirmed.question&&!confirm)throw Error('Admission response lost');return envelope;};
 const first=m.createRunAdmission({storage:saved,request,onChange:(s:any)=>states.push(s)});await first.submit(accepted);await first.submit(input);await first.submit(unconfirmed);first.dispose();assert.equal(sent.length,3);
 const before=[...saved.map.entries()],reloaded=m.createRunAdmission({storage:saved,request,onChange:(s:any)=>states.push(s)});assert.equal(states.at(-1).hasUnconfirmed,true);
 await reloaded.submit(input);assert.equal(sent.length,3);assert.deepEqual([...saved.map.entries()],before);assert.match(states.at(-1).error,/unconfirmed|original/i);
 await reloaded.newReview(input);assert.equal(sent.length,3);assert.deepEqual([...saved.map.entries()],before);
 await reloaded.submit(accepted);assert.equal(states.at(-1).runId,id);assert.equal(sent.length,3);assert.deepEqual([...saved.map.entries()],before);
 confirm=true;await reloaded.submit(unconfirmed);assert.equal(sent.length,4);assert.equal(sent[2].key,sent[3].key);assert.equal(states.at(-1).runId,id);reloaded.dispose();
});

test('post-commit admission 5xx remains ambiguous and recovers the committed run with the same key after reload',async()=>{
 for(const failure of [{status:500,code:'INTERNAL_ERROR'},{status:502,code:'BACKEND_UNAVAILABLE'},{status:503,code:'CHECKPOINT_UNAVAILABLE'},{status:503,code:'INTERNAL_ERROR'},{status:504,code:'INTERNAL_ERROR'}]){
  const saved=storage(),states:any[]=[],committed=new Map<string,{payload:unknown;runId:string}>(),sent:{key:string;payload:unknown}[]=[];
  const request=async(_path:string,init:RequestInit)=>{const key=new Headers(init.headers).get('Idempotency-Key')!,payload=JSON.parse(init.body as string);sent.push({key,payload});const previous=committed.get(key);if(previous){assert.deepEqual(payload,previous.payload);return {...envelope,run_id:previous.runId,reused:true};}committed.set(key,{payload,runId:id});throw Object.assign(Error('Post-commit read failed'),failure);};
  const first=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request});await first.submit(input);assert.equal(committed.size,1);assert.equal(states.at(-1).ambiguous,true);assert.equal(states.at(-1).hasUnconfirmed,true);first.dispose();
  const before=[...saved.map.entries()],reloaded=m.createRunAdmission({storage:saved,onChange:(s:any)=>states.push(s),request});assert.equal(states.at(-1).hasUnconfirmed,true);
  await reloaded.submit({...input,question:'Different scope after server failure'});assert.equal(sent.length,1);assert.deepEqual([...saved.map.entries()],before);
  await reloaded.newReview({...input,question:'Another explicit scope'});assert.equal(sent.length,1);assert.deepEqual([...saved.map.entries()],before);
  await reloaded.submit(input);assert.equal(sent.length,2);assert.equal(sent[0].key,sent[1].key);assert.deepEqual(sent[0].payload,sent[1].payload);assert.equal(committed.size,1);assert.equal(states.at(-1).runId,id);assert.equal(states.at(-1).ambiguous,false);reloaded.dispose();
 }
});
