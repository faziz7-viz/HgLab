import assert from 'node:assert/strict';import test from 'node:test';
import {status,result,assessment,detail,key,other} from './graph-fixtures.ts';
const lib=await import('../src/lib/graph-backend.ts').catch(()=>({})) as Record<string,any>;
const analysis=detail.records.find((r:any)=>r.type==='analysis'),good={...result,root_ids:[analysis.id]},query={assessment_id:assessment.id,template:'meta_membership',root_ids:[analysis.id],max_nodes:100};
const transport=(value:unknown)=>async(url:URL,init:RequestInit)=>{assert.equal(url.origin,'http://127.0.0.1:8000');assert.equal(init.redirect,'error');assert.equal(init.cache,'no-store');if(url.pathname.includes('/registry/assessments/'))return Response.json(assessment);if(url.pathname.includes('/registry/snapshots/'))return Response.json(detail);return Response.json(value);};
const req=(body:unknown,origin='http://127.0.0.1:3000')=>new Request('http://127.0.0.1:3000/api/graph/query',{method:'POST',headers:{host:'127.0.0.1:3000',origin,'Content-Type':'application/json','Idempotency-Key':key},body:JSON.stringify(body)});
test('graph proxy closes destinations, binds UUID operation keys and same origin writes',async()=>{
 assert.equal(typeof lib.proxyGraph,'function');let calls=0;const f=async()=>{calls++;return Response.json(status);};
 for(const path of ['../x','query?cypher=MATCH','https://evil.test',`assessments/${key}?dataset=${other}`])assert.equal((await lib.proxyGraph(path,'GET',undefined,f)).status,400);
 assert.equal((await lib.proxyGraph('query','POST',query,f)).status,400);assert.equal((await lib.submitGraph(req(query,'https://evil.test'),'query',f)).status,403);assert.equal((await lib.submitGraph(req({...query,padding:'x'.repeat(65537)}),'query',f)).status,413);assert.equal(calls,0);
});
test('graph proxy binds status, exact scoped roots and query responses to authoritative snapshot',async()=>{
 assert.equal(typeof lib.proxyGraph,'function');assert.equal((await lib.proxyGraph(`assessments/${assessment.id}`,'GET',undefined,transport(status))).status,200);
 assert.equal((await lib.proxyGraph('query','POST',query,transport(good),key)).status,200);
 for(const patch of [{assessment_id:other},{safe_to_sum:true},{root_ids:[key]},{dataset_id:other},{extra:'injected'}])assert.equal((await lib.proxyGraph('query','POST',query,transport({...good,...patch}),key)).status,502);
 assert.equal((await lib.proxyGraph(`results/${key}`,'GET',undefined,transport(good))).status,200);
 assert.equal((await lib.proxyGraph(`results/${other}`,'GET',undefined,transport(good))).status,502);
});
test('graph proxy sanitizes errors, rejects oversized responses and aborts stalled response streams',async()=>{
 assert.equal(typeof lib.proxyGraph,'function');const f=async()=>Response.json({code:'GRAPH_UNAVAILABLE',message:'raw driver credentials',retryable:true,request_id:key},{status:503});const e=await lib.proxyGraph(`assessments/${assessment.id}`,'GET',undefined,f);assert.equal(e.status,503);assert.ok(!(await e.text()).includes('credentials'));
 assert.equal((await lib.proxyGraph(`assessments/${assessment.id}`,'GET',undefined,async()=>new Response('x'.repeat(2000001)))).status,502);
 let entered!:()=>void,cancelled=false;const started=new Promise<void>(r=>entered=r),ctrl=new AbortController();const stream=new ReadableStream<Uint8Array>({pull(){entered();return new Promise(()=>{});},cancel(){cancelled=true;}});const pending=lib.proxyGraph(`assessments/${assessment.id}`,'GET',undefined,async()=>new Response(stream),undefined,ctrl.signal);await started;ctrl.abort();assert.equal((await pending).status,502);assert.equal(cancelled,true);
});
test('graph proxy rechecks source eligibility after query and rejects foreign type roots before POST',async()=>{
 assert.equal(typeof lib.proxyGraph,'function');let posts=0,assessReads=0;const f=async(url:URL,init:RequestInit)=>{if(url.pathname.includes('/registry/assessments/')){assessReads++;if(assessReads>1)return Response.json({code:'REGISTRY_SOURCE_UNAVAILABLE',message:'withdrawn',retryable:false,request_id:key},{status:409});return Response.json(assessment);}if(url.pathname.includes('/registry/snapshots/'))return Response.json(detail);posts++;return Response.json(good);};
 assert.equal((await lib.proxyGraph('query','POST',query,f,key)).status,409);assert.equal(posts,1);posts=0;assessReads=0;assert.equal((await lib.proxyGraph('query','POST',{...query,root_ids:[key]},f,key)).status,400);assert.equal(posts,0);
});
test('one graph POST transport deadline begins before input consumption and abort prevents upstream egress',async()=>{
 const timeout=AbortSignal.timeout,operation=new AbortController();let outerStarted=false,calls=0;AbortSignal.timeout=(ms:number)=>{if(ms===35000){outerStarted=true;return operation.signal;}return new AbortController().signal;};
 try{const stream=new ReadableStream<Uint8Array>({pull(controller){controller.enqueue(new TextEncoder().encode(JSON.stringify(query)));if(outerStarted)operation.abort();controller.close();}});const request=new Request('http://127.0.0.1:3000/api/graph/query',{method:'POST',headers:{host:'127.0.0.1:3000',origin:'http://127.0.0.1:3000','Content-Type':'application/json','Idempotency-Key':key},body:stream,duplex:'half'} as RequestInit);const response=await lib.submitGraph(request,'query',async(url:URL,init:RequestInit)=>{calls++;return transport(good)(url,init);});assert.equal(response.status,400);assert.equal(calls,0);}finally{AbortSignal.timeout=timeout;}
});
