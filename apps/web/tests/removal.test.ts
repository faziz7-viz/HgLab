import assert from "node:assert/strict";
import test from "node:test";
import * as ingestion from "../src/lib/ingestion-backend.ts";

const backend=ingestion as Record<string,any>;
const removal=await import("../src/lib/removal.ts");
const doc="10000000-0000-4000-8000-000000000001",version="10000000-0000-4000-8000-000000000002",key="10000000-0000-4000-8000-000000000003",jobId="10000000-0000-4000-8000-000000000004";
const input={confirm_document_id:doc,expected_version_id:version};
const pending={schema_version:"m16-removal-v1",id:jobId,document_id:doc,version_id:version,withdrawn:true,status:"pending",attempt:0,retryable:false,stores:{database:"pending",artifacts:"pending",vectors:"pending",graph:"pending"},retention:"local_audit_and_external_copies"};
const failed={...pending,status:"failed",attempt:1,retryable:true,stores:{database:"verified",artifacts:"verified",vectors:"failed",graph:"verified"}};
const complete={...failed,status:"complete",retryable:false,stores:{...failed.stores,vectors:"verified"}};
const storage=()=>{const map=new Map<string,string>();return {map,getItem:(k:string)=>map.get(k)??null,setItem:(k:string,v:string)=>{map.set(k,v);}};};
function call(operation:"remove"|"status"|"retry",body?:unknown,headers:Record<string,string>={},id=operation==="remove"?doc:jobId){
 const path=operation==="remove"?`documents/${id}/remove`:operation==="status"?`removals/${id}`:`removals/${id}/retry`;
 return new Request(`http://localhost:3000/api/${path}`,{
  method:operation==="status"?"GET":"POST",headers:{...(operation==="status"?{}:{origin:"http://localhost:3000","content-type":"application/json","idempotency-key":key}),...headers},
  ...(body===undefined?{}:{body:JSON.stringify(body)}),
 });
}
test("source removal sends only the exact confirmation and key to the fixed local API",async()=>{
 let calls=0;
 const fetcher:typeof fetch=async(url,options)=>{
  calls++;
  assert.equal(String(url),`http://127.0.0.1:8000/api/v1/documents/${doc}/remove`);
  assert.equal(options?.method,"POST");
  assert.equal(new Headers(options?.headers).get("idempotency-key"),key);
  assert.deepEqual(JSON.parse(options!.body as string),input);
  return Response.json(pending,{status:202});
 };
 const response=await backend.handleRemovalRequest(call("remove",input),doc,"remove",fetcher,"http://127.0.0.1:8000");
 assert.equal(response.status,202);
 assert.deepEqual(await response.json(),pending);
 assert.equal(calls,1);
});

test("malformed, cross-origin and forged removal requests make no API call",async()=>{
 let calls=0;
 const fetcher:typeof fetch=async()=>{calls++;return Response.json(pending,{status:202});};
 const proxy=(request:Request,action:"remove"|"status"|"retry"="remove")=>backend.handleRemovalRequest(request,action==="remove"?doc:jobId,action,fetcher);
 assert.equal((await proxy(call("remove",input,{origin:"https://elsewhere.test"}))).status,403);
 for(const bad of [{...input,confirm_document_id:version},{confirm_document_id:doc},{...input,graph_namespace:"elsewhere"},{...input,expected_version_id:"all"}]){
  assert.equal((await proxy(call("remove",bad))).status,422);
 }
 assert.equal((await proxy(call("remove",input,{"idempotency-key":"bad"}))).status,422);
 assert.equal((await proxy(call("retry",{}),"retry")).status,422);
 assert.equal(calls,0);
});

test("a duplicate confirmation field remains malformed through the proxy",async()=>{
 const request=new Request(`http://localhost:3000/api/documents/${doc}/remove`,{method:"POST",
  headers:{origin:"http://localhost:3000","content-type":"application/json","idempotency-key":key},
  body:`{"confirm_document_id":"${version}","confirm_document_id":"${doc}","expected_version_id":null}`,
 });
 let calls=0;
 const response=await backend.handleRemovalRequest(request,doc,"remove",async()=>{calls++;return Response.json({...pending,version_id:null},{status:202});});
 assert.equal(response.status,422);
 assert.equal(calls,0);
});

test("an unpublished source can be confirmed only with an explicit null version",async()=>{
 const request=call("remove",{...input,expected_version_id:null});
 const response=await backend.handleRemovalRequest(request,doc,"remove",async(_url:URL,init:RequestInit)=>{
  assert.equal(JSON.parse(init.body as string).expected_version_id,null);
  return Response.json({...pending,version_id:null},{status:202});
 });
 assert.equal(response.status,202);
});

test("removal proxy rejects changed identities and unsafe private response fields",async()=>{
 const expect=(wire:unknown)=>backend.handleRemovalRequest(call("remove",input),doc,"remove",async()=>Response.json(wire,{status:202}));
 for(const bad of [{...pending,document_id:version},{...pending,version_id:null},{...pending,private_path:"/private/receipt"},{...pending,withdrawn:false},{...pending,status:"complete"},{...pending,stores:{...pending.stores,other:"pending"}}]){
  assert.equal((await expect(bad)).status,502);
 }
 const rejected=await backend.handleRemovalRequest(call("remove",input),doc,"remove",async()=>Response.json({code:"REMOVAL_CONFLICT",message:"private provider error",request_id:key,retryable:false},{status:409}));
 assert.equal(rejected.status,409);
 assert.doesNotMatch(await rejected.text(),/private provider error/);
});

