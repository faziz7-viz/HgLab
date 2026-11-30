import assert from "node:assert/strict";
import test from "node:test";
import { createDenseSearch,emptyDenseState,selectionEstimate } from "../src/lib/retrieval.ts";
import {id,other,options,snapshot,result,option} from "./retrieval-fixtures.ts";
const deferred=()=>{let resolve!:(value:unknown)=>void;const promise=new Promise<unknown>(r=>{resolve=r;});return {promise,resolve};};
async function setup(request?:(path:string,init?:RequestInit)=>Promise<unknown>){let state=emptyDenseState();const calls:{path:string;init?:RequestInit}[]=[];const controller=createDenseSearch({onChange:next=>state=next,request:async(path,init)=>{calls.push({path,init});if(path==="/api/dense/options")return options;if(path==="/api/corpus-snapshots")return {items:[snapshot],next_cursor:null};if(path===`/api/corpus-snapshots/${id}`)return snapshot;return request?.(path,init);}});await controller.load();await controller.selectSnapshot(id);return {controller,get state(){return state;},calls};}
test("selection limits enforce one chunk set per document and prepared token cap",()=>{assert.match(selectionEstimate(options as any,[]).error,/Select/);assert.match(selectionEstimate({...options,chunk_sets:[option,{...option,chunk_set_id:other}]} as any,[id,other]).error,/one saved chunk set/);assert.match(selectionEstimate({...options,chunk_sets:[{...option,embedding_input_tokens:500001}]} as any,[id]).error,/exceeds/);assert.ok(Math.abs(selectionEstimate(options as any,[id]).cost-0.0000002)<1e-15);});
test("question edits abort and discard stale searches even when transport ignores abort",async()=>{const pending=deferred();let signal:AbortSignal|undefined;const s=await setup(async(_path,init)=>{signal=init?.signal as AbortSignal;return pending.promise;});s.controller.setQuestion("First question");const search=s.controller.search();s.controller.setQuestion("Changed question");assert.equal(signal?.aborted,true);assert.equal(s.state.result,null);pending.resolve(result);await search;assert.equal(s.state.result,null);assert.equal(s.state.searching,false);s.controller.dispose();});
test("scope edits clear results and invalidate a late preparation",async()=>{const pending=deferred();let state=emptyDenseState();const c=createDenseSearch({onChange:s=>state=s,request:async(path)=>path==="/api/dense/options"?options:path==="/api/corpus-snapshots"&&state.loading?{items:[],next_cursor:null}:pending.promise});await c.load();c.selectSets([id]);const preparation=c.prepare();c.selectSets([]);pending.resolve({snapshot,reused:false,status_url:`/api/v1/corpus-snapshots/${id}`});await preparation;assert.equal(state.snapshot,null);assert.equal(state.result,null);assert.deepEqual(state.selectedSetIds,[]);c.dispose();});
test("wrong candidate membership cannot appear under a ready selected snapshot",async()=>{const s=await setup(async()=>({...result,results:[{...result.results[0],version_id:other}]}));s.controller.setQuestion("Question");await s.controller.search();assert.equal(s.state.result,null);assert.match(s.state.error,/snapshot/);s.controller.dispose();});
test("successful search clears on snapshot change and never accepts a changed configuration",async()=>{const s=await setup(async()=>result);s.controller.setQuestion("Question");await s.controller.search();assert.equal(s.state.result?.id,id);s.controller.selectSets([]);assert.equal(s.state.result,null);assert.equal(s.state.snapshot,null);s.controller.dispose();});
test("preparation rejects same-set responses with a changed source version or metadata revision",async()=>{let state=emptyDenseState();const c=createDenseSearch({onChange:s=>state=s,request:async(path,init)=>path==="/api/dense/options"?options:path==="/api/corpus-snapshots"&&!init?.method?{items:[],next_cursor:null}:{snapshot:{...snapshot,members:[{...snapshot.members[0],version_id:other}]},reused:false,status_url:`/api/v1/corpus-snapshots/${id}`}});await c.load();c.selectSets([id]);await c.prepare();assert.equal(state.snapshot,null);assert.match(state.error,/source|version|selection/);c.dispose();});
test("disposing the screen aborts outstanding search and prevents later publication",async()=>{const pending=deferred();let signal:AbortSignal|undefined;const s=await setup(async(_path,init)=>{signal=init?.signal as AbortSignal;return pending.promise;});s.controller.setQuestion("Question");const search=s.controller.search();const previous=s.state;s.controller.dispose();assert.equal(signal?.aborted,true);pending.resolve(result);await search;assert.equal(s.state,previous);assert.equal(s.state.result,null);});
test("a revoked refresh clears retrieved results and disables further search",async()=>{let revoked=false,searches=0;let state=emptyDenseState();const c=createDenseSearch({onChange:s=>state=s,request:async(path)=>path==="/api/dense/options"?options:path==="/api/corpus-snapshots"?{items:[snapshot],next_cursor:null}:path===`/api/corpus-snapshots/${id}`?{...snapshot,status:revoked?"revoked":"dense_ready"}:(searches++,result)});await c.load();await c.selectSnapshot(id);c.setQuestion("Question");await c.search();assert.equal(state.result?.id,id);revoked=true;await c.refresh();assert.equal(state.result,null);await c.search();assert.equal(searches,1);c.dispose();});

