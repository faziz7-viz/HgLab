import assert from "node:assert/strict";
import test from "node:test";
import {draft,queued,context,detail,id} from "./draft-fixtures.ts";
import {question} from "./hybrid-fixtures.ts";
const module=await import("../src/lib/evidence-draft.ts").catch(()=>({})) as Record<string,any>;
const deferred=()=>{let resolve!:(v:any)=>void;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
function storage(){const map=new Map<string,string>();return {getItem:(k:string)=>map.get(k)??null,setItem:(k:string,v:string)=>map.set(k,v)};}
test("draft admission persists the operation key through cancellation and remount and resumes saved IDs with GET",async()=>{
 assert.equal(typeof module.createEvidenceDraft,"function");const saved=storage(),keys:string[]=[];let state:any;
 const options={context,question,storage:saved,onChange:(s:any)=>state=s,request:async(path:string,init?:RequestInit)=>{if(init?.method==="POST"){keys.push(new Headers(init.headers).get("Idempotency-Key")!);throw Error("uncertain");}return draft;}};
 let controller=module.createEvidenceDraft(options);await controller.prepare();controller.dispose();controller=module.createEvidenceDraft(options);await controller.prepare();assert.equal(keys[0],keys[1]);assert.equal(state.result,null);controller.dispose();
 const good=module.createEvidenceDraft({...options,request:async()=>queued});await good.prepare();assert.equal(state.result.status,"queued");good.dispose();
 let posts=0;const resumed=module.createEvidenceDraft({...options,request:async(_p:string,init?:RequestInit)=>{if(init?.method==="POST")posts++;return draft;}});await resumed.prepare();assert.equal(posts,0);assert.equal(state.result.id,id);resumed.dispose();
});
test("polling and citation inspection reject late responses after cancellation even if transport ignores abort",async()=>{
 assert.equal(typeof module.createEvidenceDraft,"function");let state:any;const pending=deferred();let slow=false;
 const controller=module.createEvidenceDraft({context,question,storage:storage(),onChange:(s:any)=>state=s,request:async(path:string)=>path.includes("chunks")?(slow?pending.promise:detail):draft});
 await controller.prepare();await controller.inspect(id);assert.equal(state.excerpt.citation.quote,"Illustrative");slow=true;const inspecting=controller.inspect(id);controller.cancel();pending.resolve(detail);await inspecting;assert.equal(state.excerpt,null);assert.equal(state.result,null);controller.dispose();
});
test("queued draft polling is GET-only and original question mismatch never starts generation",async()=>{
 assert.equal(typeof module.createEvidenceDraft,"function");let state:any,calls=0;const methods:string[]=[];
 const controller=module.createEvidenceDraft({context,question,storage:storage(),onChange:(s:any)=>state=s,request:async(_p:string,init?:RequestInit)=>{methods.push(init?.method??"GET");return calls++?draft:queued;}});
 await controller.prepare();await controller.poll();assert.equal(state.result.status,"completed");assert.deepEqual(methods,["POST","GET"]);controller.dispose();
 const wrong=module.createEvidenceDraft({context,question:"different",storage:storage(),onChange:(s:any)=>state=s,request:async()=>{throw Error("must not call");}});await wrong.prepare();assert.match(state.error,/question/);wrong.dispose();
});
test("a removed source revokes the visible supported draft instead of retaining a verified claim",async()=>{let state:any;const removed=structuredClone(detail);removed.chunk.text="Removed";const controller=module.createEvidenceDraft({context,question,storage:storage(),onChange:(s:any)=>state=s,request:async(path:string)=>path.includes("chunks")?removed:draft});await controller.prepare();await controller.inspect(id);assert.equal(state.result,null);assert.equal(state.excerpt,null);assert.match(state.error,/no longer matches/);controller.dispose();});
test("a status refresh clears earlier claims before source revalidation and ignores a late cancelled poll",async()=>{let state:any,slow=false;const wait=deferred();const controller=module.createEvidenceDraft({draftId:id,onChange:(s:any)=>state=s,request:async()=>slow?wait.promise:draft});await controller.poll();slow=true;const pending=controller.poll();assert.equal(state.result,null);controller.cancel();wait.resolve(draft);await pending;assert.equal(state.result,null);controller.dispose();});
test("blocked browser storage retains the same in-memory operation key across remount",async()=>{const unavailable={getItem(){throw Error("blocked");},setItem(){throw Error("blocked");}};const keys:string[]=[];const options={context:{...context,configuration_hash:"f".repeat(64)},question,storage:unavailable,onChange:()=>{},request:async(_p:string,init?:RequestInit)=>{keys.push(new Headers(init?.headers).get("Idempotency-Key")!);throw Error("uncertain");}};const first=module.createEvidenceDraft(options);await first.prepare();first.dispose();const second=module.createEvidenceDraft(options);await second.prepare();second.dispose();assert.equal(keys[0],keys[1]);});
test("citation inspection revokes a displayed draft when its current eligibility read fails despite unchanged chunk text",async()=>{
 for(const revokedAt of ["before","after"]){let state:any,reads=0,chunks=0;const controller=module.createEvidenceDraft({context,question,storage:storage(),onChange:(s:any)=>state=s,request:async(path:string,init?:RequestInit)=>{if(init?.method==="POST")return draft;if(path.includes("chunks")){chunks++;return detail;}reads++;if(reads===(revokedAt==="before"?1:2))throw Error("source quarantined");return draft;}});await controller.prepare();await controller.inspect(id);assert.equal(state.result,null);assert.equal(state.excerpt,null);assert.equal(chunks,revokedAt==="before"?0:1);assert.match(state.error,/no longer matches/);controller.dispose();}
});
test("citation inspection rejects changed immutable revisions or citation checks during eligibility revalidation",async()=>{
 for(const mutate of [(d:any)=>d.revision=2,(d:any)=>{d.claims[0].verification_status="unresolved";d.answer_status="insufficient";d.citations[0].support_check="unknown";}]){let state:any;const changed=structuredClone(draft);mutate(changed);const controller=module.createEvidenceDraft({context,question,storage:storage(),onChange:(s:any)=>state=s,request:async(path:string,init?:RequestInit)=>init?.method==="POST"?draft:path.includes("chunks")?detail:changed});await controller.prepare();await controller.inspect(id);assert.equal(state.result,null);assert.equal(state.excerpt,null);controller.dispose();}
});
test("readable but unwritable browser storage resumes an accepted draft from memory without another POST",async()=>{const readOnly={getItem(){return null;},setItem(){throw Error("quota exceeded");}};let state:any;const options={context:{...context,configuration_hash:"e".repeat(64)},question,storage:readOnly,onChange:(s:any)=>state=s};const first=module.createEvidenceDraft({...options,request:async()=>queued});await first.prepare();first.dispose();const methods:string[]=[];const second=module.createEvidenceDraft({...options,request:async(_path:string,init?:RequestInit)=>{methods.push(init?.method??"GET");return draft;}});await second.prepare();assert.deepEqual(methods,["GET"]);assert.equal(state.result.id,id);second.dispose();});
test("a key-only primary record merges the matching accepted memory ID after a larger quota write fails",async()=>{
 const values=new Map<string,string>();let acceptedWriteFailed=false;
 const partialQuota={getItem:(key:string)=>values.get(key)??null,setItem:(key:string,value:string)=>{if(JSON.parse(value).id){acceptedWriteFailed=true;throw Error("quota exceeded for accepted ID");}values.set(key,value);}};
 let state:any;const options={context:{...context,configuration_hash:"d".repeat(64)},question,storage:partialQuota,onChange:(s:any)=>state=s};
 const first=module.createEvidenceDraft({...options,request:async()=>queued});await first.prepare();first.dispose();assert.equal(acceptedWriteFailed,true);assert.equal(JSON.parse([...values.values()][0]).id,undefined);
 const methods:string[]=[];const second=module.createEvidenceDraft({...options,request:async(_path:string,init?:RequestInit)=>{methods.push(init?.method??"GET");return draft;}});await second.prepare();assert.deepEqual(methods,["GET"]);assert.equal(state.result.id,id);second.dispose();
});

test('an explicit run-bound draft rejects changed scientific artifacts and source failure clears the binding',async()=>{
 const module=await import('../src/lib/evidence-draft.ts');const states:any[]=[];
 const bound=module.createEvidenceDraft({draftId:draft.id,boundResult:draft,request:async()=>({...draft,citations:[{...draft.citations[0],rationale:'Changed saved rationale'}]}),onChange:(s:any)=>states.push(s)} as any);
 await bound.poll();assert.equal(states.at(-1).result,null);assert.match(states.at(-1).error,/unavailable|changed/);bound.dispose();
});
