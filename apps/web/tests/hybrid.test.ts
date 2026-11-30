import assert from "node:assert/strict";
import test from "node:test";
import {id,other,filters,parameters,result,snapshot,options,question} from "./hybrid-fixtures.ts";
const hybrid=await import("../src/lib/hybrid.ts").catch(()=>({})) as Record<string,any>;
function deferred(){let resolve!:(value:unknown)=>void;return {promise:new Promise(r=>resolve=r),resolve};}
async function setup(searchResponse:Promise<unknown>=Promise.resolve(result),detailResponse:Promise<unknown>=Promise.resolve({})){
 assert.equal(typeof hybrid.createHybridSearch,"function");let state:any,revoked=false;const calls:{path:string;init?:RequestInit}[]=[];
 const controller=hybrid.createHybridSearch({onChange:(next:any)=>state=next,request:async(path:string,init?:RequestInit)=>{
 calls.push({path,init});if(path==="/api/hybrid/options")return options;if(path==="/api/hybrid/snapshots")return init?.method==="POST"?{snapshot,reused:true,status_url:`/api/v1/hybrid/snapshots/${id}`}:{items:[snapshot],next_cursor:null};if(path===`/api/hybrid/snapshots/${id}`)return {...snapshot,status:revoked?"revoked":"ready"};if(path.endsWith("/retry"))return {snapshot:{...snapshot,status:"indexing",attempt:2},reused:false,status_url:`/api/v1/hybrid/snapshots/${id}`};return path.startsWith("/api/chunks/")?detailResponse:searchResponse;
 }});await controller.load();await controller.selectSnapshot(id);controller.setQuestion(question);
 return {controller,calls,get state(){return state;},revoke(){revoked=true;}};
}
test("hybrid controller loads, selects an exact parent, prepares and serializes every default",async()=>{
 const s=await setup();assert.equal(s.state.denseSnapshotId,other);s.controller.selectDense(other);assert.equal(s.state.snapshot,null);await s.controller.prepare();assert.equal(s.state.snapshot.id,id);assert.match(s.state.notice,/existing/i);await s.controller.search();assert.equal(s.state.result.id,id);
 assert.deepEqual(JSON.parse(s.calls.find(c=>c.path==="/api/hybrid/search")!.init!.body as string),{snapshot_id:id,question,filters,parameters});s.controller.dispose();
});
test("reviewed filter text preserves comma-containing values as exact hard-scope terms",async()=>{
 const scoped={...filters,study_types:["case-control, nested","cohort"]};
 const s=await setup(Promise.resolve({...result,filters:scoped}));
 assert.equal(typeof s.controller.setAnnotationFilter,"function");
 s.controller.setAnnotationFilter("study_types"," Case-Control, Nested\r\n\nCohort\n");
 await s.controller.search();
 const sent=s.calls.find(call=>call.path==="/api/hybrid/search");
 assert.deepEqual(JSON.parse(String(sent?.init?.body)).filters,scoped);
 assert.equal(s.state.result.id,id);
 s.controller.dispose();
});
test("invalid questions and filters make no search request; zero results and cache stay successful",async()=>{
 const s=await setup();s.controller.setQuestion(" ");await s.controller.search();assert.match(s.state.error,/question/i);s.controller.setQuestion(question);s.controller.setFilters({...filters,year_min:2025,year_max:2020});await s.controller.search();assert.ok(s.state.error);assert.ok(!s.calls.some(c=>c.path==="/api/hybrid/search"));s.controller.dispose();
 const empty={...result,cached:true,branches:{dense:{status:"skipped_empty_scope",hits:[]},lexical:{status:"skipped_empty_scope",hits:[]}},results:[],candidate_count:0,scope_counts:{...result.scope_counts,eligible_documents:0,eligible_chunks:0}};const z=await setup(Promise.resolve(empty));await z.controller.search();assert.equal(z.state.result.cached,true);assert.deepEqual(z.state.result.results,[]);assert.equal(z.state.error,"");z.controller.dispose();
});
test("question, filter, settings, and parent edits ignore transports that complete after cancellation",async()=>{
 for(const edit of [(c:any)=>c.setQuestion("Changed"),(c:any)=>c.setFilters({...filters,full_text_only:true}),(c:any)=>c.setParameters({...parameters,rrf_k:20}),(c:any)=>c.selectDense(other)]){
 const pending=deferred(),s=await setup(pending.promise);const searching=s.controller.search();await new Promise(r=>setImmediate(r));edit(s.controller);pending.resolve(result);await searching;assert.equal(s.state.result,null);assert.equal(s.state.detail,null);assert.equal(s.state.searching,false);s.controller.dispose();
 }
});
test("snapshot revocation invalidates pending search and exact inspection",async()=>{
 const pending=deferred(),s=await setup(pending.promise);const searching=s.controller.search();await new Promise(r=>setImmediate(r));s.revoke();await s.controller.refresh();pending.resolve(result);await searching;assert.equal(s.state.snapshot.status,"revoked");assert.equal(s.state.result,null);assert.equal(s.state.searching,false);s.controller.dispose();
 const inspection=deferred(),t=await setup(Promise.resolve(result),inspection.promise);await t.controller.search();const inspecting=t.controller.inspect(id);t.revoke();await t.controller.refresh();inspection.resolve({});await inspecting;assert.equal(t.state.detail,null);assert.equal(t.state.inspecting,false);t.controller.dispose();
});
test("inspection requires exact canonical text/version and verified source mappings",async()=>{
 const text=result.results[0].text,length=Array.from(text).length;
 const detail={chunk:{id,document_id:id,document_version_id:id,chunk_set_id:id,text,span_mappings:[{source_span_id:other,chunk_start:0,chunk_end:length,source_start:0,source_end:length,role:"body"}],generated_ranges:[]},source_excerpts:[{source_span_id:other,source_start:0,source_end:length,artifact_start:0,artifact_end:length,text,context_text:text,context_start:0,source_length:length}]};
 const s=await setup(Promise.resolve(result),Promise.resolve(detail));await s.controller.search();await s.controller.inspect(id);assert.deepEqual(s.state.detail,detail);s.controller.setParameters({...parameters,rrf_k:59});assert.equal(s.state.detail,null);s.controller.dispose();
 for(const chunk of [{...detail.chunk,document_version_id:other},{...detail.chunk,text:"changed"},{...detail.chunk,span_mappings:[]}]){const t=await setup(Promise.resolve(result),Promise.resolve({...detail,chunk}));await t.controller.search();await t.controller.inspect(id);assert.equal(t.state.detail,null);assert.ok(t.state.error);t.controller.dispose();}
});
test("retry stays bound to its selected immutable snapshot and browser search deadline is bounded",async()=>{
 const s=await setup();const timeout=AbortSignal.timeout,deadlines:number[]=[];AbortSignal.timeout=(ms:number)=>{deadlines.push(ms);return timeout(ms);};try{await s.controller.search();assert.equal(deadlines.at(-1),70000);}finally{AbortSignal.timeout=timeout;s.controller.dispose();}
 let state:any;const controller=hybrid.createHybridSearch({onChange:(s:any)=>state=s,request:async(path:string)=>path==="/api/hybrid/options"?options:path==="/api/hybrid/snapshots"?{items:[{...snapshot,status:"failed",retryable:true}],next_cursor:null}:path.endsWith("retry")?{snapshot:{...snapshot,status:"indexing",attempt:2},reused:false,status_url:`/api/v1/hybrid/snapshots/${id}`}:{...snapshot,status:"failed",retryable:true}});await controller.load();await controller.selectSnapshot(id);await controller.prepare(true);assert.equal(state.snapshot.status,"indexing");assert.equal(state.snapshot.attempt,2);controller.dispose();
});
test("refreshing source lists cannot preserve a result after frozen identity tampering or parent removal",async()=>{
 for(const changed of [{...snapshot,members:[{...snapshot.members[0],metadata_revision_id:other}]},{...snapshot,config:{...snapshot.config,config_hash:"b".repeat(64)}}]){
 let state:any,loadingChanged=false;
 const controller=hybrid.createHybridSearch({onChange:(next:any)=>state=next,request:async(path:string)=>path==="/api/hybrid/options"?options:path==="/api/hybrid/snapshots"?{items:[loadingChanged?changed:snapshot],next_cursor:null}:path===`/api/hybrid/snapshots/${id}`?snapshot:result});await controller.load();await controller.selectSnapshot(id);controller.setQuestion(question);await controller.search();assert.ok(state.result);loadingChanged=true;await controller.load();assert.equal(state.result,null);assert.ok(state.error);controller.dispose();
 }
});
test("hybrid preparation rejects an altered parent embedding configuration",async()=>{
 let state:any;const controller=hybrid.createHybridSearch({onChange:(next:any)=>state=next,request:async(path:string,init?:RequestInit)=>path==="/api/hybrid/options"?options:init?.method==="POST"?{snapshot:{...snapshot,config:{...snapshot.config,config_hash:"b".repeat(64)}},reused:false,status_url:`/api/v1/hybrid/snapshots/${id}`}:{items:[],next_cursor:null}});await controller.load();controller.selectDense(other);await controller.prepare();assert.equal(state.snapshot,null);assert.ok(state.error);controller.dispose();
});
test("a removed eligible parent revokes the visible selection when options refresh",async()=>{
 let state:any,removed=false;
 const controller=hybrid.createHybridSearch({onChange:(next:any)=>state=next,request:async(path:string)=>path==="/api/hybrid/options"?{...options,dense_snapshots:removed?[]:options.dense_snapshots}:path==="/api/hybrid/snapshots"?{items:[snapshot],next_cursor:null}:path===`/api/hybrid/snapshots/${id}`?snapshot:result});
 await controller.load();await controller.selectSnapshot(id);controller.setQuestion(question);await controller.search();removed=true;await controller.load();assert.equal(state.result,null);assert.equal(state.snapshot.status,"revoked");const before=state;await controller.search();assert.equal(state,before);controller.dispose();
});
test("an indexing snapshot becomes searchable only after a bound ready status refresh",async()=>{
 let state:any,ready=false;
 const controller=hybrid.createHybridSearch({onChange:(next:any)=>state=next,request:async(path:string)=>path==="/api/hybrid/options"?options:path==="/api/hybrid/snapshots"?{items:[{...snapshot,status:"indexing"}],next_cursor:null}:path===`/api/hybrid/snapshots/${id}`?{...snapshot,status:ready?"ready":"indexing"}:result});
 await controller.load();await controller.selectSnapshot(id);controller.setQuestion(question);await controller.search();assert.equal(state.result,null);ready=true;await controller.refresh();await controller.search();assert.equal(state.result.id,id);controller.dispose();
});
test("a late snapshot list cannot overwrite a newer snapshot selection",async()=>{
 let state:any,late=false;const list=deferred();
 const controller=hybrid.createHybridSearch({onChange:(next:any)=>state=next,request:async(path:string)=>path==="/api/hybrid/options"?options:path==="/api/hybrid/snapshots"?(late?list.promise:{items:[snapshot],next_cursor:null}):snapshot});
 await controller.load();late=true;const loading=controller.load();await controller.selectSnapshot(id);list.resolve({items:[],next_cursor:null});await loading;assert.equal(state.snapshot.status,"ready");assert.equal(state.loading,false);assert.equal(state.snapshots[0].id,id);controller.dispose();
});
test("search cannot race an active hybrid preparation",async()=>{
 let state:any,searches=0;const prep=deferred();
 const controller=hybrid.createHybridSearch({onChange:(next:any)=>state=next,request:async(path:string,init?:RequestInit)=>path==="/api/hybrid/options"?options:path==="/api/hybrid/snapshots"?(init?.method==="POST"?prep.promise:{items:[snapshot],next_cursor:null}):path===`/api/hybrid/snapshots/${id}`?snapshot:(searches++,result)});
 await controller.load();await controller.selectSnapshot(id);controller.setQuestion(question);const preparing=controller.prepare();await controller.search();assert.equal(searches,0);assert.equal(state.result,null);prep.resolve({snapshot,reused:true,status_url:`/api/v1/hybrid/snapshots/${id}`});await preparing;controller.dispose();
});
test("full-text-only results cannot display an abstract even with include-unknown enabled", async () => {
  for (const include_unknown of [false, true]) {
    const restricted = {...filters, full_text_only: true, include_unknown};
    const s = await setup(Promise.resolve({...result, filters: restricted}));
    s.controller.setFilters(restricted);
    await s.controller.search();
    assert.equal(s.state.result, null);
    assert.equal(s.state.detail, null);
    assert.ok(s.state.error);
    s.controller.dispose();
  }
});
test("parent removal cancels an older status read and its late ready response cannot restore readiness", async () => {
  let state: any, removed = false, delayed = false;
  let statusSignal: AbortSignal | undefined;
  const status = deferred();
  const controller = hybrid.createHybridSearch({
    onChange: (next: any) => state = next,
    request: async (path: string, init?: RequestInit) => {
      if (path === "/api/hybrid/options") return {...options, dense_snapshots: removed ? [] : options.dense_snapshots};
      if (path === "/api/hybrid/snapshots") return {items: [snapshot], next_cursor: null};
      if (delayed) {statusSignal = init?.signal as AbortSignal; return status.promise;}
      return snapshot;
    },
  });
  await controller.load();
  await controller.selectSnapshot(id);
  delayed = true;
  const refreshing = controller.refresh();
  removed = true;
  await controller.load();
  assert.equal(state.snapshot.status, "revoked");
  assert.equal(state.preparing, false);
  assert.equal(statusSignal?.aborted, true);
  status.resolve(snapshot);
  await refreshing;
  assert.equal(state.snapshot.status, "revoked");
  assert.equal(state.result, null);
  assert.equal(state.detail, null);
  assert.equal(state.preparing, false);
  controller.dispose();
});
test("parent removal cancels an older preparation and its late envelope cannot restore readiness", async () => {
  let state: any, removed = false;
  let preparationSignal: AbortSignal | undefined;
  const preparation = deferred();
  const controller = hybrid.createHybridSearch({
    onChange: (next: any) => state = next,
    request: async (path: string, init?: RequestInit) => {
      if (path === "/api/hybrid/options") return {...options, dense_snapshots: removed ? [] : options.dense_snapshots};
      if (init?.method === "POST") {preparationSignal = init.signal as AbortSignal; return preparation.promise;}
      return {items: [], next_cursor: null};
    },
  });
  await controller.load();
  controller.selectDense(other);
  const preparing = controller.prepare();
  assert.equal(state.preparing, true);
  removed = true;
  await controller.load();
  assert.equal(state.preparing, false);
  assert.equal(preparationSignal?.aborted, true);
  preparation.resolve({snapshot, reused: true, status_url: `/api/v1/hybrid/snapshots/${id}`});
  await preparing;
  assert.equal(state.options.dense_snapshots.length, 0);
  assert.equal(state.snapshot, null);
  assert.equal(state.result, null);
  assert.equal(state.detail, null);
  assert.equal(state.preparing, false);
  assert.equal(state.notice, "");
  controller.dispose();
});