async function revocationSetup(searchResponse:Promise<unknown>,detailResponse?:Promise<unknown>){
 let state=emptyDenseState(),revoked=false;const signals=new Map<string,AbortSignal>();
 const controller=createDenseSearch({onChange:next=>state=next,request:async(path,init)=>{
  if(path==="/api/dense/options")return options;
  if(path==="/api/corpus-snapshots")return {items:[snapshot],next_cursor:null};
  if(path===`/api/corpus-snapshots/${id}`)return {...snapshot,status:revoked?"revoked":"dense_ready"};
  signals.set(path,init?.signal as AbortSignal);
  return path==="/api/dense/search"?searchResponse:detailResponse;
 }});
 await controller.load();await controller.selectSnapshot(id);controller.setQuestion("Question");
 return {controller,signals,get state(){return state;},revoke(){revoked=true;}};
}
test("revocation aborts pending search and ignored abort cannot repopulate passages",async()=>{
 const pending=deferred(),s=await revocationSetup(pending.promise);const search=s.controller.search();s.revoke();await s.controller.refresh();
 assert.equal(s.signals.get("/api/dense/search")?.aborted,true);assert.equal(s.state.searching,false);assert.equal(s.state.result,null);
 pending.resolve(result);await search;assert.equal(s.state.snapshot?.status,"revoked");assert.equal(s.state.result,null);assert.equal(s.state.detail,null);s.controller.dispose();
});
test("revocation aborts pending chunk inspection and ignored abort cannot restore source text",async()=>{
 const pending=deferred(),s=await revocationSetup(Promise.resolve(result),pending.promise);await s.controller.search();const inspection=s.controller.inspect(id);s.revoke();await s.controller.refresh();
 assert.equal(s.signals.get(`/api/chunks/${id}`)?.aborted,true);assert.equal(s.state.inspecting,false);
 const text=result.results[0].text,length=Array.from(text).length;
 pending.resolve({chunk:{id,document_id:id,document_version_id:id,chunk_set_id:id,text,span_mappings:[{source_span_id:other,chunk_start:0,chunk_end:length,source_start:0,source_end:length,role:"body"}],generated_ranges:[]},source_excerpts:[{source_span_id:other,source_start:0,source_end:length,artifact_start:0,artifact_end:length,text,context_text:text,context_start:0,source_length:length}]});await inspection;
 assert.equal(s.state.snapshot?.status,"revoked");assert.equal(s.state.result,null);assert.equal(s.state.detail,null);s.controller.dispose();
});
test("browser search deadline exceeds the bounded proxy deadline while other requests stay unchanged",async()=>{
 const original=AbortSignal.timeout,deadlines:number[]=[];AbortSignal.timeout=(ms:number)=>{deadlines.push(ms);return original(ms);};
 try{const s=await setup(async()=>result);assert.equal(deadlines.at(-1),35000);s.controller.setQuestion("Question");await s.controller.search();assert.equal(deadlines.at(-1),70000);s.controller.dispose();}finally{AbortSignal.timeout=original;}
});
