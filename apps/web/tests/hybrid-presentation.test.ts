import assert from "node:assert/strict";
import test from "node:test";
import {result} from "./hybrid-fixtures.ts";
const presentation=await import("../src/lib/hybrid-presentation.ts").catch(()=>({})) as Record<string,any>;
test("hybrid scope explains document/chunk and excluded unknown units without study counts",()=>{
 assert.equal(typeof presentation.hybridScopeSummary,"function");
 const summary=presentation.hybridScopeSummary({...result.scope_counts,total_documents:4,total_chunks:20,eligible_documents:2,eligible_chunks:7,excluded_unknown_documents:1,excluded_unknown_chunks:3});
 assert.match(summary,/2 of 4 documents/);assert.match(summary,/7 of 20 chunks/);assert.match(summary,/1 documents.*3 chunks.*unknown/);assert.doesNotMatch(summary,/studies/i);
});
test("hybrid score and cache explanations distinguish rank fusion from evidence strength and original usage",()=>{
 assert.equal(typeof presentation.hybridUsageProvenance,"function");
 assert.match(presentation.hybridScoreExplanation,/equal weights/i);assert.match(presentation.hybridScoreExplanation,/one-based/i);assert.match(presentation.hybridScoreExplanation,/not.*probability|not.*strength/i);assert.match(presentation.hybridScoreExplanation,/PostgreSQL/);
 const cached=presentation.hybridUsageProvenance({...result,cached:true});assert.ok(cached.attribution.includes(result.created_at));assert.match(cached.currentWork,/no new embedding/i);assert.match(cached.currentWork,/lexical/i);
});

test('invalid year opens its filters immediately and focuses after the field is revealed',async()=>{
 const {revealInvalidYear}=await import('../src/lib/hybrid-presentation.ts') as Record<string,any>;
 const disclosure={open:false},frames:(()=>void)[]=[];
 let focused=false;
 const field={isConnected:true,validity:{valid:false},focus(){assert.equal(disclosure.open,true);focused=true;}};
 revealInvalidYear(disclosure,field,(callback:()=>void)=>frames.push(callback));
 assert.equal(disclosure.open,true);
 assert.equal(focused,false);
 assert.equal(frames.length,1);
 frames[0]();
 assert.equal(focused,true);
});
