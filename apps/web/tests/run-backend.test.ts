import test from 'node:test';import assert from 'node:assert/strict';
import {run,finalRun,envelope,input,id,other,evidence,pending,overlap,event} from './run-fixtures.ts';
const b=await import('../src/lib/run-backend.ts').catch(()=>({})) as Record<string,any>;
const request=(body:unknown,headers:Record<string,string>={},path='')=>new Request(`http://127.0.0.1:3000/api/runs${path}`,{method:'POST',headers:{host:'127.0.0.1:3000',origin:'http://127.0.0.1:3000','content-type':'application/json','idempotency-key':id,...headers},...(body===undefined?{}:{body:JSON.stringify(body)})});
test('run proxy fixes routes and validates closed response, URLs and HTTP status',async()=>{
 assert.equal(typeof b.proxyRun,'function');
 assert.equal((await b.proxyRun('', 'POST',input,async(url:URL,init:RequestInit)=>{assert.equal(String(url),'http://127.0.0.1:8000/api/v1/runs');assert.equal(init.redirect,'error');assert.equal(init.cache,'no-store');assert.equal(new Headers(init.headers).get('Idempotency-Key'),id);return Response.json(envelope,{status:202});},id)).status,202);
 for(const [value,status] of [[{...envelope,status_url:`/api/v1/runs/${other}`},202],[envelope,200],[{...run,private:'secret'},200]])assert.equal((await b.proxyRun(value===envelope?'':id,value===envelope?'POST':'GET',value===envelope?input:undefined,async()=>Response.json(value,{status:status as number}),id)).status,502);
 let calls=0;for(const path of ['../private',`${id}?workspace_id=x`,`${id}/draft`,`${id}#x`])assert.equal((await b.proxyRun(path,'GET',undefined,async()=>{calls++;return Response.json(run);})).status,422);assert.equal(calls,0);
 assert.equal((await b.proxyRun(other,'GET',undefined,async()=>Response.json(run))).status,502);
});
test('run writes reject origin, body limits, profile-mismatched enrichment and invalid key before transport',async()=>{
 assert.equal(typeof b.submitRun,'function');let calls=0;const transport=async()=>{calls++;return Response.json(envelope,{status:202});};
 for(const bad of [{...input,workspace_id:other},{...input,question:' '},{...input,filters:{...input.filters,year_min:true}}])assert.equal((await b.submitRun(request(bad),'',transport)).status,422);
 const enrich=await b.submitRun(request({...input,include_open_targets:true}),'',transport);assert.equal(enrich.status,422);assert.equal((await enrich.json()).code,'INVALID_REQUEST');
 assert.equal((await b.submitRun(request({...input,padding:'x'.repeat(160000)}),'',transport)).status,413);
 assert.equal((await b.submitRun(request(input,{origin:'https://evil.test'}),'',transport)).status,403);
 assert.equal((await b.submitRun(request(input,{'idempotency-key':''}),'',transport)).status,422);
 assert.equal((await b.submitRun(request({}, {},`/${id}/cancel`),`${id}/cancel`,transport)).status,422);assert.equal(calls,0);
});
test('run admission accepts all five reviewed lists at their Unicode item limits',async()=>{
 const values=Array.from({length:20},(_,index)=>String(index).padStart(2,'0')+'🧬'.repeat(98));
 const scoped={...input,filters:{...input.filters,target_ids:values,phenotype_ids:values,ancestries:values,variant_ids:values,study_types:values}};
 const accepted=await b.submitRun(request(scoped),'',async(_url:URL,init:RequestInit)=>{
  assert.deepEqual(JSON.parse(String(init.body)),scoped);
  return Response.json(envelope,{status:202});
 });
 assert.equal(accepted.status,202);
});
test('evidence and overlap reads bind original run pins and hide withdrawn or malformed artifacts',async()=>{
 assert.equal(typeof b.proxyRun,'function');
 const fetcher=(wire:unknown)=>async(url:URL)=>Response.json(String(url).endsWith('/evidence')||String(url).endsWith('/overlap')?wire:finalRun);
 assert.equal((await b.proxyRun(`${id}/evidence`,'GET',undefined,fetcher(evidence))).status,200);
 assert.equal((await b.proxyRun(`${id}/evidence`,'GET',undefined,fetcher({...evidence,assessment:{...evidence.assessment,registry_revision:9}}))).status,502);
 assert.equal((await b.proxyRun(`${id}/overlap`,'GET',undefined,fetcher(overlap))).status,200);
 assert.equal((await b.proxyRun(id,'GET',undefined,async()=>new Response('x'.repeat(65537)))).status,502);
 const safe=await b.proxyRun(id,'GET',undefined,async()=>Response.json({code:'SOURCE_UNAVAILABLE',message:'private provider details',request_id:id,retryable:false},{status:409}));assert.equal(safe.status,409);assert.ok(!(await safe.text()).includes('private provider details'));
});
test('SSE proxy streams validated frames, forwards cursor precedence, and bounds malformed frames',async()=>{
 assert.equal(typeof b.streamRunEvents,'function');
 const req=new Request(`http://127.0.0.1:3000/api/runs/${id}/events?after=1`,{headers:{'Last-Event-ID':'2'}});
 const response=await b.streamRunEvents(req,id,async(url:URL,init:RequestInit)=>{assert.equal(String(url),`http://127.0.0.1:8000/api/v1/runs/${id}/events`);assert.equal(new Headers(init.headers).get('Last-Event-ID'),'2');return new Response(`: heartbeat\n\nid: 3\nevent: stage_started\ndata: ${JSON.stringify({...event,seq:3})}\n\n`,{headers:{'content-type':'text/event-stream'}});});
 assert.equal(response.status,200);assert.match(await response.text(),/id: 3/);
 assert.equal((await b.streamRunEvents(new Request(`http://localhost:3000/api/runs/${id}/events?after=-1`),id,async()=>{throw Error('must not call');})).status,422);
 const bad=await b.streamRunEvents(new Request(`http://localhost:3000/api/runs/${id}/events`),id,async()=>new Response(`id: 1\ndata: ${JSON.stringify({...event,run_id:other})}\n\n`,{headers:{'content-type':'text/event-stream'}}));await assert.rejects(()=>bad.text());
});