test("status and retry require the exact job identity and report verified completion from the worker",async()=>{
 assert.equal((await backend.handleRemovalRequest(call("status"),jobId,"status",async()=>Response.json({...complete,id:version}))).status,502);
 const status=await backend.handleRemovalRequest(call("status"),jobId,"status",async()=>Response.json(complete));
 assert.equal(status.status,200);assert.deepEqual(await status.json(),complete);
 const retry=await backend.handleRemovalRequest(call("retry"),jobId,"retry",async(url:URL,init:RequestInit)=>{
  assert.equal(url.pathname,`/api/v1/removals/${jobId}/retry`);
  assert.equal(init.body,undefined);
  return Response.json({...pending,attempt:1},{status:202});
 });
 assert.equal(retry.status,202);
});

test("unconfirmed withdrawal recovers the same document, version and durable key after reload",async()=>{
 const saved=storage(),requests:any[]=[],states:any[]=[];
 const request=async(path:string,init?:RequestInit)=>{
  requests.push({path,body:JSON.parse(init?.body as string),key:new Headers(init?.headers).get("idempotency-key")});
  if(requests.length===1)throw Error("connection dropped after the request");
  return pending;
 };
 const first=removal.createRemovalController({storage:saved,onChange:(next:unknown)=>states.push(next),request});
 assert.equal(await first.confirm(input),null);
 assert.equal(states.at(-1).entries[0].job_id,null);
 first.dispose();
 const second=removal.createRemovalController({storage:saved,onChange:(next:unknown)=>states.push(next),request});
 assert.equal(states.at(-1).entries[0].document_id,doc);
 assert.deepEqual(await second.recover(states.at(-1).entries[0].key),pending);
 assert.deepEqual(requests[1],requests[0]);
 assert.equal(states.at(-1).entries[0].job_id,jobId);
 second.dispose();
});

test("a definitive stale-version rejection clears the pending key without hiding the source",async()=>{
 const states:any[]=[],saved=storage();
 const controller=removal.createRemovalController({storage:saved,onChange:(next:unknown)=>states.push(next),request:async()=>{throw Object.assign(Error("source version changed"),{code:"REMOVAL_CONFLICT",status:409});}});
 assert.equal(await controller.confirm(input),null);
 assert.deepEqual(states.at(-1).entries,[]);
 assert.match(states.at(-1).error,/source version changed/i);
 assert.ok(![...saved.map.values()].join("").includes(version));
 controller.dispose();
});

test("conflicted recovery retires its key and a stale recovery does not submit a new request",async()=>{
 const saved=storage(),states:any[]=[],keys:(string|null)[]=[];
 const request=async(_path:string,init?:RequestInit)=>{
  keys.push(new Headers(init?.headers).get("idempotency-key"));
  if(keys.length===1)throw Error("connection closed");
  if(keys.length===2)throw Object.assign(Error("unsafe provider message"),{code:"IDEMPOTENCY_CONFLICT",status:409});
  return pending;
 };
 const controller=removal.createRemovalController({storage:saved,onChange:next=>states.push(next),request});
 await controller.confirm(input);
 const persisted=states.at(-1).entries[0].key;
 await controller.recover(persisted);
 assert.equal(states.at(-1).entries.length,0);
 assert.match(states.at(-1).error,/open the source again and confirm/i);
 assert.doesNotMatch(states.at(-1).error,/unsafe provider message/i);
 assert.deepEqual(keys,[persisted,persisted]);
 await controller.recover(persisted);
 assert.equal(keys.length,2);
 assert.ok(![...saved.map.values()].join("").includes(persisted));
 await controller.confirm(input);
 assert.equal(keys.length,3);
 assert.notEqual(keys[2],persisted);
 controller.dispose();
});

test("cleanup refresh and retry are pinned to known jobs and the recorded failure",async()=>{
 const states:any[]=[],requests:string[]=[];
 const controller=removal.createRemovalController({storage:storage(),onChange:(next:unknown)=>states.push(next),
  request:async(path:string,init?:RequestInit)=>{
   requests.push(path);
   if(path.endsWith("/remove"))return pending;
   if(init?.method==="POST")return {...pending,attempt:1};
   return requests.filter(p=>p===`/api/removals/${jobId}`).length===1?failed:complete;
  },
 });
 await controller.confirm(input);
 await controller.retry(jobId);
 assert.equal(requests.length,1);
 await controller.refresh(jobId);
 assert.equal(states.at(-1).entries[0].job.status,"failed");
 await controller.retry(jobId);
 assert.equal(states.at(-1).entries[0].job.status,"pending");
 await controller.refresh(jobId);
 assert.equal(states.at(-1).entries[0].job.status,"complete");
 await controller.retry(jobId);
 assert.equal(requests.length,4);
 controller.dispose();
});


test("a failed confirmation-key write makes no withdrawal request",async()=>{
 const states:any[]=[];
 let calls=0;
 const controller=removal.createRemovalController({
  storage:{getItem:()=>null,setItem(){throw Error("session quota");}},
  onChange:(value:unknown)=>states.push(value),
  request:async()=>{calls++;return pending;},
 });
 assert.equal(await controller.confirm(input),null);
 assert.equal(calls,0);
 assert.deepEqual(states.at(-1).entries,[]);
 assert.match(states.at(-1).error,/browser could not save the removal key/i);
 controller.dispose();
});
