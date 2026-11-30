import assert from "node:assert/strict";
import test from "node:test";
import {id,other,filters,parameters,result,snapshot,options,question,candidate} from "./hybrid-fixtures.ts";
const backend=await import("../src/lib/hybrid-backend.ts").catch(()=>({})) as Record<string,any>;
const request=(body:unknown,headers:Record<string,string>={})=>new Request("http://127.0.0.1:3000/api/hybrid/search",{method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","content-type":"application/json","idempotency-key":id,...headers},body:JSON.stringify(body)});
const body={snapshot_id:id,question,filters,parameters};
const fetcher=(value:unknown=result)=>async(url:URL)=>Response.json(String(url).endsWith(`/snapshots/${id}`)?snapshot:value);
test("hybrid proxy fixes origin, strips redirects, rejects unrecognized paths and closed upstream shapes",async()=>{
 assert.equal(typeof backend.proxyHybrid,"function");
 const response=await backend.proxyHybrid("hybrid/options","GET",undefined,async(url:URL,init:RequestInit)=>{assert.equal(String(url),"http://127.0.0.1:8000/api/v1/hybrid/options");assert.equal(init.redirect,"error");assert.equal(init.cache,"no-store");return Response.json(options);});assert.equal(response.status,200);
 assert.equal((await backend.proxyHybrid("hybrid/options","GET",undefined,async()=>Response.json({...options,private:"secret"}))).status,502);
 let calls=0;for(const path of ["hybrid/options?workspace_id=x","../private",`hybrid/searches/${id}#x`])assert.equal((await backend.proxyHybrid(path,"GET",undefined,async()=>{calls++;return Response.json(options);})).status,400);assert.equal(calls,0);
});
test("hybrid writes reject origin, extra scopes, invalid settings, oversized body and absent key before transport",async()=>{
 assert.equal(typeof backend.submitHybrid,"function");let calls=0;const transport=async()=>{calls++;return Response.json(result);};
 for(const bad of [{...body,workspace_id:other},{...body,filters:{...filters,external_context:true}},{...body,parameters:{...parameters,rrf_k:true}},{...body,question:" "},{...body,question:"x".repeat(2001)}])assert.equal((await backend.submitHybrid(request(bad),"hybrid/search",transport)).status,400);
 assert.equal((await backend.submitHybrid(request(body,{origin:"https://evil.test"}),"hybrid/search",transport)).status,403);
 assert.equal((await backend.submitHybrid(request(body,{"idempotency-key":""}),"hybrid/search",transport)).status,400);
 assert.equal((await backend.submitHybrid(request({...body,padding:"x".repeat(160000)}),"hybrid/search",transport)).status,413);assert.equal(calls,0);
});
test("hybrid search binds query, all settings, filter values, snapshot readiness and source provenance",async()=>{
 assert.equal(typeof backend.submitHybrid,"function");assert.equal((await backend.submitHybrid(request(body),"hybrid/search",fetcher())).status,200);
 for(const bad of [{...result,snapshot_id:other},{...result,query_hash:"b".repeat(64)},{...result,configuration_hash:"b".repeat(64)},{...result,filters:{...filters,include_unknown:true}},{...result,parameters:{...parameters,dense_top_k:39}},{...result,results:[{...candidate,version_id:other}]}])assert.equal((await backend.submitHybrid(request(body),"hybrid/search",fetcher(bad))).status,502);
 assert.equal((await backend.submitHybrid(request(body),"hybrid/search",async(url:URL)=>Response.json(String(url).includes("/snapshots/")?{...snapshot,status:"revoked"}:result))).status,502);
});
test("hybrid search accepts all five reviewed lists at their Unicode item limits",async()=>{
 const values=Array.from({length:20},(_,index)=>String(index).padStart(2,"0")+"🧬".repeat(98));
 const scoped={...filters,target_ids:values,phenotype_ids:values,ancestries:values,variant_ids:values,study_types:values};
 const requested=request({...body,filters:scoped});
 assert.equal((await backend.submitHybrid(requested,"hybrid/search",fetcher({...result,filters:scoped}))).status,200);
});
test("hybrid reads bind IDs, preparation binds parent, retry binds immutable ID and safe errors stay fixed",async()=>{
 assert.equal(typeof backend.proxyHybrid,"function");
 const envelope={snapshot,reused:false,status_url:`/api/v1/hybrid/snapshots/${id}`};
 assert.equal((await backend.proxyHybrid("hybrid/snapshots","POST",{dense_snapshot_id:other},async()=>Response.json(envelope,{status:202}),id)).status,202);
 assert.equal((await backend.proxyHybrid("hybrid/snapshots","POST",{dense_snapshot_id:id},async()=>Response.json(envelope,{status:202}),id)).status,502);
 assert.equal((await backend.proxyHybrid(`hybrid/snapshots/${other}`,"GET",undefined,async()=>Response.json(snapshot))).status,502);
 assert.equal((await backend.proxyHybrid(`hybrid/snapshots/${other}/retry`,"POST",{},async()=>Response.json(envelope,{status:202}))).status,502);
 assert.equal((await backend.proxyHybrid(`hybrid/searches/${other}`,"GET",undefined,fetcher())).status,502);
 const safe=await backend.proxyHybrid("hybrid/options","GET",undefined,async()=>Response.json({code:"HYBRID_UNAVAILABLE",message:"private error",retryable:true,request_id:id},{status:503}));assert.equal(safe.status,503);assert.ok(!(await safe.text()).includes("private error"));
 assert.equal((await backend.proxyHybrid("hybrid/options","GET",undefined,async()=>new Response("x".repeat(2000001)))).status,502);
});
test("hybrid search includes snapshot revalidation within a single 65-second transport deadline",async()=>{
 assert.equal(typeof backend.proxyHybrid,"function");const timeout=AbortSignal.timeout,deadlines:number[]=[],signals:unknown[]=[];AbortSignal.timeout=(ms:number)=>{deadlines.push(ms);return timeout(ms);};
 try{assert.equal((await backend.proxyHybrid("hybrid/search","POST",body,async(url:URL,init:RequestInit)=>{signals.push(init.signal);return fetcher()(url);},id)).status,200);assert.deepEqual(deadlines,[65000]);assert.equal(signals.length,2);assert.equal(signals[0],signals[1]);}finally{AbortSignal.timeout=timeout;}
});
test("full-text-only search rejects abstract candidates even when unknown metadata is included", async () => {
  for (const include_unknown of [false, true]) {
    const restricted = {...filters, full_text_only: true, include_unknown};
    const response = await backend.submitHybrid(
      request({...body, filters: restricted}),
      "hybrid/search",
      fetcher({...result, filters: restricted}),
    );
    assert.equal(response.status, 502);
  }
});
