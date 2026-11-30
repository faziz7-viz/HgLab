import assert from "node:assert/strict";
import test from "node:test";
import {createHash} from "node:crypto";
import {id,other,options,snapshot,result,candidate} from "./retrieval-fixtures.ts";
const backend=await import("../src/lib/retrieval-backend.ts").catch(()=>({})) as Record<string,any>;
const request=(body:unknown,headers:Record<string,string>={})=>new Request("http://127.0.0.1:3000/api/dense/search",{method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","content-type":"application/json","idempotency-key":id,...headers},body:JSON.stringify(body)});
const query="Illustrative question?",queryHash=createHash("sha256").update(query).digest("hex");
test("retrieval proxy fixes the target and projects safe option fields",async()=>{
 assert.equal(typeof backend.proxyRetrieval,"function");
 const response=await backend.proxyRetrieval("dense/options","GET",undefined,async(url:URL,init:RequestInit)=>{assert.equal(String(url),"http://127.0.0.1:8000/api/v1/dense/options");assert.equal(init.redirect,"error");return Response.json({...options,secret:"private"});});
 assert.equal(response.status,200);assert.deepEqual(await response.json(),options);
});
test("retrieval writes reject extra scope, oversized question, keys and spoofed origins",async()=>{
 assert.equal(typeof backend.submitRetrieval,"function");let calls=0;const fetcher=async()=>{calls++;return Response.json(result);};
 for(const body of [{snapshot_id:id,question:query,workspace_id:other},{snapshot_id:id,question:"x".repeat(2001)},{snapshot_id:id,question:" "},{snapshot_id:"bad",question:query}])assert.equal((await backend.submitRetrieval(request(body),"dense/search",fetcher)).status,400);
 assert.equal((await backend.submitRetrieval(request({snapshot_id:id,question:query},{origin:"https://evil.test"}),"dense/search",fetcher)).status,403);
 assert.equal((await backend.submitRetrieval(request({snapshot_id:id,question:query},{"idempotency-key":"bad"}),"dense/search",fetcher)).status,400);assert.equal(calls,0);
});
test("search responses bind snapshot and normalized question and reject unsafe values",async()=>{
 assert.equal(typeof backend.submitRetrieval,"function");
 const valid={...result,query_hash:queryHash};
 assert.equal((await backend.submitRetrieval(request({snapshot_id:id,question:query}),"dense/search",async()=>Response.json(valid))).status,200);
 for(const bad of [{...valid,snapshot_id:other},{...valid,query_hash:"b".repeat(64)},{...valid,results:[{...candidate,source_url:"javascript:alert(1)"}]},{...valid,results:[{...candidate,score:2}]},{...valid,results:[candidate,candidate]},{...valid,events:[{id,stage:"private_question",status:"succeeded",started_at:snapshot.created_at,ended_at:null,elapsed_ms:null,counts:{}}]}])assert.equal((await backend.submitRetrieval(request({snapshot_id:id,question:query}),"dense/search",async()=>Response.json(bad))).status,502);
});
test("snapshot creation binds exact set selection and retry/status identifiers",async()=>{
 assert.equal(typeof backend.submitRetrieval,"function");const envelope={snapshot,reused:false,status_url:`/api/v1/corpus-snapshots/${id}`};
 assert.equal((await backend.submitRetrieval(request({chunk_set_ids:[id]}),"corpus-snapshots",async()=>Response.json(envelope,{status:202}))).status,202);
 for(const bad of [{...envelope,status_url:`/api/v1/corpus-snapshots/${other}`},{...envelope,snapshot:{...snapshot,members:[{...snapshot.members[0],chunk_set_id:other}]}},{...envelope,snapshot:{...snapshot,status:"ready"}}])assert.equal((await backend.submitRetrieval(request({chunk_set_ids:[id]}),"corpus-snapshots",async()=>Response.json(bad,{status:202}))).status,502);
 assert.equal((await backend.proxyRetrieval(`corpus-snapshots/${other}`,"GET",undefined,async()=>Response.json(snapshot))).status,502);
});
test("retrieval rejects unrecognized routes, oversized upstream and raw errors",async()=>{
 assert.equal(typeof backend.proxyRetrieval,"function");let calls=0;const fetcher=async()=>{calls++;return Response.json(options);};
 for(const path of ["dense/options?host=evil",`dense/searches/${id}?workspace_id=${other}`,"../private"])assert.equal((await backend.proxyRetrieval(path,"GET",undefined,fetcher)).status,400);assert.equal(calls,0);
 assert.equal((await backend.proxyRetrieval("dense/options","GET",undefined,async()=>new Response("x".repeat(2_000_001)))).status,502);
 const response=await backend.proxyRetrieval("dense/options","GET",undefined,async()=>Response.json({code:"UNKNOWN_PRIVATE",message:"secret",request_id:id,retryable:false},{status:500}));assert.equal(response.status,502);assert.ok(!(await response.text()).includes("secret"));
});
test("snapshot and stage error fields use only the fixed safe vocabulary",async()=>{
 assert.equal((await backend.proxyRetrieval(`corpus-snapshots/${id}`,"GET",undefined,async()=>Response.json({...snapshot,error_code:"PRIVATE_INTERNAL_METADATA"}))).status,502);
 assert.equal((await backend.proxyRetrieval(`corpus-snapshots/${id}`,"GET",undefined,async()=>Response.json({...snapshot,events:[{id,stage:"embed",status:"succeeded",started_at:snapshot.created_at,ended_at:snapshot.created_at,elapsed_ms:1,counts:{private_question:1}}]}))).status,502);
});
test("new queued snapshots accept attempt zero and fixed rejection warnings survive",async()=>{
 const envelope={snapshot:{...snapshot,status:"indexing",attempt:0},reused:false,status_url:`/api/v1/corpus-snapshots/${id}`};assert.equal((await backend.submitRetrieval(request({chunk_set_ids:[id]}),"corpus-snapshots",async()=>Response.json(envelope,{status:202}))).status,202);
 const response=await backend.proxyRetrieval(`dense/searches/${id}`,"GET",undefined,async()=>Response.json({...result,warnings:["Some provider candidates were rejected because their scope or values did not match the selected snapshot."]}));assert.equal(response.status,200);
});
test("search transport allows the bounded backend operation and provider overrun while reads retain their deadline",async()=>{
 const original=AbortSignal.timeout,deadlines:number[]=[];AbortSignal.timeout=(ms:number)=>{deadlines.push(ms);return original(ms);};
 try{
  await backend.proxyRetrieval("dense/search","POST",{snapshot_id:id,question:query},async(_url:unknown,init:RequestInit)=>{assert.ok(init.signal);return Response.json({...result,query_hash:queryHash});},id);assert.equal(deadlines.at(-1),65000);
  await backend.proxyRetrieval("dense/options","GET",undefined,async()=>Response.json(options));assert.equal(deadlines.at(-1),30000);
 }finally{AbortSignal.timeout=original;}
});
