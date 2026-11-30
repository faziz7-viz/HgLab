import assert from "node:assert/strict";
import test from "node:test";
import {filters,parameters,snapshot,result,id,other,candidate,options} from "./hybrid-fixtures.ts";
const validation=await import("../src/lib/hybrid-validation.ts").catch(()=>({})) as Record<string,any>;
test("hybrid filters are closed, typed, bounded, and canonical",()=>{
 assert.equal(typeof validation.validateFilters,"function");
 assert.deepEqual(validation.validateFilters({...filters,target_ids:[" HSD17B13 ","hsd17b13"],source_types:["review","review"]}),{...filters,target_ids:["hsd17b13"],source_types:["review"]});
 for(const bad of [{...filters,external_context:true},{...filters,year_min:true},{...filters,year_min:2022,year_max:2021},{...filters,target_ids:[""]},{...filters,human_status:"unknown"},{...filters,source_types:["news"]}])assert.throws(()=>validation.validateFilters(bad));
 for(const bad of [{...parameters,rrf_k:0},{...parameters,dense_top_k:41},{...parameters,lexical_top_k:"40"},{...parameters,fused_top_k:true},{...parameters,weight:2}])assert.throws(()=>validation.validateParameters(bad));
});
test("hybrid results verify contiguous branches, exact RRF union and scores",()=>{
 assert.equal(typeof validation.validateHybridSearch,"function");assert.deepEqual(validation.validateHybridSearch(result),result);
 const bads=[{...result,private:"value"},{...result,candidate_count:2},{...result,results:[{...candidate,score:0.8}]},{...result,results:[{...candidate,dense_rank:2}]},{...result,branches:{...result.branches,dense:{status:"failed",hits:[]}}},{...result,branches:{...result.branches,dense:{status:"succeeded",hits:[{chunk_id:id,rank:2,score:0.8,exact_match_count:0}]}}},{...result,branches:{...result.branches,dense:{status:"succeeded",hits:[{chunk_id:id,rank:1,score:2,exact_match_count:0}]}}}];
 for(const bad of bads)assert.throws(()=>validation.validateHybridSearch(bad));
});
test("hybrid response binding rejects changed scope, query, settings and source identity",()=>{
 assert.equal(typeof validation.assertHybridBinding,"function");
 validation.assertHybridBinding(result,snapshot,{snapshot_id:id,question:"\r\nIllustrative question?  ",filters,parameters},result.query_hash);
 for(const bad of [{...result,snapshot_id:other},{...result,query_hash:"b".repeat(64)},{...result,filters:{...filters,include_unknown:true}},{...result,parameters:{...parameters,rrf_k:61}},{...result,results:[{...candidate,version_id:other}]}])assert.throws(()=>validation.assertHybridBinding(bad,snapshot,{snapshot_id:id,question:"Illustrative question?",filters,parameters},result.query_hash));
});
test("reviewed identifier canonicalization matches Unicode casefold and rejects hidden controls",()=>{
 assert.deepEqual(validation.validateFilters({...filters,target_ids:["ﬃ", "Ꭰ", "Straße", "İ"],ancestries:["𐐀", "Ａ"]}).target_ids,["ffi","i̇","strasse","Ꭰ"]);
 for(const value of ["gene\u200b", "\ud800", "\u0085", "ß".repeat(100)])assert.throws(()=>validation.validateFilters({...filters,target_ids:[value]}));
});
test("confirmed variants and study types are canonical and preserve prior filters when empty",()=>{
 const confirmed={...filters,variant_ids:[" RS72613567 ","rs72613567"],study_types:["cohort","Case Control"]};
 const expected={...filters,variant_ids:["rs72613567"],study_types:["case control","cohort"]};
 assert.deepEqual(validation.validateFilters(confirmed),expected);
 assert.deepEqual(validation.validateFilters({...filters,variant_ids:[],study_types:[]}),filters);
 validation.assertHybridBinding({...result,filters:expected},snapshot,{snapshot_id:id,question:"Question?",filters:confirmed,parameters});
 assert.throws(()=>validation.assertHybridBinding({...result,filters:expected},snapshot,{snapshot_id:id,question:"Question?",filters:{...confirmed,study_types:[]},parameters}));
 for(const field of ["variant_ids","study_types"]){
  for(const invalid of [null,[" "],["hidden\u200b"],["a".repeat(101)],Array(21).fill("a")])
   assert.throws(()=>validation.validateFilters({...filters,[field]:invalid}));
 }
});
test("hybrid options accept any unique subset of the supported unavailable metadata keys",()=>{
 for(const unavailable_metadata of [[],["variant_ids","study_types"],options.unavailable_metadata]){
  assert.deepEqual(validation.validateHybridOptions({...options,unavailable_metadata}).unavailable_metadata,unavailable_metadata);
 }
 for(const unavailable_metadata of [["variant_ids","variant_ids"],["internal_notes"]])
  assert.throws(()=>validation.validateHybridOptions({...options,unavailable_metadata}));
});
test("fusion honors absent branches, exact union limits, stable ties and closed provenance",()=>{
 const distinct={...result,parameters:{...parameters,fused_top_k:1},branches:{dense:{status:"succeeded",hits:[{chunk_id:other,rank:1,score:0.8,exact_match_count:0}]},lexical:{status:"succeeded",hits:[{chunk_id:id,rank:1,score:0.3,exact_match_count:1}]}},results:[{...candidate,score:1/61,dense_rank:null,dense_score:null}],candidate_count:2,scope_counts:{...result.scope_counts,total_chunks:2,eligible_chunks:2}};
 assert.deepEqual(validation.validateHybridSearch(distinct),distinct);
 for(const bad of [{...distinct,results:[{...distinct.results[0],chunk_id:other}]},{...result,results:[{...candidate,source_url:"http://example.org"}]},{...result,branches:{...result.branches,lexical:{status:"succeeded",hits:[result.branches.lexical.hits[0],result.branches.lexical.hits[0]]}}}])assert.throws(()=>validation.validateHybridSearch(bad));
});
test("default-k rational ties use stable chunk IDs even when IEEE sums differ",()=>{
 const filler=(n:number)=>`00000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
 const dense=Array.from({length:39},(_,i)=>({chunk_id:i===11?id:i===5?other:filler(i+1),rank:i+1,score:0.8,exact_match_count:0}));
 const lexical=Array.from({length:39},(_,i)=>({chunk_id:i===27?id:i===38?other:filler(i+101),rank:i+1,score:0.3,exact_match_count:1}));
 const tied={...result,parameters:{...parameters,fused_top_k:2},branches:{dense:{status:"succeeded",hits:dense},lexical:{status:"succeeded",hits:lexical}},candidate_count:76,scope_counts:{...result.scope_counts,total_chunks:76,eligible_chunks:76},results:[{...candidate,score:5/198,dense_rank:12,lexical_rank:28},{...candidate,rank:2,chunk_id:other,score:5/198,dense_rank:6,lexical_rank:39}]};
 assert.deepEqual(validation.validateHybridSearch(tied),tied);
 assert.deepEqual(validation.validateHybridSearch({...tied,parameters:{...tied.parameters,fused_top_k:1},results:[tied.results[0]]}).results,[tied.results[0]]);
 assert.throws(()=>validation.validateHybridSearch({...tied,results:[{...tied.results[1],rank:1},{...tied.results[0],rank:2}]}));
});