test('SSE proxy accepts bounded CRLF frames split across transport chunks',async()=>{
 const text=`id: 1\r\nevent: stage_started\r\ndata: ${JSON.stringify(event)}\r\n\r\n`,bytes=new TextEncoder().encode(text);let i=0;
 const stream=new ReadableStream({pull(c){if(i>=bytes.length)c.close();else c.enqueue(bytes.slice(i,i+=1));}});
 const response=await b.streamRunEvents(new Request(`http://localhost:3000/api/runs/${id}/events`),id,async()=>new Response(stream,{headers:{'Content-Type':'text/event-stream'}}));assert.match(await response.text(),/id: 1\nevent: stage_started/);
});

test('cancel acknowledgement must match the durable request flag and rate limits preserve bounded retry delay',async()=>{
 const good={run:{...run,cancel_requested_at:run.created_at},cancel_requested:true};
 assert.equal((await b.proxyRun(`${id}/cancel`,'POST',undefined,async()=>Response.json(good,{status:202}))).status,202);
 for(const bad of [{run,cancel_requested:true},{run,cancel_requested:false},{...good,cancel_requested:false}])assert.equal((await b.proxyRun(`${id}/cancel`,'POST',undefined,async()=>Response.json(bad,{status:202}))).status,502);
 const limited=await b.proxyRun('','POST',input,async()=>Response.json({code:'RUN_CONCURRENCY_LIMIT',message:'Safe limit.',retryable:true,request_id:id},{status:429,headers:{'Retry-After':'2'}}),id);assert.equal(limited.status,429);assert.equal(limited.headers.get('Retry-After'),'2');
});

test('first queued cancellation may return HTTP202 already terminal cancelled; terminal readback stays HTTP200',async()=>{
 const cancelled={...run,status:'cancelled',finished_at:run.created_at,cancel_requested_at:run.created_at};
 const proxy=(value:unknown,status:number)=>b.proxyRun(`${id}/cancel`,'POST',undefined,async()=>Response.json(value,{status}));
 assert.equal((await proxy({run:cancelled,cancel_requested:true},202)).status,202);
 assert.equal((await proxy({run:cancelled,cancel_requested:true},200)).status,200);
 assert.equal((await proxy({run:finalRun,cancel_requested:false},200)).status,200);
 for(const [value,status] of [[{run:cancelled,cancel_requested:false},202],[{run:{...cancelled,cancel_requested_at:null},cancel_requested:true},202],[{run:finalRun,cancel_requested:false},202],[{run:{...finalRun,cancel_requested_at:run.created_at},cancel_requested:true},202],[{run:{...run,cancel_requested_at:run.created_at},cancel_requested:true},200]])assert.equal((await proxy(value,status as number)).status,502);
});
