import assert from "node:assert/strict";
import test from "node:test";
import {view,fixtureView,id,other,assessment,record} from "./registry-fixtures.ts";
const lib=await import("../src/lib/registry.ts").catch(()=>({})) as Record<string,any>;
const deferred=()=>{let resolve!:(v:any)=>void;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
test("registry controller drops late responses across cancellation and fixture trust boundaries",async()=>{
 assert.equal(typeof lib.createRegistry,"function");let state:any;const wait=deferred();const c=lib.createRegistry({draftId:id,onChange:(s:any)=>state=s,request:()=>wait.promise});const pending=c.load();c.cancel();wait.resolve(view);await pending;assert.equal(state.view,null);c.dispose();
 const wrong=lib.createRegistry({draftId:id,onChange:(s:any)=>state=s,request:async()=>fixtureView});await wrong.load();assert.equal(state.view,null);assert.ok(state.error);wrong.dispose();
});
test("record writes invalidate current count display and preserve reassessment retry keys",async()=>{
 assert.equal(typeof lib.createRegistry,"function");let state:any;const keys:string[]=[];let fail=true;const c=lib.createRegistry({draftId:id,onChange:(s:any)=>state=s,request:async(path:string,init?:RequestInit)=>{if(path.endsWith("assessments")){keys.push(new Headers(init?.headers).get("Idempotency-Key")!);if(fail){fail=false;throw Error("Network failure");}return {...assessment,basis:"explicit_reassessment"};}return {...view,selected_assessment:{...assessment,basis:"explicit_reassessment"}};}});await c.load();await c.assess();await c.assess();assert.equal(keys.length,2);assert.equal(keys[0],keys[1]);assert.equal(state.view.selected_assessment.id,id);c.dispose();
});
test("exact assertion inspection rechecks canonical registry and clears stale sources before review",async()=>{
 assert.equal(typeof lib.createRegistry,"function");let state:any,reads=0;const c=lib.createRegistry({draftId:id,onChange:(s:any)=>state=s,request:async()=>{reads++;return reads>1?{...view,assertions:[]}:view;}});await c.load();await c.inspect(id);assert.equal(state.inspected,null);assert.equal(state.view,null);assert.ok(state.error);c.dispose();
});
test("count validation result retains the exact submitted text and IDs through view remount",async()=>{
 assert.equal(typeof lib.createRegistry,"function");let state:any;const c=lib.createRegistry({draftId:id,onChange:(s:any)=>state=s,request:async(path:string)=>path.endsWith("validate-count")?{valid:true,checks:["exact_bound_statement"],expected_statements:[assessment.summaries[0].statement]}:view});await c.load();await c.validate(assessment.summaries[0].statement,[id]);assert.equal(state.validation.valid,true);assert.equal(state.validationInput.text,assessment.summaries[0].statement);assert.deepEqual(state.validationInput.ids,[id]);c.dispose();
});
test("count validator refuses a success envelope for unsupported independence text",async()=>{
 assert.equal(typeof lib.createRegistry,"function");let state:any;const c=lib.createRegistry({draftId:id,onChange:(s:any)=>state=s,request:async(path:string)=>path.endsWith("validate-count")?{valid:true,checks:["exact_bound_statement"],expected_statements:[assessment.summaries[0].statement]}:view});await c.load();await c.validate("three independent studies",[id]);assert.equal(state.validation,null);assert.equal(state.view,null);assert.ok(state.error);c.dispose();
});
test("ambiguous assessment retries reuse an opaque key after controller remount",async()=>{
 let saved:string|null=null;const storage={getItem:()=>saved,setItem:(_k:string,v:string)=>{saved=v;}};const keys:string[]=[];const request=async(path:string,init?:RequestInit)=>{if(path.endsWith("assessments")){keys.push(new Headers(init?.headers).get("Idempotency-Key")!);throw Error("Reply lost");}return view;};
 const first=lib.createRegistry({draftId:id,storage,onChange:()=>{},request});await first.load();await first.assess();first.dispose();const second=lib.createRegistry({draftId:id,storage,onChange:()=>{},request});await second.load();await second.assess();second.dispose();assert.equal(keys.length,2);assert.equal(keys[0],keys[1]);
});
test("exact assertion inspection rejects changed canonical quote text and withdrawal during chunk read",async()=>{
 const {detail,draft}=await import("./draft-fixtures.ts");const citation=draft.citations[0];
 const a={...view.assertions[0],chunk_id:citation.chunk_id,document_id:citation.document_id,version_id:citation.version_id,source_span_id:citation.source_span_id,quote:citation.quote,source_start:citation.source_start,source_end:citation.source_end};const canonical={...view,assertions:[a]};
 for(const mode of ["valid","quote","withdrawal"]){let state:any,reads=0;const shown=mode==="quote"?{...canonical,assertions:[{...a,quote:"X".repeat(a.quote.length)}]}:canonical;const c=lib.createRegistry({draftId:id,onChange:(s:any)=>state=s,request:async(path:string)=>{if(path.includes("/chunks/"))return detail;reads++;if(mode==="withdrawal"&&reads===3)throw Error("Source withdrawn");return shown;}});await c.load();await c.inspect(id);if(mode==="valid"){assert.equal(state.inspected.quote,a.quote);assert.equal(reads,3);}else{assert.equal(state.view,null);assert.equal(state.inspected,null);assert.ok(state.error);if(mode==="withdrawal")assert.equal(reads,3);}c.dispose();}
});
