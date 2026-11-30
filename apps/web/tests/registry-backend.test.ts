import assert from "node:assert/strict";
import test from "node:test";
import {view,id,other,record,assertion,assessment} from "./registry-fixtures.ts";
const lib=await import("../src/lib/registry-backend.ts").catch(()=>({})) as Record<string,any>;
const req=(body:unknown,origin="http://127.0.0.1:3000",headers={})=>new Request("http://127.0.0.1:3000/api/registry/assessments",{method:"POST",headers:{host:"127.0.0.1:3000",origin,"content-type":"application/json",...headers},body:JSON.stringify(body)});
test("registry proxy has closed destinations, exact same origin and bounded writes",async()=>{
 assert.equal(typeof lib.proxyRegistry,"function");let calls=0;const fetcher=async()=>{calls++;return Response.json(view);};
 for(const p of ["../documents",`drafts/${id}?workspace=x`,`drafts/${id}?assessment_id=${other}&extra=x`,"fixtures/arbitrary"])assert.equal((await lib.proxyRegistry(p,"GET",undefined,fetcher)).status,400);
 assert.equal((await lib.submitRegistry(req({draft_id:id},"https://evil.test"),"assessments",fetcher)).status,403);
 assert.equal((await lib.submitRegistry(req({draft_id:id}),"assessments",fetcher)).status,400);
 assert.equal((await lib.submitRegistry(req({draft_id:id,padding:"x".repeat(65537)}),"assessments",fetcher)).status,413);assert.equal(calls,0);
});
test("registry proxy binds research view and response revisions, sanitizes errors and bounds responses",async()=>{
 assert.equal(typeof lib.proxyRegistry,"function");const transport=async(url:URL,init:RequestInit)=>{assert.equal(url.origin,"http://127.0.0.1:8000");assert.ok(url.pathname.startsWith("/api/v1/registry/"));assert.equal(init.redirect,"error");assert.equal(init.cache,"no-store");return Response.json(view);};
 assert.equal((await lib.proxyRegistry(`drafts/${id}`,"GET",undefined,transport)).status,200);
 assert.equal((await lib.proxyRegistry(`drafts/${other}`,"GET",undefined,transport)).status,502);
 assert.equal((await lib.proxyRegistry(`drafts/${id}`,"GET",undefined,async()=>new Response("x".repeat(2000001)))).status,502);
 const e=await lib.proxyRegistry(`drafts/${id}`,"GET",undefined,async()=>Response.json({code:"REGISTRY_CONFLICT",message:"raw secret SQL",retryable:false,request_id:id},{status:409}));assert.equal(e.status,409);assert.ok(!(await e.text()).includes("raw secret"));
});
test("registry proxy validates typed write response and aborts stalled streams",async()=>{
 assert.equal(typeof lib.proxyRegistry,"function");const body={draft_id:id,record_id:id,expected_revision_id:id,decision:"accept",method:"agent_assessment",human_attestation:false,reason:"Source reviewed"};
 assert.equal((await lib.proxyRegistry("reviews","POST",body,async(url:URL)=>Response.json(url.pathname.includes("/drafts/")?view:{...record,revision_id:other,revision:2,status:"agent_assessed",latest_review:{id,record_id:id,from_revision_id:id,result_revision_id:other,decision:"accept",method:"agent_assessment",reviewer_id:"local-agent",reason:"Source reviewed",created_at:record.created_at}}))).status,200);
 assert.equal((await lib.proxyRegistry("reviews","POST",body,async()=>Response.json(record))).status,502);
 let entered!:()=>void,cancelled=false;const started=new Promise<void>(r=>entered=r),ctrl=new AbortController();const stream=new ReadableStream<Uint8Array>({pull(){entered();return new Promise(()=>{});},cancel(){cancelled=true;}});const pending=lib.proxyRegistry(`drafts/${id}`,"GET",undefined,async()=>new Response(stream),undefined,ctrl.signal);await started;ctrl.abort();assert.equal((await pending).status,502);assert.equal(cancelled,true);
});
test("assertion proxy binds exact quote offsets and dataset to canonical selected source options",async()=>{
 const b={draft_id:id,chunk_id:id,source_span_id:id,quote:assertion.quote,statement:assertion.statement};let posts=0;
 const transport=(a:unknown)=>async(url:URL,init:RequestInit)=>{if(url.pathname.includes("/drafts/"))return Response.json(view);posts++;return Response.json(a);};
 assert.equal((await lib.proxyRegistry("assertions","POST",b,transport(assertion))).status,200);
 assert.equal((await lib.proxyRegistry("assertions","POST",b,transport({...assertion,document_id:other}))).status,502);
 posts=0;assert.equal((await lib.proxyRegistry("assertions","POST",{...b,quote:"Invented source text"},transport(assertion))).status,400);assert.equal(posts,0);
});
test("review proxy rejects a foreign dataset response and stale target before submission",async()=>{
 const body={draft_id:id,record_id:id,expected_revision_id:other,decision:"accept",method:"agent_assessment",human_attestation:false,reason:"Read source"};let posts=0;const fetcher=async(url:URL)=>{if(url.pathname.includes("/drafts/"))return Response.json(view);posts++;return Response.json(record);};
 assert.equal((await lib.proxyRegistry("reviews","POST",body,fetcher)).status,409);assert.equal(posts,0);
});
